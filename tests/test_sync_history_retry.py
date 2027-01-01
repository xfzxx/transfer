# -*- coding: utf-8 -*-
"""--run-sync 写运行历史；手动同步按历史只重传失败项。"""
import time
from types import SimpleNamespace

import config
import run_history
import state_db
import sync_cli
import sync_core
import sync_tab


def _wait(pred, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return bool(pred())


def _prepare(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SYNC_JOBS_FILE", str(tmp_path / "jobs.json"))
    monkeypatch.setattr(config, "STATE_DB_FILE", str(tmp_path / "state.db"))
    monkeypatch.setattr(config, "SCHEDULE_FILE", str(tmp_path / "sched.json"))
    monkeypatch.setattr(config, "SCHEDULE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(run_history, "HISTORY_FILE", str(tmp_path / "hist.jsonl"))
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    job = config._clean_sync_job({
        "id": "j-cli", "name": "每日同步", "variant": "backup", "threads": 1,
        "pairs": [{"id": "p-cli",
                   "left": {"kind": "local", "path": str(left)},
                   "right": {"kind": "local", "path": str(right)}}]})
    config.save_sync_jobs({"active": job["id"], "jobs": [job]})
    return left, right


def test_history_sync_fields_and_find(tmp_path, monkeypatch):
    monkeypatch.setattr(run_history, "HISTORY_FILE", str(tmp_path / "hist.jsonl"))
    res = sync_core.RunResult(total=2)
    res.status = "partial"
    res.copied = 1
    res.skipped = 0
    res.failed = 1
    res.errors = [{"pair_id": "p1", "rel": "a.dcm", "error": "拒绝访问"}]
    job = {"id": "j1", "name": "任务甲", "pairs": [{}, {}]}
    assert run_history.append_sync_result(job, res, trigger="headless", elapsed_s=1.25)
    rec = run_history.load_records(kind="sync")[0]
    assert rec["id"] and rec["trigger"] == "headless" and rec["job_id"] == "j1"
    assert rec["status"] == "partial" and rec["failed"] == 1
    assert rec["failed_items"] == [
        {"pair_id": "p1", "rel": "a.dcm", "error": "拒绝访问"}]
    assert run_history.find_record(rec["id"])["task"] == "任务甲"
    assert run_history.find_record("nope") is None
    assert run_history.append_sync_failure("任务甲", "起不来", job_id="j1", pairs=2)
    latest = run_history.load_records(kind="sync")[0]
    assert latest["status"] == "failed" and latest["summary"] == "起不来"
    assert latest["failed_items"] == []


def test_run_sync_cli_writes_history(tmp_path, monkeypatch):
    left, right = _prepare(tmp_path, monkeypatch)
    (left / "a.dcm").write_bytes(b"AAAA")
    assert sync_cli.run_sync_job("每日同步") == config.SCHEDULE_EXIT_OK
    recs = run_history.load_records(kind="sync")
    assert len(recs) == 1
    rec = recs[0]
    assert rec["trigger"] == "headless" and rec["task"] == "每日同步"
    assert rec["job_id"] == "j-cli" and rec["status"] == "ok"
    assert rec["copied"] == 1 and rec["failed"] == 0 and rec["failed_items"] == []
    assert (right / "a.dcm").read_bytes() == b"AAAA"


def test_run_sync_cli_failure_writes_history(tmp_path, monkeypatch):
    left, right = _prepare(tmp_path, monkeypatch)
    (left / "a.dcm").write_bytes(b"A")
    right.rmdir()                       # 目标目录没了 → 起不来/失败
    rc = sync_cli.run_sync_job("每日同步")
    assert rc in (config.SCHEDULE_EXIT_FAILED, config.SCHEDULE_EXIT_PARTIAL)
    recs = run_history.load_records(kind="sync")
    assert recs and recs[0]["trigger"] == "headless"
    assert recs[0]["status"] in ("failed", "partial")
    assert recs[0]["summary"]


def test_sync_retry_from_history_only_failed_items(tmp_path, monkeypatch):
    left, right = _prepare(tmp_path, monkeypatch)
    (left / "good.txt").write_bytes(b"GOOD")
    (left / "fail.txt").write_bytes(b"FAIL")
    # 关掉原生批量复制，走 Python 路径以便注入一次失败
    monkeypatch.setattr(sync_core, "sync_native", None)
    box = {"fail": True}
    orig_item = sync_core.SyncEngine._run_item

    def flaky(self, job, item, left_ep, right_ep, stamp, stop_event):
        if box["fail"] and item.rel == "fail.txt":
            raise sync_core.SyncError("注入失败")
        return orig_item(self, job, item, left_ep, right_ep, stamp, stop_event)

    monkeypatch.setattr(sync_core.SyncEngine, "_run_item", flaky)
    monkeypatch.setattr(sync_tab.notify_win, "notify", lambda *a, **k: None)

    root = __import__("tkinter").Tk()
    root.withdraw()
    try:
        db = state_db.TransferStateDB(config.STATE_DB_FILE)
        db.ensure_schema()
        host = SimpleNamespace(root=root, ftp_profiles=[],
                               retry_count=0, ftp_timeout=10)
        tab = sync_tab.SyncTab(host, root, db)
        assert tab.compare() is True
        assert _wait(lambda: tab.public_state()["status"] == "ready")
        assert tab.start() is True
        assert _wait(lambda: tab.public_state()["status"] in ("done", "partial", "error", "stopped"))
        manual = [r for r in run_history.load_records(kind="sync")
                  if r["trigger"] == "manual"]
        assert _wait(lambda: any(r["trigger"] == "manual" for r in run_history.load_records(kind="sync")))
        manual = [r for r in run_history.load_records(kind="sync")
                  if r["trigger"] == "manual"]
        assert len(manual) == 1, (tab.public_state()["status"], tab.public_state()["message"], tab.public_state()["log"][-6:], run_history.load_records())
        rec = manual[0]
        assert rec["status"] == "partial" and rec["failed"] == 1
        assert len(rec["failed_items"]) == 1
        assert rec["failed_items"][0]["rel"] == "fail.txt"
        assert rec["failed_items"][0]["pair_id"] == "p-cli"
        assert not (right / "fail.txt").exists()
        assert (right / "good.txt").read_bytes() == b"GOOD"

        # 放开注入后，按历史只重传失败的 fail.txt（good.txt 不重做）
        box["fail"] = False
        ok, msg = tab.retry_from_history(rec["id"])
        assert ok, msg
        assert _wait(lambda: any(r["trigger"] == "retry" for r in run_history.load_records(kind="sync")))
        assert (right / "fail.txt").read_bytes() == b"FAIL"
        retry_rec = [r for r in run_history.load_records(kind="sync")
                     if r["trigger"] == "retry"]
        assert len(retry_rec) == 1
        assert retry_rec[0]["status"] == "ok" and retry_rec[0]["copied"] == 1
        assert retry_rec[0]["failed"] == 0

        # 旧记录（无失败明细）拒绝；不存在记录拒绝
        assert tab.retry_from_history("missing")[0] is False
    finally:
        root.destroy()
