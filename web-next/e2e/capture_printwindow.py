# -*- coding: utf-8 -*-
"""用 PrintWindow(PW_RENDERFULLCONTENT) 抓取 --c3 / --portable 真实窗口内容。"""
import ctypes
import os
import sys
import time
import urllib.request
from ctypes import wintypes

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import demo_data  # noqa: E402
from capture_windows import launch, kill_tree, list_windows  # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(HERE))
OUT_DIR = r"D:\AI\99-temp"
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def print_window(hwnd, path):
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w = max(1, rect.right - rect.left)
    h = max(1, rect.bottom - rect.top)
    hdc = user32.GetWindowDC(hwnd)
    mfc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mfc, bmp)
    ok = user32.PrintWindow(hwnd, mfc, 2)
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mfc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
    img = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
    img.save(path)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mfc)
    user32.ReleaseDC(hwnd, hdc)
    return ok, (w, h)


def main():
    user32.SetProcessDPIAware()
    demo_data.build()
    for tag, args, port in (("c3", ["--c3"], 8833), ("portable", ["--portable"], 8834)):
        p, base, pinged, hwnd, info = launch(args, port, tag)
        time.sleep(2.5)
        if not hwnd:
            print("FAIL", tag, "no window; ping=", pinged)
            kill_tree(p.pid)
            continue
        path = os.path.join(OUT_DIR, "win-%s-pw.png" % tag)
        ok, size = print_window(hwnd, path)
        print(("PASS" if ok else "FAIL"), tag, "PrintWindow=", ok, size, info, path)
        # 再试一次（WebView 首帧可能晚到）
        time.sleep(1.5)
        ok2, size2 = print_window(hwnd, path)
        print("  retry:", ok2, size2)
        try:
            req = urllib.request.Request(base + "api/quit", data=b"{}",
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:
            pass
        time.sleep(1.5)
        if p.poll() is None:
            kill_tree(p.pid)
        time.sleep(0.8)


if __name__ == "__main__":
    main()
