# -*- coding: utf-8 -*-
"""托盘图标创建、左键回调、菜单命令回调与停止清理（需要交互式桌面/通知区域）。"""

import ctypes
import time

import pytest

import tray_win


def test_tray_icon_callbacks_and_stop():
    hits = []
    t = tray_win.TrayIcon(
        tooltip="文件传输工具测试",
        on_show=lambda: hits.append("show"),
        on_exit=lambda: hits.append("exit"))
    if not t.start():
        pytest.skip("当前会话没有通知区域")
    try:
        u = ctypes.windll.user32
        u.FindWindowW.restype = ctypes.c_void_p
        hwnd = u.FindWindowW("TransferToolTrayWnd", None)
        assert hwnd
        u.PostMessageW(hwnd, tray_win.WM_TRAY, 1, tray_win.WM_LBUTTONUP)
        u.PostMessageW(hwnd, tray_win.WM_COMMAND, 1, 0)
        u.PostMessageW(hwnd, tray_win.WM_COMMAND, 2, 0)
        for _ in range(60):
            if len(hits) >= 3:
                break
            time.sleep(0.05)
        assert hits == ["show", "show", "exit"]
    finally:
        t.stop()
    assert t.available is False


def test_try_add_failure_records_error(monkeypatch):
    t = tray_win.TrayIcon()
    t._nid = tray_win._NOTIFYICONDATAW()
    fake_shell = type("FakeShell", (), {"Shell_NotifyIconW": staticmethod(lambda *a: 0)})()
    monkeypatch.setattr(tray_win, "_shell32", fake_shell)
    assert t._try_add() is False
    assert t.available is False
    assert "NIM_ADD" in t.last_error
    assert t.describe() == "未创建：" + t.last_error
