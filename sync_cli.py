# -*- coding: utf-8 -*-
"""同步的无头命令行入口：`--run-sync <同步任务名>`。

给 Windows 计划任务用：不建窗口、不碰 Tk，直接调 sync_core 引擎；
退出码沿用现有的 SCHEDULE_EXIT_*（0 成功 / 1 部分 / 2 让路 / 3 失败 / 4 起不来）。
"""
import json
import os
import sys
import time
import traceback

import config
import run_history
import state_db
import sync_core


def parse_run_sync_arg(argv):
    """从 argv 里取 `--run-sync <名字>`；没有返回 None。"""
    for i, a in enumerate(argv):
        if a == "--run-sync" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--run-sync="):
            return a.split("=", 1)[1]
    return None


def parse_run_sync_file_arg(argv):
    """从 argv 里取 `--run-sync-file <路径>`；没有返回 None。"""
    for i, a in enumerate(argv):
        if a == "--run-sync-file" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--run-sync-file="):
            return a.split("=", 1)[1]
    return None


def parse_export_sync_arg(argv):
    """`--export-sync <任务名> <xml路径>`；没有返回 None。"""
    for i, a in enumerate(argv):
        if a == "--export-sync" and i + 2 < len(argv):
            return argv[i + 1], argv[i + 2]
    return None


def _safe_name(name):
    s = "".join(c for c in str(name) if c not in '\\/:*?"<>|').strip()
    return s or "sync"


def _emit_json(payload):
    """给批处理/脚本消费的一行 JSON（FFS 批处理命令行也有 JSON 输出）。"""
    try:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def _log_path(name):
    """这条同步任务的日志文件路径（`<SCHEDULE_LOG_DIR>/sync-<任务名>.log`）。"""
    return os.path.join(config.SCHEDULE_LOG_DIR, "sync-%s.log" % _safe_name(name))


def _log(name, msg):
    try:
        os.makedirs(config.SCHEDULE_LOG_DIR, exist_ok=True)
        path = _log_path(name)
        try:
            if os.path.exists(path) and os.path.getsize(path) > 2 * 1024 * 1024:
                rotated = path[:-4] + "-" + time.strftime("%Y%m%d-%H%M%S") + ".log"
                os.replace(path, rotated)
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (config._now_text(), msg))
    except Exception:
        pass


def _find_job(name):
    for j in config.load_sync_jobs().get("jobs", []):
        if j.get("name") == name:
            return j
    return None


_EXIT_BY_STATUS = {
    "ok": config.SCHEDULE_EXIT_OK,
    "partial": config.SCHEDULE_EXIT_PARTIAL,
    "aborted": config.SCHEDULE_EXIT_PARTIAL,
    "skipped": config.SCHEDULE_EXIT_LOCKED,
    "failed": config.SCHEDULE_EXIT_FAILED,
    "error": config.SCHEDULE_EXIT_CANNOT_START,
}


def _record_run(job_name, status, counts=None, when=None, exit_code=None):
    """把这次结果写进「定时任务」页里对应的同步计划任务记录（如果存在）。"""
    try:
        if exit_code is None:
            exit_code = _EXIT_BY_STATUS.get(status, config.SCHEDULE_EXIT_FAILED)
        for rec in config.load_schedules():
            if rec.get("kind") != "sync" or rec.get("job") != job_name:
                continue
            fields = {"last_run": when or config._now_text(),
                      "last_status": status,
                      "last_log": _log_path(job_name),
                      "exit_code": exit_code}
            if counts is not None:
                fields["last_counts"] = counts
            config.update_schedule_run(rec["name"], **fields)
    except Exception:
        pass


def _history_failure(job_name, job, message, t0):
    """无头同步失败也写进运行历史（写明原因，不带可重传明细）。"""
    try:
        run_history.append_sync_failure(
            job_name, message, job_id=(job or {}).get("id") or "",
            trigger="headless", elapsed_s=time.time() - t0,
            pairs=len((job or {}).get("pairs") or []))
    except Exception:                      # noqa: BLE001
        pass


def run_sync_job(job_name, job_override=None, record_schedule=True):
    """无头执行一条命名同步任务。返回进程退出码。"""
    t0 = time.time()
    sync_core.prune_sync_logs()
    if not job_name:
        if sys.stderr:
            sys.stderr.write("[无头] --run-sync 没有给出同步任务名\n")
        _emit_json({"ok": False, "status": "cannot_start", "job": "",
                    "exit_code": config.SCHEDULE_EXIT_CANNOT_START,
                    "error": "没有给出同步任务名"})
        return config.SCHEDULE_EXIT_CANNOT_START
    job = job_override if job_override is not None else _find_job(job_name)
    if job is None:
        if sys.stderr:
            sys.stderr.write("[无头] 配置里没有名为 %r 的同步任务\n" % job_name)
        _log(job_name, "起不来：配置里没有这个同步任务")
        _emit_json({"ok": False, "status": "cannot_start", "job": job_name,
                    "exit_code": config.SCHEDULE_EXIT_CANNOT_START,
                    "error": "配置里没有这个同步任务"})
        return config.SCHEDULE_EXIT_CANNOT_START
    profiles, _active = config.load_profiles()
    db = state_db.TransferStateDB(config.STATE_DB_FILE)
    try:
        db.ensure_schema()
    except Exception as e:                  # noqa: BLE001
        if sys.stderr:
            sys.stderr.write("[无头] 状态库不可用：%s\n" % e)
        _log(job_name, "起不来：状态库不可用：%s" % e)
        _emit_json({"ok": False, "status": "cannot_start", "job": job_name,
                    "exit_code": config.SCHEDULE_EXIT_CANNOT_START,
                    "error": "状态库不可用：%s" % e})
        return config.SCHEDULE_EXIT_CANNOT_START

    engine = sync_core.SyncEngine(
        db, log=lambda m: _log(job_name, m),
        retry_count=config.DEFAULT_RETRY_COUNT,
        ftp_timeout=config.DEFAULT_TIMEOUT_S)
    _last = [0.0, None]

    def _progress(d):
        now = time.time()
        phase = d.get("phase")
        if phase == _last[1] and now - _last[0] < 1.0:
            return
        _last[0], _last[1] = now, phase
        if phase == "scan":
            _log(job_name, "进度 scan：%s 已发现 %d 个文件 %.1f MB" % (
                "左端" if d.get("side") == "left" else "右端",
                int(d.get("files", 0)), int(d.get("bytes", 0)) / 1048576.0))
        elif phase in ("sort", "classify", "baseline"):
            _log(job_name, "进度 %s：%d / %d" % (
                phase, int(d.get("files", 0)), int(d.get("total", 0))))
        elif phase == "run":
            _log(job_name, "进度 run：%d / %d，复制=%d 删除=%d 失败=%d，"
                 "%.1f MB / %.1f MB" % (
                     int(d.get("done", 0)), int(d.get("total", 0)),
                     int(d.get("copied", 0)), int(d.get("deleted", 0)),
                     int(d.get("failed", 0)),
                     int(d.get("bytes_done", 0)) / 1048576.0,
                     int(d.get("bytes_total", 0)) / 1048576.0))

    try:
        plan = engine.build_plan(job, profiles, progress=_progress)
        res = engine.execute(job, plan, profiles, progress=_progress)
    except state_db.TaskLockedError:
        _log(job_name, "已有任务在运行，本次让路")
        if record_schedule:
            _record_run(job_name, "skipped",
                        {"copied": 0, "skipped": 0, "failed": 0,
                         "duration_ms": int((time.time() - t0) * 1000)},
                        exit_code=config.SCHEDULE_EXIT_LOCKED)
        _emit_json({"ok": False, "status": "locked", "job": job_name,
                    "exit_code": config.SCHEDULE_EXIT_LOCKED,
                    "error": "已有任务在运行", "duration_s": round(time.time() - t0, 3)})
        return config.SCHEDULE_EXIT_LOCKED
    except sync_core.SyncError as e:
        _log(job_name, "失败：%s" % e)
        if record_schedule:
            _record_run(job_name, "failed",
                        {"copied": 0, "skipped": 0, "failed": 1,
                         "duration_ms": int((time.time() - t0) * 1000)},
                        exit_code=config.SCHEDULE_EXIT_FAILED)
        _history_failure(job_name, job, str(e), t0)
        _emit_json({"ok": False, "status": "failed", "job": job_name,
                    "exit_code": config.SCHEDULE_EXIT_FAILED,
                    "error": str(e), "duration_s": round(time.time() - t0, 3)})
        return config.SCHEDULE_EXIT_FAILED
    except Exception as e:                  # noqa: BLE001
        _log(job_name, "异常：%s" % e)
        _log(job_name, traceback.format_exc())
        if record_schedule:
            _record_run(job_name, "failed",
                        {"copied": 0, "skipped": 0, "failed": 1,
                         "duration_ms": int((time.time() - t0) * 1000)},
                        exit_code=config.SCHEDULE_EXIT_FAILED)
        _history_failure(job_name, job, str(e), t0)
        _emit_json({"ok": False, "status": "failed", "job": job_name,
                    "exit_code": config.SCHEDULE_EXIT_FAILED,
                    "error": str(e), "duration_s": round(time.time() - t0, 3)})
        return config.SCHEDULE_EXIT_FAILED

    duration_ms = int((time.time() - t0) * 1000)
    counts = {"copied": res.copied + res.deleted + res.renamed,
              "skipped": res.skipped, "failed": res.failed + res.dirs_failed,
              "deleted": res.deleted, "renamed": res.renamed,
              "bytes": int(getattr(res, "bytes_done", 0) or 0),
              "duration_ms": duration_ms}
    status_map = {"done": "ok", "partial": "partial", "stopped": "aborted",
                  "error": "failed"}
    if res.status == "done":
        code = config.SCHEDULE_EXIT_OK
    elif res.status in ("partial", "stopped"):
        code = config.SCHEDULE_EXIT_PARTIAL
    else:
        code = config.SCHEDULE_EXIT_FAILED
    if record_schedule:
        _record_run(job_name, status_map.get(res.status, "failed"), counts,
                    exit_code=code)
    try:
        hist_job = dict(job) if isinstance(job, dict) else {"name": job_name}
        hist_job["name"] = job_name
        run_history.append_sync_result(
            hist_job, res, trigger="headless", elapsed_s=time.time() - t0)
    except Exception:                      # noqa: BLE001
        pass
    _log(job_name, "结束：%s（复制 %d / 删除 %d / 改名 %d / 跳过 %d / 失败 %d）" % (
        res.status, res.copied, res.deleted, res.renamed, res.skipped,
        res.failed))
    payload = {"ok": code == config.SCHEDULE_EXIT_OK, "job": job_name,
               "exit_code": code, "duration_s": round(time.time() - t0, 3)}
    payload.update(res.to_dict())
    _emit_json(payload)
    return code


def run_sync_file(path):
    """`--run-sync-file <JSON>`：单任务 JSON 或命名任务库 JSON 的 active/首个任务。"""
    try:
        with open(path, "rb") as f:
            head = f.read(256)
    except OSError:
        head = b""
    if path.lower().endswith((".ffs_batch", ".ffs_gui", ".xml")) or \
            head.lstrip().startswith(b"<"):
        try:
            from sync_ffs import import_ffs_batch
            job = import_ffs_batch(path)
        except Exception as e:              # noqa: BLE001
            if sys.stderr:
                sys.stderr.write("[无头] 读不了 FFS 配置 %r：%s\n" % (path, e))
            _emit_json({"ok": False, "status": "cannot_start", "job": "",
                        "exit_code": config.SCHEDULE_EXIT_CANNOT_START,
                        "error": "读不了 FFS 配置：%s" % e})
            return config.SCHEDULE_EXIT_CANNOT_START
        if job is None or not job.get("pairs"):
            _emit_json({"ok": False, "status": "cannot_start", "job": "",
                        "exit_code": config.SCHEDULE_EXIT_CANNOT_START,
                        "error": "FFS 配置没有有效目录对"})
            return config.SCHEDULE_EXIT_CANNOT_START
        name = job.get("name") or os.path.splitext(os.path.basename(path))[0]
        return run_sync_job(name, job_override=job, record_schedule=False)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:                  # noqa: BLE001
        if sys.stderr:
            sys.stderr.write("[无头] 读不了同步任务文件 %r：%s\n" % (path, e))
        _emit_json({"ok": False, "status": "cannot_start", "job": "",
                    "exit_code": config.SCHEDULE_EXIT_CANNOT_START,
                    "error": "读不了同步任务文件：%s" % e})
        return config.SCHEDULE_EXIT_CANNOT_START
    raw_job = data
    if isinstance(data, dict) and isinstance(data.get("jobs"), list):
        jobs = data.get("jobs") or []
        active = data.get("active")
        raw_job = next((j for j in jobs if isinstance(j, dict)
                        and j.get("id") == active), None)
        if raw_job is None and jobs:
            raw_job = jobs[0]
    job = config._clean_sync_job(raw_job)
    if job is None or not job.get("pairs"):
        if sys.stderr:
            sys.stderr.write("[无头] 同步任务文件里没有有效任务/目录对：%r\n" % path)
        _emit_json({"ok": False, "status": "cannot_start", "job": "",
                    "exit_code": config.SCHEDULE_EXIT_CANNOT_START,
                    "error": "同步任务文件里没有有效任务/目录对"})
        return config.SCHEDULE_EXIT_CANNOT_START
    name = job.get("name") or os.path.splitext(os.path.basename(path))[0]
    return run_sync_job(name, job_override=job, record_schedule=False)


def export_sync_job(name, path):
    """把命名同步任务导出为 FFS BATCH XML。返回退出码。"""
    job = _find_job(name)
    if job is None:
        _emit_json({"ok": False, "status": "cannot_start", "job": name,
                    "exit_code": config.SCHEDULE_EXIT_CANNOT_START,
                    "error": "配置里没有这个同步任务"})
        return config.SCHEDULE_EXIT_CANNOT_START
    try:
        from sync_ffs import export_ffs_batch
        profiles, _active = config.load_profiles()
        export_ffs_batch(job, path, profiles=profiles)
    except Exception as e:                  # noqa: BLE001
        _emit_json({"ok": False, "status": "error", "job": name,
                    "exit_code": config.SCHEDULE_EXIT_CANNOT_START,
                    "error": "导出 FFS XML 失败：%s" % e})
        return config.SCHEDULE_EXIT_CANNOT_START
    _emit_json({"ok": True, "status": "exported", "job": name,
                "path": path, "exit_code": 0})
    return 0
