# -*- coding: utf-8 -*-
"""实窗口截图：分别以 --c3（WebView2 内嵌）与 --portable（便携 Chromium）启动新前端，
找到真实窗口、置前、抓图到 D:\\AI\\99-temp\\win-*.png，然后关闭并检查无残留进程。
运行：python web-next/e2e/capture_windows.py
"""
import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes

from PIL import ImageGrab

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import demo_data  # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(HERE))
PY = sys.executable
DIST = os.path.join(PROJECT, "web-next", "dist")
SHOT_DATA = r"D:\AI\99-temp\shot-data"
OUT_DIR = os.path.join(PROJECT, "docs", "screenshots")
OUT_DIR = r"D:\AI\99-temp"

user32 = ctypes.windll.user32
EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def list_windows():
    out = []

    def cb(h, l):
        if not user32.IsWindowVisible(h):
            return True
        n = user32.GetWindowTextLengthW(h)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(h, buf, n + 1)
        title = buf.value
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(h, cls, 256)
        out.append((h, pid.value, title, cls.value))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return out


def launch(args, port, tag, timeout=40):
    env = dict(os.environ)
    env["FTP_TRANSFER_DATA_DIR"] = SHOT_DATA
    env["TRANSFER_WEB_DIR"] = DIST
    before = {h for h, pid, title, cls in list_windows()}
    p = subprocess.Popen([PY, "web_app.py"] + args + ["--port", str(port)],
                         cwd=PROJECT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    base = "http://127.0.0.1:%d/" % port
    pinged = False
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(base + "api/ping", timeout=1) as r:
                if b"transfer" in r.read():
                    pinged = True
                    break
        except Exception:
            if p.poll() is not None:
                break
        time.sleep(0.5)
    hwnd = None
    t0 = time.time()
    while time.time() - t0 < 20:
        for h, pid, title, cls in list_windows():
            if h not in before and ("文件传输工具" in title or "WebView" in cls or cls == "Chrome_WidgetWin_1"):
                if cls in ("Chrome_WidgetWin_1", "Chrome_WidgetWin_0") or "文件传输工具" in title:
                    hwnd = h
                    info = (pid, title, cls)
                    break
        if hwnd:
            break
        time.sleep(0.4)
    time.sleep(2.0)
    return p, base, pinged, hwnd, info if hwnd else None


def capture(hwnd, path):
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.8)
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    bbox = (rect.left, rect.top, rect.right, rect.bottom)
    img = ImageGrab.grab(bbox=bbox)
    img.save(path)
    return img.size, bbox


def kill_tree(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


def main():
    demo_data.build()
    results = []
    for tag, args, port in (("c3", ["--c3"], 8831), ("portable", ["--portable"], 8832)):
        p, base, pinged, hwnd, info = launch(args, port, tag)
        ok = pinged and hwnd is not None
        extra = "ping=%s hwnd=%s info=%s" % (pinged, hwnd, info)
        if ok:
            path = os.path.join(OUT_DIR, "win-%s.png" % tag)
            size, bbox = capture(hwnd, path)
            extra += " img=%s bbox=%s path=%s" % (size, bbox, path)
            # 再确认新前端已加载（窗口标题/HTML）
            try:
                html = urllib.request.urlopen(base, timeout=3).read().decode("utf-8", "replace")
                extra += " new_frontend=%s" % ("/static/assets/" in html)
            except Exception as e:
                extra += " html_err=%s" % e
            # 通过 /api/quit 优雅关闭（POST/GET 均可试）
            try:
                req = urllib.request.Request(base + "api/quit", data=b"{}",
                                             headers={"Content-Type": "application/json"}, method="POST")
                urllib.request.urlopen(req, timeout=5).read()
            except Exception:
                pass
            time.sleep(2.0)
        if p.poll() is None:
            kill_tree(p.pid)
        time.sleep(1.0)
        results.append((tag, ok, extra))
        print(("PASS " if ok else "FAIL ") + tag + " | " + extra)
    # 残留进程检查
    time.sleep(0.5)
    q = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        "Get-Process | Where-Object { $_.ProcessName -match '文件传输|chrome' } | Where-Object { $_.Path -like '*05-code*' -or $_.ProcessName -match '文件传输' } | Select-Object -ExpandProperty Id"],
                       capture_output=True, text=True)
    leftover = (q.stdout or "").strip()
    print(("PASS" if not leftover else "FAIL") + " no_leftover_process | " + leftover)
    fails = [r for r in results if not r[1]]
    return 1 if fails or leftover else 0


if __name__ == "__main__":
    sys.exit(main())
