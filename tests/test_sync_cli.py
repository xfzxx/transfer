# -*- coding: utf-8 -*-
"""同步无头命令行（--run-sync）与同步计划任务记录的判据。"""
import config
import state_db
import sync_cli


def _write(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _prepare(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SYNC_JOBS_FILE", str(tmp_path / "jobs.json"))
    monkeypatch.setattr(config, "STATE_DB_FILE", str(tmp_path / "state.db"))
    monkeypatch.setattr(config, "SCHEDULE_FILE", str(tmp_path / "sched.json"))
    monkeypatch.setattr(config, "SCHEDULE_LOG_DIR", str(tmp_path / "logs"))
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    job = config._clean_sync_job({
        "id": "j-cli", "name": "每日同步", "variant": "backup",
        "pairs": [{"id": "p-cli",
                   "left": {"kind": "local", "path": str(left)},
                   "right": {"kind": "local", "path": str(right)}}]})
    config.save_sync_jobs({"active": job["id"], "jobs": [job]})
    return left, right


def test_parse_run_sync_arg():
    assert sync_cli.parse_run_sync_arg(["--run-sync", "A"]) == "A"
    assert sync_cli.parse_run_sync_arg(["--run-sync=A"]) == "A"
    assert sync_cli.parse_run_sync_arg(["--run-task", "A"]) is None
    assert sync_cli.parse_run_sync_arg(["--run-sync"]) is None


def test_run_sync_job_success(tmp_path, monkeypatch):
    left, right = _prepare(tmp_path, monkeypatch)
    _write(left / "a.dcm", b"AAAA")
    rc = sync_cli.run_sync_job("每日同步")
    assert rc == config.SCHEDULE_EXIT_OK
    assert (right / "a.dcm").read_bytes() == b"AAAA"
    # 第二次：基线生效 → 仍然 0
    assert sync_cli.run_sync_job("每日同步") == config.SCHEDULE_EXIT_OK
    # 日志写到了
    logs = list((tmp_path / "logs").glob("sync-*.log"))
    assert logs and "结束" in logs[0].read_text(encoding="utf-8")


def test_run_sync_job_missing_name(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    assert sync_cli.run_sync_job("没有这个任务") == config.SCHEDULE_EXIT_CANNOT_START
    assert sync_cli.run_sync_job("") == config.SCHEDULE_EXIT_CANNOT_START


def test_run_sync_job_locked_returns_2(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    db = state_db.TransferStateDB(config.STATE_DB_FILE)
    db.ensure_schema()
    tid = db.claim_task("local", "x", "local", "y", "copy", set(), 0)
    try:
        assert sync_cli.run_sync_job("每日同步") == config.SCHEDULE_EXIT_LOCKED
    finally:
        db.finish_task_short(tid, "finished", 0, 0, 0, 0, "")


def test_run_sync_job_failure_returns_3(tmp_path, monkeypatch):
    left, right = _prepare(tmp_path, monkeypatch)
    _write(left / "a.dcm", b"A")
    # 把目标目录删掉 → 校验失败 → 3
    right.rmdir()
    assert sync_cli.run_sync_job("每日同步") == config.SCHEDULE_EXIT_FAILED


def test_sync_schedule_record_uses_run_sync():
    rec = config._clean_schedule({
        "name": "同步-每日同步", "enabled": True,
        "trigger": {"type": "daily", "time": "02:30"},
        "params": {"kind": "sync", "job": "每日同步"},
        "kind": "sync", "job": "每日同步"})
    assert rec["kind"] == "sync" and rec["job"] == "每日同步"
    cmd = config.schtasks_run_command("C:\\app\\tool.exe", "每日同步",
                                      None, "sync")
    assert "--run-sync" in cmd and "--run-task" not in cmd
    args = config.schtasks_create_args("C:\\app\\tool.exe", rec, None)
    joined = " ".join(args)
    assert "--run-sync" in joined and "每日同步" in joined
    # 普通传输任务仍是 --run-task
    rec2 = config._clean_schedule({"name": "每日备份", "enabled": True,
                                   "trigger": {"type": "daily", "time": "02:30"},
                                   "params": {}})
    assert "kind" not in rec2
    assert "--run-task" in config.schtasks_run_command("x.exe", "每日备份")


def test_sync_schedule_requires_job():
    rec = config._clean_schedule({
        "name": "同步-X", "enabled": True,
        "trigger": {"type": "daily", "time": "02:30"},
        "kind": "sync"})
    assert rec is None
