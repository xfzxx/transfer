# -*- coding: utf-8 -*-
"""同步类定时任务的运行痕迹（last_run/last_log）与界面刷新后能读到最新记录。"""
import os
import sys
from types import SimpleNamespace

import config
import state_db
import sync_cli
import sched_tab


def _prepare(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SYNC_JOBS_FILE", str(tmp_path / "jobs.json"))
    monkeypatch.setattr(config, "STATE_DB_FILE", str(tmp_path / "state.db"))
    monkeypatch.setattr(config, "SCHEDULE_FILE", str(tmp_path / "sched.json"))
    monkeypatch.setattr(config, "SCHEDULE_LOG_DIR", str(tmp_path / "logs"))
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "a.dcm").write_bytes(b"AAAA")
    job = config._clean_sync_job({
        "id": "j-trace", "name": "默认同步", "variant": "backup",
        "pairs": [{"id": "p-trace",
                   "left": {"kind": "local", "path": str(left)},
                   "right": {"kind": "local", "path": str(right)}}]})
    config.save_sync_jobs({"active": job["id"], "jobs": [job]})
    config.save_schedule({
        "name": "同步-默认同步", "enabled": True,
        "kind": "sync", "job": "默认同步",
        "trigger": {"type": "daily", "time": "00:30"},
        "params": {"kind": "sync", "job": "默认同步"}})
    return tmp_path / "logs"


def test_run_sync_job_writes_last_run_log_and_exit_code(tmp_path, monkeypatch):
    logs = _prepare(tmp_path, monkeypatch)
    rc = sync_cli.run_sync_job("默认同步")
    assert rc == config.SCHEDULE_EXIT_OK
    rec = config.load_schedules()[0]
    assert rec.get("last_run"), "无头跑完应把上次运行时间写回计划任务记录"
    assert rec.get("last_status") == "ok"
    counts = rec.get("last_counts") or {}
    assert counts.get("copied") == 1 and counts.get("skipped") == 0
    assert counts.get("failed") == 0 and counts.get("deleted") == 0
    assert counts.get("bytes") == 4 and counts.get("duration_ms") is not None
    assert rec.get("exit_code") == 0
    expected_log = os.path.join(str(logs), "sync-默认同步.log")
    assert rec.get("last_log") == expected_log
    assert os.path.isfile(expected_log)
    # 详情展示带耗时/传输量/退出码；列表行保持精简
    full = sched_tab._sched_last_text(rec)
    assert "耗时" in full and "传输 4 B" in full and "退出码 0" in full
    brief = sched_tab._sched_last_text(rec, brief=True)
    assert "耗时" not in brief and "退出码" not in brief


def test_locked_run_records_skipped_status(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    db = state_db.TransferStateDB(config.STATE_DB_FILE)
    db.ensure_schema()
    tid = db.claim_task("local", "x", "local", "y", "copy", set(), 0)
    try:
        assert sync_cli.run_sync_job("默认同步") == config.SCHEDULE_EXIT_LOCKED
    finally:
        db.finish_task_short(tid, "finished", 0, 0, 0, 0, "")
    rec = config.load_schedules()[0]
    assert rec.get("last_status") == "skipped"
    assert rec.get("exit_code") == config.SCHEDULE_EXIT_LOCKED
    assert rec.get("last_run")
    assert rec.get("last_log")
    assert (rec.get("last_counts") or {}).get("duration_ms") is not None


def test_refresh_status_reloads_schedule_records_from_disk(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    # 模拟界面是昨天加载的旧列表（还没有 last_run）
    old = config.load_schedules()
    assert "last_run" not in old[0]

    # 无头任务跑完写回磁盘
    sync_cli.run_sync_job("默认同步")

    stub = sched_tab.SchedTab.__new__(sched_tab.SchedTab)
    stub._host = SimpleNamespace(
        sched_tasks=old,
        sched_status={},
        sched_checked_at="",
        sched_banner_label=SimpleNamespace(configure=lambda **kw: None),
        sched_banner=SimpleNamespace(grid=lambda: None, grid_remove=lambda: None),
    )
    stub._launch_argv_prefix = lambda: [sys.executable]
    stub._headless_task = None
    stub._ui = SimpleNamespace(_update_log=lambda *a, **k: None)
    stub._sched_selected_name = lambda: "同步-默认同步"
    redrawn = {}
    stub._sched_redraw = lambda select=None: redrawn.setdefault("sel", select)

    monkeypatch.setattr(sched_tab, "_schtasks_query_target",
                        lambda name: ("ok", sys.executable))
    monkeypatch.setattr(sched_tab, "_same_exe", lambda a, b: True)

    stub._sched_refresh_status()
    assert stub.sched_tasks[0].get("last_run"), "刷新状态后应看到无头任务写回的上次运行"
    assert stub.sched_tasks[0].get("last_status") == "ok"
    assert redrawn.get("sel") == "同步-默认同步"
