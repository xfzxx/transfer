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
import uuid

import config

HISTORY_FILE = os.path.join(config.DATA_DIR, ".ftp_transfer_history.jsonl")
MAX_RECORDS = 1000
MAX_AGE_DAYS = 90
MAX_FAILED_ITEMS = 500           # 每条记录最多保留的失败项明细（供「按历史重传」用）

_STATUS_LABELS = {
    "ok": "成功", "partial": "部分失败", "failed": "失败", "stopped": "已停止",
}


def _new_id():
    return "%s-%s" % (time.strftime("%Y%m%d%H%M%S"), uuid.uuid4().hex[:8])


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
    out["id"] = str(out.get("id") or "")
    out["status"] = str(out.get("status") or "")
    out["kind"] = str(out.get("kind") or "transfer")
    out["trigger"] = str(out.get("trigger") or "manual")
    out["task"] = str(out.get("task") or "")
    out["job_id"] = str(out.get("job_id") or "")[:80]
    out["source"] = str(out.get("source") or "")[:1000]
    out["dest"] = str(out.get("dest") or "")[:1000]
    out["summary"] = str(out.get("summary") or "")[:1000]
    out["failed_items"], out["failed_truncated"] = _clean_failed_items(
        out.get("failed_items"), bool(out.get("failed_truncated")))
    return out


def _clean_failed_items(raw, truncated=False):
    """把失败项明细裁成稳定结构 [{pair_id, rel, error}]，最多 MAX_FAILED_ITEMS 条。"""
    clean = []
    if not isinstance(raw, (list, tuple)):
        return clean, truncated
    for x in raw:
        if isinstance(x, dict):
            rel = str(x.get("rel") or "")
            if not rel:
                continue
            clean.append({"pair_id": str(x.get("pair_id") or ""),
                          "rel": rel,
                          "error": str(x.get("error") or "")[:400]})
        elif isinstance(x, (list, tuple)) and len(x) >= 2:
            rel = str(x[0] or "")
            if rel:
                clean.append({"pair_id": "", "rel": rel,
                              "error": str(x[1] or "")[:400]})
        if len(clean) >= MAX_FAILED_ITEMS:
            truncated = True
            break
    return clean, truncated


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
    if not r.get("id"):
        r["id"] = _new_id()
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


def find_record(rec_id):
    """按记录 id 取一条历史（最新在前）。找不到返回 None。"""
    rid = str(rec_id or "")
    if not rid:
        return None
    for r in load_records(MAX_RECORDS):
        if r.get("id") == rid:
            return r
    return None


def sync_status_of_result(res):
    """把 RunResult 映射成历史状态：ok / partial / failed / stopped。"""
    st = str(getattr(res, "status", "") or "")
    if st == "stopped":
        return "stopped"
    failed = int(getattr(res, "failed", 0) or 0) + int(getattr(res, "dirs_failed", 0) or 0)
    if st == "done":
        return "ok" if failed == 0 else "partial"
    if (int(getattr(res, "copied", 0) or 0) + int(getattr(res, "deleted", 0) or 0)
            + int(getattr(res, "skipped", 0) or 0)) > 0:
        return "partial"
    return "failed"


def append_sync_result(job, res, *, trigger="manual", elapsed_s=0.0, extra=None):
    """同步引擎跑完后写一条历史。手动同步 / --run-sync / 按历史重传共用这一份口径。"""
    jb = job if isinstance(job, dict) else {}
    name = str(jb.get("name") or "")
    pairs = len(jb.get("pairs") or [])
    copied = int(getattr(res, "copied", 0) or 0)
    deleted = int(getattr(res, "deleted", 0) or 0)
    skipped = int(getattr(res, "skipped", 0) or 0)
    failed = int(getattr(res, "failed", 0) or 0) + int(getattr(res, "dirs_failed", 0) or 0)
    rec = {
        "kind": "sync",
        "trigger": str(trigger or "manual"),
        "task": name,
        "job_id": str(jb.get("id") or ""),
        "status": sync_status_of_result(res),
        "stopped": str(getattr(res, "status", "") or "") == "stopped",
        "sources": pairs,
        "copied": copied,
        "skipped": skipped,
        "failed": failed,
        "elapsed_s": round(float(elapsed_s or 0.0), 1),
        "source": name,
        "dest": "%d 对目录" % pairs,
        "summary": "复制 %d / 删除 %d / 失败 %d" % (copied, deleted, failed),
        "failed_items": list(getattr(res, "errors", None) or []),
    }
    if extra:
        rec.update(extra)
    return append_record(rec)


def append_sync_failure(job_name, message, *, job_id="", trigger="headless",
                        elapsed_s=0.0, pairs=0):
    """同步没跑起来 / 执行抛异常时也留一条失败历史。"""
    return append_record({
        "kind": "sync", "trigger": str(trigger or "headless"),
        "task": str(job_name or ""), "job_id": str(job_id or ""),
        "status": "failed", "stopped": False,
        "sources": int(pairs or 0), "copied": 0, "skipped": 0, "failed": 1,
        "elapsed_s": round(float(elapsed_s or 0.0), 1),
        "source": str(job_name or ""), "dest": "%d 对目录" % int(pairs or 0),
        "summary": str(message or "")[:1000], "failed_items": [],
    })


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
