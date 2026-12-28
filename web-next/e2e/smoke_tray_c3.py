# -*- coding: utf-8 -*-
"""C3 托盘冒烟：启动 WebView2 窗口 → 发送 WM_CLOSE（模拟点 ×）应收进托盘且进程/服务仍在
→ 发托盘左键回调还原窗口 → 再隐藏 → 发托盘「退出程序」命令应退出进程并停服务。

运行：
  python web-next/e2e/smoke_tray_c3.py          # 源码 web_app.py --c3
  python web-next/e2e/smoke_tray_c3.py --exe    # dist\\文件传输工具.exe --c3
"""
import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import demo_data  # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(HERE))
USER32 = ctypes.windll.user32
EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
USER32.FindWindowW.restype = ctypes.c_void_p
USER32.IsWindowVisible.argtypes = [wintypes.HWND]
USER32.IsWindowVisible.restype = wintypes.BOOL
USER32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
USER32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

WM_CLOSE = 0x0010
WM_TRAY = 0x8000 + 0x21
WM_COMMAND = 0x0111
WM_LBUTTONUP = 0x0202
PORT = 8845


def find_main():
    res = []

    def cb(h, l):
        n = USER32.GetWindowTextLengthW(h)
        if n > 0:
            buf = ctypes.create_unicode_buffer(n + 1)
            USER32.GetWindowTextW(h, buf, n + 1)
            cls = ctypes.create_unicode_buffer(128)
            USER32.GetClassNameW(h, cls, 128)
            if buf.value.startswith("文件传输工具 v") and cls.value.startswith("WindowsForms"):
                res.append(h)
        return True
    USER32.EnumWindows(EnumWindowsProc(cb), 0)
    return res[0] if res else None


def ping():
    try:
        return json.loads(urllib.request.urlopen(
            "http://127.0.0.1:%d/api/ping" % PORT, timeout=1).read().decode())
    except Exception:
        return None


def wait_until(fn, timeout=15.0, step=0.3):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            v = fn()
            if v:
                return v
        except Exception:
            pass
        time.sleep(step)
    return None


def main():
    use_exe = "--exe" in sys.argv
    demo_data.build()
    env = dict(os.environ)
    env["FTP_TRANSFER_DATA_DIR"] = r"D:\AI\99-temp\shot-data"
    env["TRANSFER_WEB_DIR"] = os.path.join(PROJECT, "web-next", "dist")
    if use_exe:
        cmd = [os.path.join(PROJECT, "dist", "文件传输工具.exe")]
    else:
        cmd = [sys.executable, "web_app.py"]
    cmd += ["--c3", "--port", str(PORT)]
    p = subprocess.Popen(cmd, cwd=PROJECT, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    results = []

    def check(name, cond, extra=""):
        results.append((name, bool(cond), extra))
        print(("PASS " if cond else "FAIL ") + name + (" | " + str(extra) if extra else ""))

    try:
        pinged = wait_until(ping, 30, 0.5)
        check("tray_c3_start", bool(pinged) and pinged.get("mode") == "c3", pinged)
        main = wait_until(find_main, 20, 0.4)
        tray = wait_until(lambda: USER32.FindWindowW("TransferToolTrayWnd", None), 10, 0.3)
        check("tray_c3_window_and_tray", bool(main) and bool(tray), "main=%s tray=%s" % (main, tray))
        check("tray_c3_window_visible", bool(main) and bool(USER32.IsWindowVisible(main)))
        # 点 × → 隐藏，进程与本地服务仍在
        USER32.SendMessageW(main, WM_CLOSE, 0, 0)
        time.sleep(1.2)
        check("tray_c3_close_hides_only",
              not USER32.IsWindowVisible(main) and p.poll() is None and bool(ping()),
              "visible=%s alive=%s ping=%s" % (bool(USER32.IsWindowVisible(main)), p.poll() is None, bool(ping())))
        # 托盘左键 → 还原
        USER32.PostMessageW(tray, WM_TRAY, 1, WM_LBUTTONUP)
        time.sleep(1.5)
        check("tray_c3_left_click_restores",
              bool(USER32.IsWindowVisible(main)) and p.poll() is None)
        # 再隐藏 → 托盘「退出程序」→ 进程退出、服务停止
        USER32.SendMessageW(main, WM_CLOSE, 0, 0)
        time.sleep(1.0)
        check("tray_c3_hidden_again", not USER32.IsWindowVisible(main))
        USER32.PostMessageW(tray, WM_COMMAND, 2, 0)
        rc = wait_until(lambda: p.poll() is not None, 15, 0.3)
        check("tray_c3_tray_exit_quits", bool(rc) and not ping(), "rc=%s ping=%s" % (p.poll(), bool(ping())))
    finally:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    fails = [r for r in results if not r[1]]
    print("SUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
