# -*- coding: utf-8 -*-
"""实时同步的文件监控小工具（watchdog；只看本地目录）。

只负责"发现变化 → 防抖 → 回调"；真正怎么对比/同步由 SyncTab / 引擎决定。
`watchdog` 懒导入：不装它也不影响其它功能，只是实时监控用不了。
"""
import os
import threading
import time

import sync_rules as R

try:
    from watchdog.observers import Observer
    from watchdog.events import FileSystemEventHandler
except ImportError:                 # 没装 watchdog：构造时报错，其余功能照常
    Observer = None
    FileSystemEventHandler = object


class _Handler(FileSystemEventHandler):
    def __init__(self, watcher):
        super().__init__()
        self._w = watcher

    def on_any_event(self, event):
        try:
            if getattr(event, "is_directory", False) and \
                    getattr(event, "event_type", "") == "modified":
                return
            self._w._notify(event)
        except Exception:
            pass


class RealtimeWatcher(object):
    """递归监控若干本地目录；有变化后静默 debounce_s 秒再回调 on_change。"""

    def __init__(self, roots, on_change, debounce_s=2.0, log=None,
                 observer_factory=None):
        self.roots = [os.path.abspath(r) for r in (roots or []) if r]
        self.on_change = on_change
        self.debounce_s = max(0.0, float(debounce_s))
        self._log = log or (lambda m: None)
        self._observer_factory = observer_factory or Observer
        self._stop = threading.Event()
        self._dirty = threading.Event()
        self._last = 0.0
        self._observer = None
        self._thread = None

    def _notify(self, event):
        p = str(getattr(event, "src_path", "") or "").replace("\\", "/")
        if p:
            # 忽略我们自己的版本目录/临时文件（否则一次同步可能触发下一次）
            if R.is_reserved_rel(p):
                return
        self._last = time.time()
        self._dirty.set()

    def start(self):
        if not self.roots:
            raise ValueError("没有可监控的本地目录")
        if self._observer_factory is None:
            raise RuntimeError("没有安装 watchdog（pip install -r requirements.txt）")
        handler = _Handler(self)
        obs = self._observer_factory()
        for r in self.roots:
            obs.schedule(handler, r, recursive=True)
        obs.start()
        self._observer = obs
        self._thread = threading.Thread(target=self._loop, name="sync-realtime",
                                        daemon=True)
        self._thread.start()

    def _loop(self):
        while not self._stop.is_set():
            if not self._dirty.wait(0.2):
                continue
            while not self._stop.is_set() and \
                    (time.time() - self._last) < self.debounce_s:
                time.sleep(0.1)
            if self._stop.is_set():
                break
            self._dirty.clear()
            try:
                self.on_change()
            except Exception as e:          # noqa: BLE001
                self._log("实时监控回调失败：%s" % e)

    def stop(self):
        self._stop.set()
        self._dirty.set()
        obs = self._observer
        if obs is not None:
            try:
                obs.stop()
            except Exception:
                pass
            try:
                obs.join(timeout=3.0)
            except Exception:
                pass
        th = self._thread
        if th is not None and th is not threading.current_thread():
            th.join(timeout=3.0)

    def is_alive(self):
        return bool(self._thread is not None and self._thread.is_alive()
                    and not self._stop.is_set())
