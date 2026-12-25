# -*- coding: utf-8 -*-
"""同步的无头命令行入口：`--run-sync <同步任务名>`。

给 Windows 计划任务用：不建窗口、不碰 Tk，直接调 sync_core 引擎；
退出码沿用现有的 SCHEDULE_EXIT_*（0 成功 / 1 部分 / 2 让路 / 3 失败 / 4 起不来）。
"""
import os
import sys
import traceback

import config
import notify_win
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


def _safe_name(name):
    s = "".join(c for c in str(name) if c not in '\\/:*?"<>|').strip()
    return s or "sync"


def _log(name, msg):
    try:
        os.makedirs(config.SCHEDULE_LOG_DIR, exist_ok=True)
        path = os.path.join(config.SCHEDULE_LOG_DIR,
                            "sync-%s.log" % _safe_name(name))
        with open(path, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (config._now_text(), msg))
    except Exception:
        pass


def _find_job(name):
    for j in config.load_sync_jobs().get("jobs", []):
        if j.get("name") == name:
            return j
    return None


def _record_run(job_name, status, counts=None, when=None):
    """把这次结果写进「定时任务」页里对应的同步计划任务记录（如果存在）。"""
    try:
        for rec in config.load_schedules():
            if rec.get("kind") != "sync" or rec.get("job") != job_name:
                continue
            fields = {"last_run": when or config._now_text(),
                      "last_status": status}
            if counts is not None:
                fields["last_counts"] = counts
            config.update_schedule_run(rec["name"], **fields)
    except Exception:
        pass


def run_sync_job(job_name):
    """无头执行一条命名同步任务。返回进程退出码。"""
    if not job_name:
        sys.stderr.write("[无头] --run-sync 没有给出同步任务名\n")
        return config.SCHEDULE_EXIT_CANNOT_START
    job = _find_job(job_name)
    if job is None:
        sys.stderr.write("[无头] 配置里没有名为 %r 的同步任务\n" % job_name)
        _log(job_name, "起不来：配置里没有这个同步任务")
        return config.SCHEDULE_EXIT_CANNOT_START
    profiles, _active = config.load_profiles()
    db = state_db.TransferStateDB(config.STATE_DB_FILE)
    try:
        db.ensure_schema()
    except Exception as e:                  # noqa: BLE001
        sys.stderr.write("[无头] 状态库不可用：%s\n" % e)
        _log(job_name, "起不来：状态库不可用：%s" % e)
        return config.SCHEDULE_EXIT_CANNOT_START

    engine = sync_core.SyncEngine(
        db, log=lambda m: _log(job_name, m),
        retry_count=config.DEFAULT_RETRY_COUNT,
        ftp_timeout=config.DEFAULT_TIMEOUT_S)
    try:
        plan = engine.build_plan(job, profiles)
        res = engine.execute(job, plan, profiles)
    except state_db.TaskLockedError:
        _log(job_name, "已有任务在运行，本次让路")
        _record_run(job_name, "skipped", {"copied": 0, "skipped": 0, "failed": 0})
        return config.SCHEDULE_EXIT_LOCKED
    except sync_core.SyncError as e:
        _log(job_name, "失败：%s" % e)
        _record_run(job_name, "failed", {"copied": 0, "skipped": 0, "failed": 1})
        return config.SCHEDULE_EXIT_FAILED
    except Exception as e:                  # noqa: BLE001
        _log(job_name, "异常：%s" % e)
        _log(job_name, traceback.format_exc())
        _record_run(job_name, "failed", {"copied": 0, "skipped": 0, "failed": 1})
        return config.SCHEDULE_EXIT_FAILED

    counts = {"copied": res.copied + res.deleted + res.renamed,
              "skipped": res.skipped, "failed": res.failed + res.dirs_failed}
    status_map = {"done": "ok", "partial": "partial", "stopped": "aborted",
                  "error": "failed"}
    _record_run(job_name, status_map.get(res.status, "failed"), counts)
    _log(job_name, "结束：%s（复制 %d / 删除 %d / 改名 %d / 跳过 %d / 失败 %d）" % (
        res.status, res.copied, res.deleted, res.renamed, res.skipped,
        res.failed))
    try:
        notify_win.notify(
            "定时同步：" + job_name,
            "复制 %d / 删除 %d / 失败 %d" % (
                res.copied + res.renamed, res.deleted, res.failed),
            error=(res.status != "done"))
    except Exception:
        pass
    if res.status == "done":
        return config.SCHEDULE_EXIT_OK
    if res.status in ("partial", "stopped"):
        return config.SCHEDULE_EXIT_PARTIAL
    return config.SCHEDULE_EXIT_FAILED
