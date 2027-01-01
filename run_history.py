# -*- coding: utf-8 -*-
"""运行历史：每次传输/重试结束后追加一条 JSONL，供界面「运行历史」查看与导出。

保留策略：最多 MAX_RECORDS 条且最多 MAX_AGE_DAYS 天（按记录 ts）。
所有读写失败都静默放过 —— 历史是"锦上添花"，绝不能影响传输本身。
"""
import csv
import io
import json
import os
import tempfile
import time

import config

HISTORY_FILE = os.path.join(config.DATA_DIR, ".ftp_transfer_history.jsonl")
MAX_RECORDS = 1000
MAX_AGE_DAYS = 90

_STATUS_LABELS = {
    "ok": "成功", "partial": "部分失败", "failed": "失败", "stopped": "已停止",
}


def status_label(status):
    return _STATUS_LABELS.get(str(status or ""), str(status or ""))


def _now_text(ts=None):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts if ts is not None else time.time()))


def _parse_ts(text):
    try:
        return time.mktime(time.strptime(str(text)[:19], "%Y-%m-%d %H:%M:%S"))
    except Exception:                                  # noqa: BLE001
        return 0.0


def _normalize(rec):
    if not isinstance(rec, dict):
        return None
    out = dict(rec)
    if not out.get("ts"):
        out["ts"] = _now_text()
    for k in ("copied", "skipped", "failed", "sources"):
        try:
            out[k] = int(out.get(k) or 0)
        except (TypeError, ValueError):
            out[k] = 0
    try:
        out["elapsed_s"] = round(float(out.get("elapsed_s") or 0.0), 1)
    except (TypeError, ValueError):
        out["elapsed_s"] = 0.0
    out["stopped"] = bool(out.get("stopped"))
    out["status"] = str(out.get("status") or "")
    out["kind"] = str(out.get("kind") or "transfer")
    out["trigger"] = str(out.get("trigger") or "manual")
    out["task"] = str(out.get("task") or "")
    out["source"] = str(out.get("source") or "")[:1000]
    out["dest"] = str(out.get("dest") or "")[:1000]
    out["summary"] = str(out.get("summary") or "")[:1000]
    return out


def load_records(limit=200, kind=None, status=None):
    """按时间倒序返回最近记录。"""
    if not os.path.exists(HISTORY_FILE):
        return []
    rows = []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                r = _normalize(rec)
                if r is None:
                    continue
                if kind and r["kind"] != kind:
                    continue
                if status and r["status"] != status:
                    continue
                rows.append(r)
    except OSError:
        return []
    try:
        lim = max(1, min(int(limit), MAX_RECORDS))
    except (TypeError, ValueError):
        lim = 200
    rows.reverse()                      # 最新的在文件末尾
    return rows[:lim]


def append_record(rec):
    """追加一条并裁剪（超条数或超龄）。返回是否写成功。"""
    r = _normalize(rec)
    if r is None:
        return False
    try:
        rows = []
        if os.path.exists(HISTORY_FILE):
            try:
                with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            old = json.loads(line)
                        except ValueError:
                            continue
                        o = _normalize(old)
                        if o is not None:
                            rows.append(o)
            except OSError:
                rows = []
        rows.append(r)
        cutoff = time.time() - MAX_AGE_DAYS * 86400
        rows = [x for x in rows if _parse_ts(x.get("ts")) >= cutoff]
        if len(rows) > MAX_RECORDS:
            rows = rows[-MAX_RECORDS:]
        d = os.path.dirname(HISTORY_FILE) or "."
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=os.path.basename(HISTORY_FILE) + ".",
                                   suffix=".tmp", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                for x in rows:
                    f.write(json.dumps(x, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, HISTORY_FILE)
            tmp = None
            return True
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
    except Exception:                                  # noqa: BLE001
        return False


def clear_records():
    try:
        if os.path.exists(HISTORY_FILE):
            os.remove(HISTORY_FILE)
        return True
    except OSError:
        return False


_CSV_COLS = ("ts", "kind", "trigger", "task", "status", "sources",
             "copied", "skipped", "failed", "elapsed_s", "source", "dest", "summary")


def to_csv(records):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(("时间", "类型", "触发", "任务名", "结果", "源数量",
                "复制", "跳过", "失败", "耗时秒", "源", "目标", "说明"))
    for r in records or []:
        w.writerow((
            r.get("ts", ""), r.get("kind", ""), r.get("trigger", ""),
            r.get("task", ""), status_label(r.get("status")),
            r.get("sources", 0), r.get("copied", 0), r.get("skipped", 0),
            r.get("failed", 0), r.get("elapsed_s", 0),
            r.get("source", ""), r.get("dest", ""), r.get("summary", ""),
        ))
    return buf.getvalue()
