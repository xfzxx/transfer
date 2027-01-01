# -*- coding: utf-8 -*-
"""传输策略：稳定文件判断、限速、时间窗、可调重试退避、失败原因分类。

纯函数 + 一个线程安全限速器，不依赖任何界面模块，方便单测。
"""
import re
import threading
import time

import config

MIN_AGE_RANGE = (0, 10080)          # 稳定检测阈值（分钟）：0=关闭，最多 7 天
SPEED_LIMIT_RANGE = (0, 1000000)    # 限速 KB/s：0=不限
BACKOFF_MAX_ITEMS = 8                # 重试退避最多几段
BACKOFF_MAX_SECONDS = 3600


def parse_min_age_minutes(value):
    """把「稳定文件阈值」规整成 0..MIN_AGE_RANGE[1] 的整数；非法按 0（关闭）。"""
    if isinstance(value, bool):
        return 0
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return 0
    return max(MIN_AGE_RANGE[0], min(MIN_AGE_RANGE[1], n))


def parse_speed_limit_kbps(value):
    """限速（KB/s）规整；非法按 0（不限速）。"""
    if isinstance(value, bool):
        return 0
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return 0
    return max(SPEED_LIMIT_RANGE[0], min(SPEED_LIMIT_RANGE[1], n))


def is_file_stable(mtime, now, min_age_minutes):
    """源文件是否已「稳定」：mtime 距今 >= 阈值。阈值 0（或 mtime 拿不到）视为稳定。"""
    if not min_age_minutes or min_age_minutes <= 0:
        return True
    if mtime is None:
        return True
    try:
        return (float(now) - float(mtime)) >= float(min_age_minutes) * 60.0
    except (TypeError, ValueError):
        return True


def parse_hhmm(text):
    """'HH:MM' / 'H:MM' → 当天分钟数；空串或非法返回 None。"""
    if not isinstance(text, str):
        return None
    m = re.match(r"^\s*(\d{1,2}):([0-5]\d)\s*$", text)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23:
        return None
    return h * 60 + mi


def parse_window(start_text, end_text):
    """→ (开始分钟, 结束分钟) 或 None（未启用）。

    起止都空 = 关闭；只填一个/格式不对/起止相同以外的非法 → 抛 ValueError。
    起止相同视为全天可传（等价于不限制，但保留配置）。
    """
    s = (start_text or "").strip() if isinstance(start_text, str) else ""
    e = (end_text or "").strip() if isinstance(end_text, str) else ""
    if not s and not e:
        return None
    sm, em = parse_hhmm(s), parse_hhmm(e)
    if sm is None or em is None:
        raise ValueError("传输时间窗需同时填写合法的开始与结束时间（HH:MM，24 小时制）")
    return (sm, em)


def in_window(now_ts, window):
    """当前时刻是否在允许传输时段内（支持跨午夜，如 22:00-06:00）。"""
    if not window:
        return True
    start, end = window
    if start == end:
        return True
    lt = time.localtime(now_ts)
    m = lt.tm_hour * 60 + lt.tm_min
    if start < end:
        return start <= m < end
    return m >= start or m < end


def window_text(window):
    if not window:
        return ""
    s, e = window
    return "%02d:%02d-%02d:%02d" % (s // 60, s % 60, e // 60, e % 60)


def parse_backoff(text):
    """'1,3,9'（可逗号/空格分隔）→ 元组；非法抛 ValueError。"""
    if text is None:
        raise ValueError("重试退避不能为空")
    raw = str(text).strip().replace("，", ",")
    if not raw:
        raise ValueError("重试退避不能为空")
    parts = [p for p in re.split(r"[,\s]+", raw) if p]
    if not parts or len(parts) > BACKOFF_MAX_ITEMS:
        raise ValueError("重试退避最多 %d 段（逗号分隔的秒数）" % BACKOFF_MAX_ITEMS)
    out = []
    for p in parts:
        if not p.isdigit():
            raise ValueError("重试退避每段必须是 0~%d 的整数秒" % BACKOFF_MAX_SECONDS)
        n = int(p)
        if n > BACKOFF_MAX_SECONDS:
            raise ValueError("重试退避每段必须是 0~%d 的整数秒" % BACKOFF_MAX_SECONDS)
        out.append(n)
    return tuple(out)


def coerce_backoff(text, default=None):
    """宽松版：非法时回退默认（传输起跑时不因一个手填坏值拦住任务）。"""
    try:
        t = parse_backoff(text)
        return t if t else tuple(default or config.RETRY_BACKOFF_S)
    except Exception:                                # noqa: BLE001
        return tuple(default or config.RETRY_BACKOFF_S)


def format_backoff(seq):
    return ",".join(str(int(x)) for x in (seq or ()))


def backoff_delay(seq, attempt_index):
    seq = tuple(seq or config.RETRY_BACKOFF_S)
    if not seq:
        return 0
    return seq[min(max(0, attempt_index), len(seq) - 1)]


class BandwidthLimiter(object):
    r"""跨线程共享的漏桶限速器：多个 FTP 连接共用一份总带宽。

    `kbps=0` 时 `enabled=False`，`consume()` 是空操作。
    `consume(n)` 按字节预留虚拟发送时刻，然后睡到该时刻（不持锁睡）。
    """

    def __init__(self, kbps=0):
        try:
            kbps = int(kbps or 0)
        except (TypeError, ValueError):
            kbps = 0
        self.kbps = max(0, kbps)
        self.rate_bytes_per_s = self.kbps * 1024.0
        self._lock = threading.Lock()
        self._next_free = 0.0

    @property
    def enabled(self):
        return self.rate_bytes_per_s > 0

    def consume(self, nbytes):
        if not self.enabled or not nbytes or nbytes <= 0:
            return
        with self._lock:
            now = time.monotonic()
            start = self._next_free if self._next_free > now else now
            self._next_free = start + float(nbytes) / self.rate_bytes_per_s
            wait = start - now
        if wait > 0:
            time.sleep(wait)


# ---- 失败原因分类（失败清单展示/筛选用） ----
_FAILURE_RULES = (
    ("disk_full", "磁盘已满", re.compile(
        r"no space left|enospc|winerror 112\b|errno 28|磁盘空间不足|磁盘已满", re.I)),
    ("auth", "认证失败", re.compile(
        r"\b530\b|login incorrect|authentication|auth fail|登录失败|认证失败|密码错误|用户名或密码", re.I)),
    ("source_missing", "源文件不存在", re.compile(
        r"no such file|cannot find the file|找不到.*文件|文件不存在|路径不存在|\b550\b.*no such", re.I)),
    ("locked", "文件被占用", re.compile(
        r"winerror 32\b|another process|sharing violation|being used by|被占用|另一个程序", re.I)),
    ("permission", "权限不足", re.compile(
        r"winerror 5\b|access is denied|permission denied|拒绝访问|权限不足|权限不够", re.I)),
    ("network", "网络/连接失败", re.compile(
        r"timed out|timeout|connection refused|connection reset|broken pipe|"
        r"getaddrinfo|socket|网络|连接.*(超时|失败|中断|断开)|断线|重连失败", re.I)),
    ("protocol", "服务器/协议错误", re.compile(
        r"\b5[0-5]\d\b|protocol|sftp|ftp error|无法取得远端|上传字节数不符|下载字节数不符", re.I)),
)
FAILURE_LABELS = {k: v for k, v, _ in _FAILURE_RULES}
FAILURE_LABELS["other"] = "其他"


def classify_error(err):
    """把错误文本归到一个失败类别 → {"key","label"}。"""
    text = "" if err is None else str(err)
    for key, label, rx in _FAILURE_RULES:
        if rx.search(text):
            return {"key": key, "label": label}
    return {"key": "other", "label": FAILURE_LABELS["other"]}
