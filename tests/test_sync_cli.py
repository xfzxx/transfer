# -*- coding: utf-8 -*-
"""同步无头命令行（--run-sync）与同步计划任务记录的判据。"""
import datetime
import json

import config
import state_db
import sync_cli
import sync_ffs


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


def test_parse_run_sync_file_arg():
    assert sync_cli.parse_run_sync_file_arg(["--run-sync-file", "job.json"]) \
        == "job.json"
    assert sync_cli.parse_run_sync_file_arg(["--run-sync-file=job.json"]) \
        == "job.json"
    assert sync_cli.parse_run_sync_file_arg(["--run-sync", "X"]) is None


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


def test_run_sync_job_prints_json_result(tmp_path, monkeypatch, capsys):
    left, right = _prepare(tmp_path, monkeypatch)
    _write(left / "a.dcm", b"AAAA")
    rc = sync_cli.run_sync_job("每日同步")
    assert rc == config.SCHEDULE_EXIT_OK
    lines = [x for x in capsys.readouterr().out.splitlines()
             if x.strip().startswith("{")]
    assert lines
    payload = json.loads(lines[-1])
    assert payload["ok"] is True and payload["status"] == "done"
    assert payload["copied"] == 1 and payload["exit_code"] == 0
    assert payload["duration_s"] >= 0


def test_run_sync_file_single_job(tmp_path, monkeypatch, capsys):
    left, right = _prepare(tmp_path, monkeypatch)
    _write(left / "a.dcm", b"AAAA")
    job = config.load_sync_jobs()["jobs"][0]
    path = tmp_path / "single-job.json"
    path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    rc = sync_cli.run_sync_file(str(path))
    assert rc == config.SCHEDULE_EXIT_OK
    assert (right / "a.dcm").read_bytes() == b"AAAA"
    payload = json.loads([x for x in capsys.readouterr().out.splitlines()
                          if x.startswith("{")][-1])
    assert payload["ok"] is True and payload["copied"] == 1


def test_export_sync_job_xml(tmp_path, monkeypatch, capsys):
    left, right = _prepare(tmp_path, monkeypatch)
    _write(left / "a.dcm", b"AAAA")
    out = tmp_path / "export.ffs_batch"
    rc = sync_cli.export_sync_job("每日同步", str(out))
    assert rc == config.SCHEDULE_EXIT_OK and out.exists()
    job = sync_ffs.import_ffs_batch(str(out))
    assert job["compare"] == "time_size"
    assert job["pairs"][0]["left"]["path"] == str(left)
    assert job["pairs"][0]["right"]["path"] == str(right)
    payload = json.loads([x for x in capsys.readouterr().out.splitlines()
                          if x.startswith("{")][-1])
    assert payload["ok"] is True and payload["status"] == "exported"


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


def test_once_schedule_converts_date_to_windows_locale_format():
    rec = config._clean_schedule({
        "name": "单次同步", "enabled": True,
        "trigger": {"type": "once", "time": "23:59", "date": "09/20/2026"},
        "kind": "sync", "job": "每日同步"})
    assert rec["trigger"]["date"] == "09/20/2026"   # 配置/界面仍固定 MM/DD/YYYY
    args = config.schtasks_create_args("C:\\app\\tool.exe", rec)
    got = args[args.index("/SD") + 1]
    parsed = None
    for fmt in ("%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            parsed = datetime.datetime.strptime(got, fmt).date()
            break
        except ValueError:
            pass
    assert parsed == datetime.date(2026, 9, 20), got
