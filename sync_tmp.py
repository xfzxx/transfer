# -*- coding: utf-8 -*-
"""同步临时文件的归属命名与启动孤儿清理。

`sync_core` 会在 `config.DATA_DIR` 下建 `.sync_*` 临时文件（扫描 / 排序 / 溢出 SQLite /
远端复制中转），正常路径在 finally 里删；进程被强杀或崩溃时删不掉，就会一直堆在
data 目录里（实测残留过近 2 万个、7 GB 多）。

归属规则：文件名 `.sync_<kind>_p<pid>_<随机>.<ext>`，`<pid>` 是创建它的进程。
启动时 `cleanup_orphan_temp()` 扫一遍 DATA_DIR：
  * 带 PID 标记、且该进程已不存在的 `.sync_*` → 删；
  * 不带 PID 标记的旧式 `.sync_*`（老版本或旧实例留下的）→ 只删 mtime 超过 24 小时的
    （旧版实例可能还在用，不能见着就删）；
  * 其余文件（状态库 / 配置 / 下载分片 ……）一律不碰。
"""
import os
import re
import time

import config

_OWNED_RE = re.compile(r"^\.sync_[a-z]+_p(\d+)_")
_LEGACY_AGE_S = 24 * 3600


def pid_prefix(kind):
    """DATA_DIR 下同步临时文件前缀：`.sync_<kind>_p<PID>_`。"""
    return ".sync_%s_p%d_" % (kind, os.getpid())


def _pid_alive(pid):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.GetExitCodeProcess.restype = wintypes.BOOL
        k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE,
                                           ctypes.POINTER(wintypes.DWORD))
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        # PROCESS_QUERY_LIMITED_INFORMATION
        h = k32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return ctypes.get_last_error() == 5      # 5=拒绝访问 ⇒ 进程存在
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return True                          # 查不到就当活着，宁可留着
            return code.value == 259                 # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def cleanup_orphan_temp(directory=None, legacy_age_s=_LEGACY_AGE_S):
    """删掉孤儿同步临时文件；返回 (删除个数, 释放字节数)。不抛异常。"""
    d = directory or config.DATA_DIR
    removed = freed = 0
    now = time.time()
    try:
        names = os.listdir(d)
    except OSError:
        return 0, 0
    for name in names:
        if not name.startswith(".sync_"):
            continue
        path = os.path.join(d, name)
        m = _OWNED_RE.match(name)
        try:
            if not os.path.isfile(path):
                continue
            if m:
                if _pid_alive(int(m.group(1))):
                    continue
            elif now - os.path.getmtime(path) < legacy_age_s:
                continue
            size = os.path.getsize(path)
            os.remove(path)
            removed += 1
            freed += size
        except OSError:
            continue
    return removed, freed
