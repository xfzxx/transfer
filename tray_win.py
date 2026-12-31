# -*- coding: utf-8 -*-
r"""Windows 系统托盘图标（零第三方依赖：ctypes + 标准库）。

用于 C3（WebView2 窗口）档：关闭窗口时隐藏到通知区域，传输/对比/同步继续跑；
左键单击托盘图标还原窗口，右键菜单「显示主界面 / 退出程序」。

线程模型：托盘图标 + 隐藏消息窗口 + 菜单消息循环都在独立 daemon 线程里；
回调 on_show / on_exit 在该线程触发（调用方负责切回自己的 UI 线程）。
所有异常吞掉：托盘只是锦上添花，失败时调用方应回退到原有关窗行为。
"""
import ctypes
import os
import sys
import threading
from ctypes import wintypes

from notify_win import _NOTIFYICONDATAW

_IS_WIN = sys.platform == "win32"

# ---- Shell_NotifyIcon / 窗口消息常量 ----
WM_APP = 0x8000
WM_TRAY = WM_APP + 0x21
WM_COMMAND = 0x0111
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_NULL = 0x0000
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_TIMER = 0x0113
_RETRY_TIMER_ID = 1
_RETRY_MS = 500

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x01, 0x02, 0x04

IDI_APPLICATION = 32512
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
TPM_RIGHTBUTTON = 0x0002

_CMD_SHOW = 1
_CMD_EXIT = 2

_WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                              wintypes.WPARAM, wintypes.LPARAM)

_user32 = ctypes.WinDLL("user32", use_last_error=True) if _IS_WIN else None
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if _IS_WIN else None
_shell32 = ctypes.WinDLL("shell32", use_last_error=True) if _IS_WIN else None

_protos_ready = False
_class_lock = threading.Lock()
_class_registered = False
_wndproc_keep = None
_active = None


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


def _setup_protos():
    global _protos_ready
    if _protos_ready or not _IS_WIN:
        return
    u, k, sh = _user32, _kernel32, _shell32
    u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.DefWindowProcW.restype = ctypes.c_ssize_t
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.DestroyWindow.argtypes = [wintypes.HWND]
    u.DestroyWindow.restype = wintypes.BOOL
    u.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                             ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u.LoadImageW.restype = wintypes.HANDLE
    u.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    u.LoadIconW.restype = wintypes.HICON
    u.CreatePopupMenu.restype = wintypes.HMENU
    u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    u.AppendMenuW.restype = wintypes.BOOL
    u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
    u.TrackPopupMenu.restype = wintypes.BOOL
    u.DestroyMenu.argtypes = [wintypes.HMENU]
    u.DestroyMenu.restype = wintypes.BOOL
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.SetForegroundWindow.restype = wintypes.BOOL
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.PostMessageW.restype = wintypes.BOOL
    u.PostQuitMessage.argtypes = [ctypes.c_int]
    u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                              wintypes.UINT, wintypes.UINT]
    u.GetMessageW.restype = ctypes.c_int
    u.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.DispatchMessageW.restype = ctypes.c_ssize_t
    u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u.GetCursorPos.restype = wintypes.BOOL
    u.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    u.RegisterWindowMessageW.restype = wintypes.UINT
    u.RegisterClassW.argtypes = [ctypes.c_void_p]
    u.RegisterClassW.restype = wintypes.ATOM
    u.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
    u.SetTimer.restype = wintypes.UINT
    u.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
    u.KillTimer.restype = wintypes.BOOL
    k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k.GetModuleHandleW.restype = wintypes.HMODULE
    sh.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]
    sh.Shell_NotifyIconW.restype = wintypes.BOOL
    sh.ExtractIconExW.argtypes = [wintypes.LPCWSTR, ctypes.c_int,
                                  ctypes.POINTER(wintypes.HICON),
                                  ctypes.POINTER(wintypes.HICON), wintypes.UINT]
    sh.ExtractIconExW.restype = wintypes.UINT
    _protos_ready = True


def _wndproc(hwnd, msg, wparam, lparam):
    t = _active
    if t is not None:
        try:
            r = t._handle(hwnd, msg, wparam, lparam)
            if r is not None:
                return r
        except Exception:                          # noqa: BLE001 — 托盘回调绝不带走消息循环
            pass
    return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)


_wndproc_cb = _WNDPROC(_wndproc)


def _ensure_class():
    global _class_registered, _wndproc_keep
    with _class_lock:
        if _class_registered:
            return True
        _setup_protos()
        wc = _WNDCLASSW()
        wc.lpfnWndProc = _wndproc_cb
        wc.hInstance = _kernel32.GetModuleHandleW(None)
        wc.lpszClassName = "TransferToolTrayWnd"
        if not _user32.RegisterClassW(ctypes.byref(wc)):
            if ctypes.get_last_error() not in (0, 1410):    # 1410 = 类已注册
                return False
        _wndproc_keep = _wndproc_cb
        _class_registered = True
        return True


def _load_icon(icon_path):
    cands = []
    if icon_path:
        cands.append(icon_path)
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            cands.append(os.path.join(sys._MEIPASS, "app.ico"))
        cands.append(os.path.join(os.path.dirname(sys.executable), "app.ico"))
    cands.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico"))
    for p in cands:
        try:
            if os.path.isfile(p):
                h = _user32.LoadImageW(None, p, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
                if h:
                    return h
        except Exception:                          # noqa: BLE001
            pass
    try:
        large = wintypes.HICON()
        small = wintypes.HICON()
        n = _shell32.ExtractIconExW(sys.executable, 0, ctypes.byref(large),
                                    ctypes.byref(small), 1)
        if n and large.value:
            return large
        if n and small.value:
            return small
    except Exception:                              # noqa: BLE001
        pass
    try:
        return _user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
    except Exception:                              # noqa: BLE001
        return None


class TrayIcon(object):
    def __init__(self, tooltip="文件传输工具", icon_path=None, on_show=None, on_exit=None):
        self.tooltip = (tooltip or "文件传输工具")[:127]
        self.icon_path = icon_path
        self.on_show = on_show
        self.on_exit = on_exit
        self.available = False
        self.last_error = ""
        self._thread = None
        self._ready = threading.Event()
        self._hwnd = None
        self._nid = None
        self._taskbar_msg = 0

    def start(self):
        """创建托盘图标并启动消息循环；成功返回 True（同步返回，最多等 4 秒）。"""
        if not _IS_WIN:
            return False
        if self._thread is not None:
            return self.available
        self._thread = threading.Thread(target=self._run, name="tray-icon", daemon=True)
        self._thread.start()
        self._ready.wait(4.0)
        return bool(self.available)

    def alive(self):
        """托盘线程还活着（可能正在重试创建，稍后才 available）。"""
        return bool(self._thread is not None and self._thread.is_alive())

    def describe(self):
        """状态一句话（写界面日志与诊断包用）。"""
        if self.available:
            return "已创建（关窗收进右下角托盘）"
        if self.alive():
            return "创建中/重试中%s" % ("：" + self.last_error if self.last_error else "")
        return "未创建" + ("：" + self.last_error if self.last_error else "")

    def _try_add(self):
        """尝试 NIM_ADD；失败时记录错误原因并返回 False。"""
        try:
            if _shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid)):
                self.available = True
                self.last_error = ""
                return True
            self.last_error = "Shell_NotifyIcon(NIM_ADD) 失败（WinError %s）" % ctypes.get_last_error()
        except Exception as exc:                   # noqa: BLE001
            self.last_error = "Shell_NotifyIcon 调用异常：%s" % exc
        return False

    def stop(self):
        h = self._hwnd
        if h:
            try:
                _user32.PostMessageW(h, WM_CLOSE, 0, 0)
            except Exception:                      # noqa: BLE001
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(2.0)
        self.available = False

    def _run(self):
        global _active
        try:
            try:
                ole32 = ctypes.windll.ole32
                ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
                ole32.CoInitializeEx.restype = ctypes.c_long
                ole32.CoInitializeEx(None, 2)      # COINIT_APARTMENTTHREADED
            except Exception:                      # noqa: BLE001
                pass
            if not _ensure_class():
                self.last_error = "RegisterClassW 失败（WinError %s）" % ctypes.get_last_error()
                return
            hwnd = _user32.CreateWindowExW(
                0, "TransferToolTrayWnd", "TransferToolTray", 0,
                0, 0, 0, 0, None, None, _kernel32.GetModuleHandleW(None), None)
            if not hwnd:
                self.last_error = "CreateWindowExW 失败（WinError %s）" % ctypes.get_last_error()
                return
            self._hwnd = hwnd
            _active = self
            self._taskbar_msg = _user32.RegisterWindowMessageW("TaskbarCreated")
            nid = _NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_TRAY
            nid.szTip = self.tooltip
            nid.hIcon = _load_icon(self.icon_path)
            self._nid = nid
            # 首次创建失败不放弃：登录早期任务栏可能尚未就绪（或 explorer 正在重启），
            # 用窗口定时器每 0.5 秒重试，成功后自动出现图标（任务栏重建时同样重试）。
            if not self._try_add():
                _user32.SetTimer(hwnd, _RETRY_TIMER_ID, _RETRY_MS, None)
            self._ready.set()
            msg = wintypes.MSG()
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:                          # noqa: BLE001
            pass
        finally:
            try:
                if self._nid is not None and self._hwnd:
                    _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            except Exception:                      # noqa: BLE001
                pass
            self.available = False
            self._ready.set()
            if _active is self:
                _active = None

    def _call(self, fn):
        if fn is None:
            return
        try:
            fn()
        except Exception:                          # noqa: BLE001
            pass

    def _show_menu(self, hwnd):
        hmenu = _user32.CreatePopupMenu()
        if not hmenu:
            return
        try:
            _user32.AppendMenuW(hmenu, MF_STRING, _CMD_SHOW, "显示主界面")
            _user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(hmenu, MF_STRING, _CMD_EXIT, "退出程序")
            pt = wintypes.POINT()
            _user32.GetCursorPos(ctypes.byref(pt))
            _user32.SetForegroundWindow(hwnd)
            _user32.TrackPopupMenu(hmenu, TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, None)
            _user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        finally:
            _user32.DestroyMenu(hmenu)

    def _handle(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            ev = int(lparam) & 0xFFFF
            if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self._call(self.on_show)
                return 0
            if ev == WM_RBUTTONUP:
                self._show_menu(hwnd)
                return 0
            return 0
        if msg == WM_COMMAND:
            cmd = int(wparam) & 0xFFFF
            if cmd == _CMD_SHOW:
                self._call(self.on_show)
            elif cmd == _CMD_EXIT:
                self._call(self.on_exit)
            return 0
        if msg == WM_TIMER:
            if self._try_add():
                _user32.KillTimer(hwnd, _RETRY_TIMER_ID)
            return 0
        if msg == WM_CLOSE:
            try:
                _user32.KillTimer(hwnd, _RETRY_TIMER_ID)
            except Exception:                      # noqa: BLE001
                pass
            try:
                if self._nid is not None:
                    _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            except Exception:                      # noqa: BLE001
                pass
            _user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            _user32.PostQuitMessage(0)
            return 0
        if self._taskbar_msg and msg == self._taskbar_msg:
            if not self._try_add():
                _user32.SetTimer(hwnd, _RETRY_TIMER_ID, _RETRY_MS, None)
            return 0
        return None
