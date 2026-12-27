# -*- coding: utf-8 -*-
"""无控制台的窗口版 exe（sys.stderr / sys.stdout 为 None）下，无头入口不许崩。"""
import sys

import app_bootstrapper
import config
import sync_cli


def test_run_sync_job_missing_job_with_none_streams(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(config, "SCHEDULE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(sync_cli, "_find_job", lambda name: None)

    rc = sync_cli.run_sync_job("__no_such_job__")

    assert rc == config.SCHEDULE_EXIT_CANNOT_START


def test_run_sync_job_empty_name_with_none_stderr(monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", None)

    rc = sync_cli.run_sync_job("")

    assert rc == config.SCHEDULE_EXIT_CANNOT_START


def test_run_headless_missing_task_with_none_stderr(monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(app_bootstrapper.config, "load_schedules", lambda: [])

    assert app_bootstrapper._run_headless("", {}) == config.SCHEDULE_EXIT_CANNOT_START
    assert app_bootstrapper._run_headless("__no_such_task__", {}) == (
        config.SCHEDULE_EXIT_CANNOT_START)
