# -*- coding: utf-8 -*-
"""实时监控（watchdog）的最基本判据：本地文件变化 → 防抖后回调。"""
import threading

import pytest

from sync_realtime import RealtimeWatcher

try:
    from watchdog.observers.polling import PollingObserver
except ImportError:
    PollingObserver = None


def test_watcher_triggers_on_local_change(tmp_path):
    if PollingObserver is None:
        pytest.skip("没装 watchdog")
    ev = threading.Event()
    calls = []

    def on_change():
        calls.append(1)
        ev.set()

    w = RealtimeWatcher([str(tmp_path)], on_change, debounce_s=0.2,
                        observer_factory=lambda: PollingObserver(timeout=0.1))
    w.start()
    try:
        (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
        assert ev.wait(6.0), "文件变了但监控没有回调"
    finally:
        w.stop()
    assert calls and not w.is_alive()


def test_watcher_ignores_reserved_paths(tmp_path):
    if PollingObserver is None:
        pytest.skip("没装 watchdog")
    ev = threading.Event()
    w = RealtimeWatcher([str(tmp_path)], ev.set, debounce_s=0.1,
                        observer_factory=lambda: PollingObserver(timeout=0.1))
    w.start()
    try:
        d = tmp_path / ".transfer_versions" / "x"
        d.mkdir(parents=True)
        (d / "a.txt").write_text("x", encoding="utf-8")
        assert not ev.wait(1.0)
    finally:
        w.stop()
