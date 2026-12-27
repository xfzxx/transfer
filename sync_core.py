# -*- coding: utf-8 -*-
r"""同步引擎（FreeFileSync 式）—— 不碰 Tk/Web，只做 IO + 编排。

设计见 docs/sync-design.md。分工：
  * sync_rules.py  —— 纯规则（分类 / 动作表 / 容差 / 版本路径）；
  * 本模块         —— 端点（本地 / FTP）、扫描、构建计划、执行、版本目录、基线、任务锁；
  * sync_tab.py    —— Tk 同步页 + 后台线程调度。

对 UI 的约定：本模块方法都是**同步**的（阻塞到完成），由调用方放进后台线程；
停止靠传进来的 stop_event；进度/日志靠回调。

任务锁：复用 state_db.claim_task 的同一把锁（tasks 表里 src_type='sync' 的一行），
所以同步运行期间传输页/计划任务的 claim_task 会拿到 TaskLockedError，反之亦然。
"""

import contextlib
import ctypes
import datetime
import errno
import hashlib
import json
import mmap
import os
import shutil
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import (FIRST_COMPLETED, ThreadPoolExecutor, as_completed,
                                wait)

import config
import ftp_client
import sync_rules as R
import sync_tmp

_PAIR_OVERRIDE_KEYS = (
    "compare", "symlink_mode", "variant", "custom_rules",
    "custom_use_changes", "allow_delete", "delete_mode",
    "version_naming", "version_dir", "version_keep_days",
    "version_keep_max", "version_keep_min",
)

try:
    import paramiko
except ImportError:                 # 不用 SFTP 的人不需要这个依赖
    paramiko = None

try:                                # 原生计划热路径（可选；没有 .pyd 时自动退回纯 Python）
    import sync_native
except ImportError:
    sync_native = None

_NATIVE_CATS = (R.CAT_EQUAL, R.CAT_LEFT_ONLY, R.CAT_RIGHT_ONLY,
                R.CAT_LEFT_AFTER_RIGHT_DELETE, R.CAT_RIGHT_AFTER_LEFT_DELETE,
                R.CAT_LEFT_NEWER, R.CAT_RIGHT_NEWER, R.CAT_CONFLICT,
                R.CAT_TIME_UNKNOWN, R.CAT_ERROR)
_NATIVE_ACTS = (R.ACT_NONE, R.ACT_COPY_L2R, R.ACT_COPY_R2L, R.ACT_DELETE_L,
                R.ACT_DELETE_R, R.ACT_SKIP, R.ACT_MANUAL, R.ACT_KEEP_BOTH,
                R.ACT_RENAME_R, R.ACT_RENAME_L, R.ACT_COPY_DATED)
_NATIVE_PREC = {None: 0, "ns": 0, "s": 1, "min": 60}
_NATIVE_NO_TIME = sync_native.NO_TIME if sync_native is not None else -1

_MAX_HASH_READ = 1024 * 1024
_SCAN_PROGRESS_EVERY = 200
_EQUAL_BASELINE_BULK = 100000
_SYNC_BASELINE_BATCH = 5000
_PARALLEL_SCAN_MIXED = True
_PARALLEL_SORT = True


class SyncError(Exception):
    """同步的配置 / 环境错误（不可重试）。"""


class SyncCancelled(SyncError):
    """用户点了停止。"""


class PlanStaleError(SyncError):
    """对比之后文件/设置变了 —— 这一条不执行，要求重新对比。"""


# ===================== 数据结构 =====================


class Entry(object):
    """一次扫描得到的一个文件。mtime 统一为 epoch 秒（整数）。"""
    __slots__ = ("rel", "size", "mtime", "precision", "file_id")

    def __init__(self, rel, size, mtime, precision="s", file_id=None):
        self.rel = rel
        self.size = int(size)
        self.mtime = None if mtime is None else int(mtime)
        self.precision = precision or "s"
        self.file_id = file_id

    def side(self):
        return (self.size, self.mtime, self.precision)


def _file_id_of(st):
    """本地文件 id = st_dev:st_ino（NTFS 上是稳定文件索引）；拿不到返回 None。"""
    ino = getattr(st, "st_ino", 0) or 0
    if not ino:
        return None
    return "%d:%d" % (getattr(st, "st_dev", 0) or 0, ino)


def _recycle_local_path(path):
    """把本地固定盘文件送入 Windows 回收站（FOF_ALLOWUNDO）；失败返回 False。"""
    if os.name != "nt":
        return False
    try:
        import ctypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint),
                ("pFrom", ctypes.c_wchar_p), ("pTo", ctypes.c_wchar_p),
                ("fFlags", ctypes.c_ushort),
                ("fAnyOperationsAborted", ctypes.c_int),
                ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", ctypes.c_wchar_p)]

        op = SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = 3                          # FO_DELETE
        op.pFrom = str(path) + "\0\0"
        op.pTo = None
        op.fFlags = 0x40 | 0x10 | 0x400 | 0x4 | 0x200
        # FOF_ALLOWUNDO | NOCONFIRMATION | NOERRORUI | SILENT | NOCONFIRMMKDIR
        res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return res == 0 and not op.fAnyOperationsAborted and not os.path.exists(path)
    except Exception:
        return False


def _set_process_priority(value):
    """Windows: 设置当前进程优先级；返回之前的优先级（失败返回 None）。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.GetPriorityClass.argtypes = [ctypes.c_void_p]
        k.GetPriorityClass.restype = ctypes.c_uint
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k.SetPriorityClass.restype = ctypes.c_int
        h = k.GetCurrentProcess()
        prev = int(k.GetPriorityClass(h))
        if value is not None and int(value) != prev:
            k.SetPriorityClass(h, int(value))
        return prev
    except Exception:
        return None


def _acquire_local_locks(endpoints):
    """LockDirectoriesDuringSync：对本地/UNC 根加 Os 级文件锁，进程退出自动释放。"""
    if os.name != "nt":
        return []
    import msvcrt
    roots = sorted({ep.root for left, right in endpoints.values()
                    for ep in (left, right)
                    if ep.kind == "local" and getattr(ep, "root", "")})
    handles = []
    for root in roots:
        path = os.path.join(root, config.SYNC_TMP_TAG + "lock")
        fd = None
        try:
            fd = os.open(path, os.O_CREAT | os.O_RDWR)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except Exception as e:                  # noqa: BLE001
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            _release_local_locks(handles)
            raise SyncError("目录正在被另一个同步使用，无法加锁：%s" % root) from e
        handles.append((fd, path))
    return handles


def _release_local_locks(handles):
    if not handles:
        return
    try:
        import msvcrt
    except Exception:
        msvcrt = None
    for fd, _path in handles:
        if msvcrt is not None:
            try:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass


def _vss_volume_root(path):
    p = os.path.abspath(path)
    if p.startswith("\\\\?\\") and not p.startswith("\\\\?\\UNC\\"):
        p = p[4:]
    drive = os.path.splitdrive(p)[0]
    if len(drive) == 2 and drive[1] == ":" and drive[0].isalpha():
        return drive.upper() + "\\"
    return None


def _vss_create_shadow(volume_root):
    """用 Windows 自带 Win32_ShadowCopy 创建 ClientAccessible 影子副本。"""
    ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                      "System32", "WindowsPowerShell", "v1.0",
                      "powershell.exe")
    script = (
        "$ErrorActionPreference='Stop';"
        "$r=[wmiclass]'Win32_ShadowCopy';"
        "$res=$r.Create('%s','ClientAccessible');"
        "if($res.ReturnValue -ne 0){Write-Error ('VSS_CREATE_FAILED ' + $res.ReturnValue);exit 1};"
        "$s=Get-WmiObject Win32_ShadowCopy | Where-Object {$_.ID -eq $res.ShadowID} | Select-Object -First 1;"
        "if($null -eq $s){Write-Error 'VSS_QUERY_FAILED';exit 1};"
        "Write-Output ('VSS|' + $res.ShadowID + '|' + $s.DeviceObject)"
    ) % volume_root
    try:
        p = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=180)
    except Exception as e:                  # noqa: BLE001
        raise SyncError("创建 VSS 卷影失败：%s" % e) from e
    for line in (p.stdout or "").splitlines():
        if line.startswith("VSS|"):
            parts = line.split("|", 2)
            if len(parts) == 3 and parts[1] and parts[2]:
                return parts[1], parts[2]
    err = (p.stderr or p.stdout or "").strip()
    raise SyncError("创建 VSS 卷影失败：%s" % (err[-500:] or "未知错误"))


def _vss_delete_shadow(shadow_id):
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                       "System32", "vssadmin.exe")
    try:
        subprocess.run([exe, "delete", "shadows", "/shadow=" + shadow_id,
                        "/quiet"], capture_output=True, timeout=120)
    except Exception:
        pass


def _copy_dacl(src, dst):
    """把源文件 DACL 复制到目标（Windows Get/SetNamedSecurityInfoW）。"""
    if os.name != "nt":
        return
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    get = adv.GetNamedSecurityInfoW
    get.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint,
                    ctypes.c_void_p, ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p)]
    get.restype = ctypes.c_uint
    put = adv.SetNamedSecurityInfoW
    put.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint,
                    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                    ctypes.c_void_p]
    put.restype = ctypes.c_uint
    dacl = ctypes.c_void_p()
    sd = ctypes.c_void_p()
    # SE_FILE_OBJECT=1, DACL_SECURITY_INFORMATION=4
    rc = get(str(src), 1, 4, None, None, ctypes.byref(dacl), None,
             ctypes.byref(sd))
    try:
        if rc != 0:
            raise SyncError("读取源权限失败：%s (winerr=%d)" % (
                src, ctypes.get_last_error()))
        if not dacl.value:
            return
        rc = put(str(dst), 1, 4, None, None, dacl.value, None)
        if rc != 0:
            raise SyncError("设置目标权限失败：%s (winerr=%d)" % (
                dst, ctypes.get_last_error()))
    finally:
        if sd.value:
            ctypes.windll.kernel32.LocalFree(sd)


def _attach_vss_shadows(endpoints, log=None):
    """为本地端点所在卷建影子副本，并给 LocalEndpoint 挂 read_path 映射。"""
    volumes = {}
    for left, right in endpoints.values():
        for ep in (left, right):
            if getattr(ep, "kind", "") != "local":
                continue
            if getattr(ep, "fs_remote", False):
                continue
            vol = _vss_volume_root(ep.root)
            if vol and vol not in volumes:
                volumes[vol] = None
    shadows = []
    devices = {}
    try:
        for vol in volumes:
            sid, dev = _vss_create_shadow(vol)
            shadows.append((sid, dev))
            devices[vol] = dev
            if log is not None:
                log("VSS 卷影：%s → %s" % (vol, dev))
        for left, right in endpoints.values():
            for ep in (left, right):
                if getattr(ep, "kind", "") != "local":
                    continue
                vol = _vss_volume_root(ep.root)
                if not vol:
                    continue
                dev = devices.get(vol)
                if not dev:
                    continue
                rel = os.path.relpath(ep.root, vol)
                ep.shadow_root = (dev if rel == "." else
                                  dev + "\\" + rel.replace("/", "\\"))
        return shadows
    except Exception:
        for sid, _dev in shadows:
            _vss_delete_shadow(sid)
        raise


def _dispose_endpoint(ep, rel, stamp, naming="time_folder", mode="version"):
    """按删除去向处理旧文件：version 返回版本相对路径，recycle/permanent 返回空串。"""
    if mode == "permanent":
        ep.delete_rel(rel)
        return ""
    if (mode == "recycle" and isinstance(ep, LocalEndpoint)
            and not getattr(ep, "fs_remote", False)):
        if _recycle_local_path(ep.child_path(rel)):
            return ""
    return ep.move_to_version(rel, stamp, naming)


def _is_network_path(path):
    """UNC 或映射的网络驱动器（GetDriveTypeW == DRIVE_REMOTE）→ True。
    网络盘上逐文件 os.stat 的延迟极高（一次一个 SMB 往返），file id 要跳过按需补。"""
    try:
        p = str(path or "")
        if p.startswith("\\\\") or p.startswith("//"):
            return True
        if os.name == "nt":
            drive, _rest = os.path.splitdrive(p)
            if drive:
                return int(ctypes.windll.kernel32.GetDriveTypeW(
                    (drive + "\\"))) == 4
    except Exception:
        pass
    return False


def _iter_scan_bin(path):
    """读取原生扫描写出的二进制记录：uint32 rel 长度 + rel + int64 size + int64 mtime。"""
    if os.path.getsize(path) == 0:
        return
    with open(path, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            pos, total = 0, len(mm)
            while pos < total:
                if total - pos < 4:
                    raise SyncError("扫描临时文件损坏")
                n = struct.unpack_from("<I", mm, pos)[0]
                pos += 4
                if pos + n + 16 > total:
                    raise SyncError("扫描临时文件损坏")
                rel = mm[pos:pos + n].decode("utf-8", "replace")
                pos += n
                size, mtime = struct.unpack_from("<qq", mm, pos)
                pos += 16
                yield rel, size, mtime


class ScanResult(object):
    __slots__ = ("files", "dirs", "errors", "reserved", "links", "total_bytes")

    def __init__(self):
        self.files = {}
        self.dirs = set()
        self.errors = []
        self.reserved = 0
        self.links = 0
        self.total_bytes = 0


class PlanItem(object):
    __slots__ = ("pair_id", "rel", "category", "action", "reason",
                 "l_size", "l_mtime", "l_precision",
                 "r_size", "r_mtime", "r_precision",
                 "l_file_id", "r_file_id",
                 "l_hash", "r_hash", "baseline_dirty", "choice", "status", "error",
                 "new_rel", "new_side")

    def __init__(self, pair_id, rel, category, action, reason="",
                 l_size=None, l_mtime=None, l_precision=None,
                 r_size=None, r_mtime=None, r_precision=None,
                 l_file_id=None, r_file_id=None,
                 l_hash=None, r_hash=None, baseline_dirty=False):
        self.pair_id = pair_id
        self.rel = rel
        self.category = category
        self.action = action
        self.reason = reason or ""
        self.l_size = l_size
        self.l_mtime = l_mtime
        self.l_precision = l_precision
        self.r_size = r_size
        self.r_mtime = r_mtime
        self.r_precision = r_precision
        self.l_file_id = l_file_id
        self.r_file_id = r_file_id
        self.l_hash = l_hash
        self.r_hash = r_hash
        self.baseline_dirty = bool(baseline_dirty)
        self.choice = None                # 双向冲突的人工选择（l2r / r2l / both / skip）
        self.new_rel = None               # 重命名检测：另一端要改成的新相对路径
        self.new_side = None             # 重命名检测：新路径在「发起改名那端」的 (size, mtime, prec)
        self.status = "pending"          # pending / done / failed / skipped
        self.error = None

    def side_l(self):
        return None if self.l_size is None else (self.l_size, self.l_mtime, self.l_precision)

    def side_r(self):
        return None if self.r_size is None else (self.r_size, self.r_mtime, self.r_precision)

    def to_dict(self, variant=None):
        label = R.describe_action(variant, self.category, self.action) \
            if variant else R.ACTION_LABELS.get(self.action, self.action)
        if self.new_rel and self.action in (R.ACT_RENAME_R, R.ACT_RENAME_L):
            label = label + " → " + self.new_rel
        d = {
            "pair_id": self.pair_id, "rel": self.rel,
            "category": self.category, "category_label": R.CATEGORY_LABELS.get(
                self.category, self.category),
            "action": self.action,
            "action_label": label,
            "new_rel": self.new_rel,
            "reason": self.reason,
            "l_size": self.l_size, "l_mtime": self.l_mtime, "l_precision": self.l_precision,
            "r_size": self.r_size, "r_mtime": self.r_mtime, "r_precision": self.r_precision,
            "l_file_id": self.l_file_id, "r_file_id": self.r_file_id,
            "status": self.status, "error": self.error,
            "choice": self.choice, "manual": self.action == R.ACT_MANUAL,
            "l_exists": self.l_size is not None,
            "r_exists": self.r_size is not None,
            "can_resolve": (variant == "two-way"
                            and self.category in (R.CAT_CONFLICT,
                                                  R.CAT_TIME_UNKNOWN)),
        }
        return d


class _EqualSQLite(object):
    """紧凑 equal 行的磁盘存储（只在大计划溢出时使用）。"""

    def __init__(self):
        fd, self.path = tempfile.mkstemp(prefix=sync_tmp.pid_prefix("equal"),
                                         suffix=".sqlite", dir=config.DATA_DIR)
        os.close(fd)
        self._conn = sqlite3.connect(self.path)
        self._conn.execute("PRAGMA journal_mode=OFF")
        self._conn.execute("PRAGMA synchronous=OFF")
        self._conn.execute("PRAGMA temp_store=MEMORY")
        self._conn.execute("PRAGMA cache_size=-65536")
        self._conn.execute(
            "CREATE TABLE rows (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "pair_id TEXT, rel TEXT, l_size INTEGER, l_mtime INTEGER, "
            "l_precision TEXT, r_size INTEGER, r_mtime INTEGER, "
            "r_precision TEXT, l_file_id TEXT, r_file_id TEXT, "
            "baseline_dirty INTEGER)")
        self._conn.commit()
        self._pending = []
        self._count = 0

    def add(self, t):
        self._pending.append(t)
        self._count += 1
        if len(self._pending) >= 20000:
            self._flush()

    def add_many(self, rows):
        rows = list(rows)
        if not rows:
            return
        self._flush()
        self._conn.executemany(
            "INSERT INTO rows (pair_id, rel, l_size, l_mtime, l_precision, "
            "r_size, r_mtime, r_precision, l_file_id, r_file_id, "
            "baseline_dirty) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8], t[9],
              int(bool(t[10]))) for t in rows])
        self._conn.commit()
        self._count += len(rows)

    def _flush(self):
        if not self._pending:
            return
        self._conn.executemany(
            "INSERT INTO rows (pair_id, rel, l_size, l_mtime, l_precision, "
            "r_size, r_mtime, r_precision, l_file_id, r_file_id, "
            "baseline_dirty) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8], t[9],
              int(bool(t[10]))) for t in self._pending])
        self._pending = []
        self._conn.commit()

    @staticmethod
    def _tuple(row):
        return (row[1], row[2], row[3], row[4], row[5], row[6], row[7],
                row[8], row[9], row[10], bool(row[11]))

    def __len__(self):
        return self._count

    def iter_all(self):
        self._flush()
        cur = self._conn.execute(
            "SELECT id, pair_id, rel, l_size, l_mtime, l_precision, r_size, "
            "r_mtime, r_precision, l_file_id, r_file_id, baseline_dirty "
            "FROM rows ORDER BY id")
        for row in cur:
            yield self._tuple(row)

    def iter_dirty(self):
        self._flush()
        cur = self._conn.execute(
            "SELECT id, pair_id, rel, l_size, l_mtime, l_precision, r_size, "
            "r_mtime, r_precision, l_file_id, r_file_id, baseline_dirty "
            "FROM rows WHERE baseline_dirty=1 ORDER BY id")
        for row in cur:
            yield self._tuple(row)

    def get_slice(self, start, stop):
        self._flush()
        start = max(0, int(start or 0))
        if stop is None:
            lim = -1
        else:
            lim = max(0, int(stop) - start)
        cur = self._conn.execute(
            "SELECT id, pair_id, rel, l_size, l_mtime, l_precision, r_size, "
            "r_mtime, r_precision, l_file_id, r_file_id, baseline_dirty "
            "FROM rows ORDER BY id LIMIT ? OFFSET ?", (lim, start))
        return [self._tuple(row) for row in cur]

    def __getitem__(self, key):
        if isinstance(key, slice):
            start = key.start or 0
            if start < 0 or (key.stop is not None and key.stop < 0):
                rows = list(self.iter_all())
                return rows[key]
            return self.get_slice(start, key.stop)
        rows = self.get_slice(key, key + 1)
        if not rows:
            raise IndexError(key)
        return rows[0]

    def close(self):
        try:
            self._flush()
            self._conn.close()
        except Exception:
            pass
        try:
            os.remove(self.path)
        except OSError:
            pass


class _EqualRows(object):
    """list 兼容的 equal 行容器：超过 threshold 后把已有行溢到 SQLite，后续直接落盘。"""

    def __init__(self, threshold=5000000):
        self._threshold = max(1, int(threshold))
        self._list = []
        self._store = None
        self._count = 0

    def append(self, t):
        self._count += 1
        if self._store is not None:
            self._store.add(t)
            return
        self._list.append(t)
        if len(self._list) >= self._threshold:
            self._store = _EqualSQLite()
            self._store.add_many(self._list)
            self._list = []

    def extend(self, rows):
        rows = list(rows)
        if not rows:
            return
        self._count += len(rows)
        if self._store is not None:
            self._store.add_many(rows)
            return
        self._list.extend(rows)
        if len(self._list) >= self._threshold:
            self._store = _EqualSQLite()
            self._store.add_many(self._list)
            self._list = []

    def __len__(self):
        return self._count

    def __bool__(self):
        return self._count > 0

    def __iter__(self):
        if self._store is not None:
            yield from self._store.iter_all()
        else:
            yield from self._list

    def __getitem__(self, key):
        if self._store is not None:
            return self._store[key]
        return self._list[key]

    def iter_dirty(self):
        if self._store is not None:
            yield from self._store.iter_dirty()
        else:
            for t in self._list:
                if t[10]:
                    yield t

    def close(self):
        if self._store is not None:
            self._store.close()
            self._store = None
        self._list = []
        self._count = 0


_PREC_NAMES = ("ns", "s", "min")


def _bin_read_exact(f, n):
    b = f.read(n)
    if len(b) != n:
        raise SyncError("计划临时文件损坏")
    return b


def _bin_u8(f):
    return _bin_read_exact(f, 1)[0]


def _bin_u32(f):
    return struct.unpack("<I", _bin_read_exact(f, 4))[0]


def _bin_i64(f):
    return struct.unpack("<q", _bin_read_exact(f, 8))[0]


def _bin_str(f):
    n = _bin_u32(f)
    return _bin_read_exact(f, n).decode("utf-8", "replace") if n else ""


def _bin_side(f):
    size = _bin_i64(f)
    mtime = _bin_i64(f)
    prec = _bin_u8(f)
    fid = _bin_str(f)
    present = size != -1
    return (present, size if present else None,
            (None if mtime == _NATIVE_NO_TIME else mtime) if present else None,
            _PREC_NAMES[prec] if present and prec < len(_PREC_NAMES) else None,
            fid or None)


def _read_equal_one(f, pair_id):
    rel = _bin_str(f)
    lp, ls, lm, lprec, lfid = _bin_side(f)
    rp, rs, rm, rprec, rfid = _bin_side(f)
    dirty = bool(_bin_u8(f))
    return (pair_id, rel, ls, lm, lprec, rs, rm, rprec, lfid, rfid, dirty)


def _iter_equal_bin(path, pair_id):
    with open(path, "rb", buffering=1 << 20) as f:
        while True:
            first = f.read(4)
            if not first:
                return
            if len(first) != 4:
                raise SyncError("计划临时文件损坏")
            rel = _bin_read_exact(f, struct.unpack("<I", first)[0]).decode(
                "utf-8", "replace")
            lp, ls, lm, lprec, lfid = _bin_side(f)
            rp, rs, rm, rprec, rfid = _bin_side(f)
            dirty = bool(_bin_u8(f))
            yield (pair_id, rel, ls, lm, lprec, rs, rm, rprec, lfid, rfid, dirty)


def _equal_bin_at(data_path, index_path, idx, pair_id):
    with open(index_path, "rb") as ix:
        ix.seek(int(idx) * 8)
        off = struct.unpack("<Q", _bin_read_exact(ix, 8))[0]
    with open(data_path, "rb", buffering=1 << 20) as f:
        f.seek(off)
        return _read_equal_one(f, pair_id)


class _BinaryEqualRows(object):
    """原生合并直接落盘的 equal 行；只保留文件游标，不在 Python 建百万元组。"""

    def __init__(self, data_path, index_path, count, pair_id, dirty_count=0,
                 plain_insert=False):
        self.path = data_path
        self.index_path = index_path
        self.pair_id = pair_id
        self._count = int(count)
        self.dirty_count = int(dirty_count)
        self.plain_insert = bool(plain_insert)

    def __len__(self):
        return self._count

    def __bool__(self):
        return self._count > 0

    def __iter__(self):
        if self._count:
            yield from _iter_equal_bin(self.path, self.pair_id)

    def __getitem__(self, key):
        if isinstance(key, slice):
            start, stop, step = key.indices(self._count)
            if step != 1:
                return list(self)[key]
            return [_equal_bin_at(self.path, self.index_path, i, self.pair_id)
                    for i in range(start, stop)]
        i = int(key)
        if i < 0:
            i += self._count
        if i < 0 or i >= self._count:
            raise IndexError(key)
        return _equal_bin_at(self.path, self.index_path, i, self.pair_id)

    def iter_dirty(self):
        if not self._count:
            return
        for t in _iter_equal_bin(self.path, self.pair_id):
            if t[10]:
                yield t

    def close(self):
        if self._count < 0:
            return
        self._count = -1
        for p in (self.path, self.index_path):
            try:
                os.remove(p)
            except OSError:
                pass


class _EqualRowsCollection(object):
    """多个目录对的原生 equal 文件 + 旧路径的 _EqualRows 兼容容器。"""

    def __init__(self, stores=None, legacy=None):
        self._stores = list(stores or ())
        self._legacy = legacy
        self._count = sum(len(s) for s in self._stores)
        if legacy is not None:
            self._count += len(legacy)

    def __len__(self):
        return self._count

    def __bool__(self):
        return self._count > 0

    def __iter__(self):
        for s in self._stores:
            yield from s
        if self._legacy is not None:
            yield from self._legacy

    def __getitem__(self, key):
        if isinstance(key, slice):
            return list(self)[key]
        i = int(key)
        if i < 0:
            i += self._count
        if i < 0 or i >= self._count:
            raise IndexError(key)
        for s in self._stores:
            n = len(s)
            if i < n:
                return s[i]
            i -= n
        if self._legacy is not None:
            return self._legacy[i]
        raise IndexError(key)

    def iter_dirty(self):
        for s in self._stores:
            yield from s.iter_dirty()
        if self._legacy is not None:
            yield from self._legacy.iter_dirty()

    @property
    def native_stores(self):
        return list(self._stores)

    def close(self):
        for s in self._stores:
            s.close()
        self._stores = []
        if self._legacy is not None:
            self._legacy.close()
            self._legacy = None
        self._count = 0


def _read_diff_bin(path, pair_id):
    """读原生合并输出的差异行（通常远少于 equal 行）；返回 (items, baseline_rows)。"""
    items = []
    bases = {}
    if os.path.getsize(path) == 0:
        return items, bases
    with open(path, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            pos, total = 0, len(mm)
            u32 = struct.Struct("<I").unpack_from
            side_head = struct.Struct("<qqB").unpack_from

            def take_str(p):
                n = u32(mm, p)[0]
                p += 4
                s = mm[p:p + n].decode("utf-8", "replace")
                return s, p + n

            def take_side(p):
                size, mtime, prec = side_head(mm, p)
                p += 17
                n = u32(mm, p)[0]
                p += 4
                fid = mm[p:p + n].decode("utf-8", "replace") if n else ""
                p += n
                present = size != -1
                return (present, size if present else None,
                        (None if mtime == _NATIVE_NO_TIME else mtime) if present else None,
                        _PREC_NAMES[prec] if present and prec < len(_PREC_NAMES) else None,
                        fid or None), p

            while pos < total:
                rel, pos = take_str(pos)
                cat_id, act_id = struct.unpack_from("<II", mm, pos)
                pos += 8
                dirty = bool(mm[pos])
                pos += 1
                ls_side, pos = take_side(pos)
                rs_side, pos = take_side(pos)
                lp, ls, lm, lprec, lfid = ls_side
                rp, rs, rm, rprec, rfid = rs_side
                lhash, pos = take_str(pos)
                rhash, pos = take_str(pos)
                reason, pos = take_str(pos)
                bp = bool(mm[pos])
                pos += 1
                bl_side, pos = take_side(pos)
                br_side, pos = take_side(pos)
                blp, bls, blm, blprec, blfid = bl_side
                brp, brs, brm, brprec, brfid = br_side
                blhash, pos = take_str(pos)
                brhash, pos = take_str(pos)
                blast, pos = take_str(pos)
                cat = (_NATIVE_CATS[cat_id]
                       if cat_id < len(_NATIVE_CATS) else R.CAT_ERROR)
                act = (_NATIVE_ACTS[act_id]
                       if act_id < len(_NATIVE_ACTS) else R.ACT_SKIP)
                items.append(PlanItem(
                    pair_id, rel, cat, act, reason,
                    l_size=ls, l_mtime=lm, l_precision=lprec, l_file_id=lfid,
                    r_size=rs, r_mtime=rm, r_precision=rprec, r_file_id=rfid,
                    l_hash=lhash or None, r_hash=rhash or None,
                    baseline_dirty=dirty))
                if bp:
                    bases[rel] = {
                        "rel_path": rel,
                        "l_size": bls, "l_mtime": blm, "l_precision": blprec,
                        "l_file_id": blfid,
                        "r_size": brs, "r_mtime": brm, "r_precision": brprec,
                        "r_file_id": brfid,
                        "l_hash": blhash or None, "r_hash": brhash or None,
                        "last_action": blast,
                    }
    return items, bases


def _read_gone_bin(path):
    out = []
    try:
        with open(path, "rb", buffering=1 << 20) as f:
            while True:
                b = f.read(4)
                if not b:
                    break
                if len(b) != 4:
                    raise SyncError("计划临时文件损坏")
                n = struct.unpack("<I", b)[0]
                out.append(_bin_read_exact(f, n).decode("utf-8", "replace"))
    except FileNotFoundError:
        pass
    return out


def _apply_case_collisions(items):
    """跨端仅大小写不同的路径标错误（原生合并按字节序，不把它当同一路径）。"""
    right_only = [it for it in items if it.r_size is not None and it.l_size is None]
    r_case = {}
    for it in right_only:
        r_case.setdefault(it.rel.casefold(), []).append(it)
    for it in items:
        if it.l_size is None or it.r_size is not None:
            continue
        others = r_case.get(it.rel.casefold()) or ()
        for other in others:
            if other.rel == it.rel:
                continue
            reason = "仅大小写不同（左 %s / 右 %s），不自动处理" % (
                it.rel, other.rel)
            for x in (it, other):
                x.category = R.CAT_ERROR
                x.action = R.ACT_SKIP
                x.reason = reason
                x.baseline_dirty = True


def _sqlite_dll_path():
    cands = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        cands.append(os.path.join(base, "sqlite3.dll"))
    exe_dir = os.path.dirname(sys.executable)
    cands.append(os.path.join(exe_dir, "DLLs", "sqlite3.dll"))
    cands.append(os.path.join(exe_dir, "sqlite3.dll"))
    cands.append(os.path.join(sys.base_prefix, "DLLs", "sqlite3.dll"))
    for p in cands:
        if p and os.path.exists(p):
            return p
    return ""


class SyncPlan(object):
    __slots__ = ("job_token", "job", "_real_items", "_equal_rows", "_items_cache",
                 "pair_infos", "dirs_to_create",
                 "dirs_to_delete", "baseline_gone", "counts", "action_counts",
                 "created_at", "elapsed_s", "rev", "equal_baseline_done")

    def __init__(self, job_token, job, items, pair_infos, dirs_to_create,
                 baseline_gone, created_at, elapsed_s=0.0, dirs_to_delete=None,
                 equal_rows=None):
        self.job_token = job_token
        self.job = job
        self._real_items = items
        self._equal_rows = equal_rows if equal_rows is not None else []
        self._items_cache = None
        self.pair_infos = pair_infos
        self.dirs_to_create = dirs_to_create
        self.dirs_to_delete = dirs_to_delete or {}
        self.baseline_gone = baseline_gone
        self.created_at = created_at
        self.elapsed_s = elapsed_s
        self.rev = 0
        self.equal_baseline_done = False
        self.recount()

    @property
    def items(self):
        """兼容旧接口：需要时把懒加载的相同项物化成 PlanItem（按目录对、相对路径排序）。"""
        if self._items_cache is None:
            if not self._equal_rows:
                self._items_cache = self._real_items
            else:
                merged = list(self._real_items)
                merged.extend(_equal_row_item(t) for t in self._equal_rows)
                order = {p.get("id"): i
                         for i, p in enumerate(self.job.get("pairs", []))}
                merged.sort(key=lambda it: (order.get(it.pair_id, 9999), it.rel))
                self._items_cache = merged
        return self._items_cache

    @property
    def real_items(self):
        """非懒加载项（差异/冲突/错误，以及回退路径里的相同项）。"""
        return self._real_items

    def total(self):
        return len(self._real_items) + len(self._equal_rows)

    def close(self):
        """释放大计划的磁盘溢出文件（小计划无操作）。"""
        try:
            if hasattr(self._equal_rows, "close"):
                self._equal_rows.close()
        except Exception:
            pass

    def recount(self):
        counts, actions = {}, {}
        for it in self._real_items:
            counts[it.category] = counts.get(it.category, 0) + 1
            actions[it.action] = actions.get(it.action, 0) + 1
        if self._equal_rows:
            counts[R.CAT_EQUAL] = counts.get(R.CAT_EQUAL, 0) + len(self._equal_rows)
            actions[R.ACT_NONE] = actions.get(R.ACT_NONE, 0) + len(self._equal_rows)
        self.counts = counts
        self.action_counts = actions

    def set_choice(self, pair_id, rel, choice):
        """给一条双向冲突项记下人工选择并换算成动作。返回被改的 PlanItem。"""
        if choice not in R.TWO_WAY_CHOICES:
            raise SyncError("未知的冲突处理方式：%r" % (choice,))
        for it in self._real_items:
            if it.pair_id != pair_id or it.rel != rel:
                continue
            if it.category not in (R.CAT_CONFLICT, R.CAT_TIME_UNKNOWN):
                raise SyncError("只有冲突项可以人工选择处理方式")
            if choice == R.CHOICE_BOTH and (it.l_size is None or it.r_size is None):
                raise SyncError("只有两端都存在时才能「保留两份」")
            it.choice = choice
            it.action = R.action_for_choice(
                choice, it.l_size is not None, it.r_size is not None,
                bool(self.job.get("allow_delete")))
            self.recount()
            self.rev += 1
            return it
        raise SyncError("计划里找不到这一项：%s" % rel)

    def summary(self):
        return {
            "job_token": self.job_token, "total": self.total(),
            "counts": dict(self.counts), "actions": dict(self.action_counts),
            "pairs": list(self.pair_infos), "created_at": self.created_at,
            "elapsed_s": self.elapsed_s,
            "dirs_to_create": sum(len(v) for v in self.dirs_to_create.values()),
            "dirs_to_delete": sum(len(v) for v in self.dirs_to_delete.values()),
            "rev": self.rev,
        }

    def _page_merge(self, real_items, eq_rows, offset, limit, variant):
        """按 (目录对顺序, 相对路径) 归并真实项与紧凑 equal 行，只物化当前页。"""
        order = {p.get("id"): i for i, p in enumerate(self.job.get("pairs", []))}
        real = sorted(real_items, key=lambda it: (order.get(it.pair_id, 9999), it.rel))
        total = len(real) + len(eq_rows)
        eq_it = iter(eq_rows)
        try:
            eq = next(eq_it)
        except StopIteration:
            eq = None
        out = []
        i = idx = 0
        stop = offset + limit
        while idx < stop and (i < len(real) or eq is not None):
            take_real = (eq is None or (
                i < len(real) and (order.get(real[i].pair_id, 9999), real[i].rel)
                <= (order.get(eq[0], 9999), eq[1])))
            if take_real:
                if idx >= offset:
                    out.append(real[i].to_dict(variant))
                i += 1
            else:
                if idx >= offset:
                    out.append(_equal_row_item(eq).to_dict(variant))
                try:
                    eq = next(eq_it)
                except StopIteration:
                    eq = None
            idx += 1
        return {"total": total, "offset": offset, "limit": limit, "rows": out}

    def iter_rows(self):
        """按 (目录对, 相对路径) 顺序产出 PlanItem；equal 行逐条读，不整体物化。"""
        order = {p.get("id"): i for i, p in enumerate(self.job.get("pairs", []))}
        real = sorted(self._real_items,
                      key=lambda it: (order.get(it.pair_id, 9999), it.rel))
        eq_it = iter(self._equal_rows)
        try:
            eq = next(eq_it)
        except StopIteration:
            eq = None
        i = 0
        while i < len(real) or eq is not None:
            if eq is None or (
                    i < len(real)
                    and (order.get(real[i].pair_id, 9999), real[i].rel)
                    <= (order.get(eq[0], 9999), eq[1])):
                yield real[i]
                i += 1
            else:
                yield _equal_row_item(eq)
                try:
                    eq = next(eq_it)
                except StopIteration:
                    eq = None

    def page(self, offset=0, limit=200, category=None, hide_equal=False):
        try:
            offset = max(0, int(offset))
        except (TypeError, ValueError):
            offset = 0
        try:
            limit = max(1, min(5000, int(limit)))
        except (TypeError, ValueError):
            limit = 200
        variant = self.job.get("variant")
        if category == R.CAT_EQUAL:
            real_eq = [it for it in self._real_items if it.category == R.CAT_EQUAL]
            if not self._equal_rows:
                rows = real_eq
                return {"total": len(rows), "offset": offset, "limit": limit,
                        "rows": [it.to_dict(variant) for it in rows[offset:offset + limit]]}
            return self._page_merge(real_eq, self._equal_rows, offset, limit, variant)
        if category and category != "all":
            rows = [it for it in self._real_items if it.category == category]
            return {"total": len(rows), "offset": offset, "limit": limit,
                    "rows": [it.to_dict(variant) for it in rows[offset:offset + limit]]}
        if hide_equal:
            rows = [it for it in self._real_items if it.category != R.CAT_EQUAL]
            return {"total": len(rows), "offset": offset, "limit": limit,
                    "rows": [it.to_dict(variant) for it in rows[offset:offset + limit]]}
        if not self._equal_rows:
            rows = self._real_items
            return {"total": len(rows), "offset": offset, "limit": limit,
                    "rows": [it.to_dict(variant) for it in rows[offset:offset + limit]]}
        return self._page_merge(self._real_items, self._equal_rows, offset, limit, variant)

    def all_rows(self):
        variant = self.job.get("variant")
        return [it.to_dict(variant) for it in self.iter_rows()]


class RunResult(object):
    __slots__ = ("status", "started_at", "finished_at", "total", "copied", "deleted",
                 "skipped", "failed", "versioned", "dirs_created", "dirs_deleted", "dirs_failed",
                 "bytes_done", "bytes_total", "errors", "end_reason", "renamed",
                 "versions_purged")

    def __init__(self, total=0, bytes_total=0):
        self.status = "done"
        self.started_at = None
        self.finished_at = None
        self.total = int(total)
        self.copied = 0
        self.deleted = 0
        self.renamed = 0
        self.versions_purged = 0
        self.skipped = 0
        self.failed = 0
        self.versioned = 0
        self.dirs_created = 0
        self.dirs_deleted = 0
        self.dirs_failed = 0
        self.bytes_done = 0
        self.bytes_total = int(bytes_total)
        self.errors = []
        self.end_reason = ""

    def to_dict(self):
        return {
            "status": self.status, "started_at": self.started_at,
            "finished_at": self.finished_at, "total": self.total,
            "copied": self.copied, "deleted": self.deleted,
            "renamed": self.renamed,
            "versions_purged": self.versions_purged,
            "skipped": self.skipped, "failed": self.failed,
            "versioned": self.versioned, "dirs_created": self.dirs_created,
            "dirs_deleted": self.dirs_deleted,
            "dirs_failed": self.dirs_failed, "bytes_done": self.bytes_done,
            "bytes_total": self.bytes_total, "errors": list(self.errors),
            "end_reason": self.end_reason,
        }


def job_token(job):
    """把 job 规范化后算一个稳定指纹，用于判断「计划是不是还在为同一套设置算的」。"""
    cleaned = config._clean_sync_job(job)
    raw = json.dumps(cleaned, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _side(entry):
    return entry.side() if entry is not None else None


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_SYNC_LOG_KEEP_DAYS = 14
_SYNC_LOG_MAX_FILES = 80
_SYNC_LOG_MAX_BYTES = 20 * 1024 * 1024
_SYNC_LOG_NAME_MAX_CHARS = 40


def _safe_sync_log_part(name):
    s = "".join(c for c in str(name or "") if c not in '\\/:*?"<>|').strip()
    return (s or "sync")[:_SYNC_LOG_NAME_MAX_CHARS]


def prune_sync_logs():
    """只清理 `sync-*.log`：超过 14 天 / 80 个文件 / 20MB 的旧日志自动删除。"""
    root = config.SCHEDULE_LOG_DIR
    try:
        names = [n for n in os.listdir(root)
                 if n.startswith("sync-") and n.endswith(".log")]
    except OSError:
        return
    files = []
    now = time.time()
    for n in names:
        p = os.path.join(root, n)
        try:
            st = os.stat(p)
        except OSError:
            continue
        files.append((st.st_mtime, st.st_size, p))
    files.sort(reverse=True)
    total = 0
    cutoff = now - _SYNC_LOG_KEEP_DAYS * 86400
    for i, (mtime, size, p) in enumerate(files):
        if mtime < cutoff or i >= _SYNC_LOG_MAX_FILES or total + size > _SYNC_LOG_MAX_BYTES:
            try:
                os.remove(p)
            except OSError:
                pass
        else:
            total += size


class SyncRunLog(object):
    """同步运行日志：按次落盘，按阶段/每秒记录速度，启动时自动清理旧日志。"""

    def __init__(self, job_name, kind, job=None):
        prune_sync_logs()
        os.makedirs(config.SCHEDULE_LOG_DIR, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.path = os.path.join(
            config.SCHEDULE_LOG_DIR,
            "sync-%s-%s-%s.log" % (_safe_sync_log_part(job_name), stamp, kind))
        self._t0 = time.time()
        self._last_progress = 0.0
        self._last_phase = None
        self._lock = threading.Lock()
        self.log("===== %s 开始 · v%s · 任务=%s =====" % (
            kind, config.APP_VERSION, job_name or ""))
        if isinstance(job, dict):
            self.log("设置：模式=%s 比较=%s 容差=%ss 线程=%s 允许删除=%s 目录对=%d" % (
                job.get("variant"), job.get("compare"),
                job.get("mtime_tolerance_s"), job.get("threads"),
                bool(job.get("allow_delete")), len(job.get("pairs") or ())))

    def log(self, msg):
        line = "[%s] %s\n" % (
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
            str(msg))
        try:
            with self._lock:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line)
                    f.flush()
        except OSError:
            pass

    def progress(self, d):
        now = time.time()
        phase = str(d.get("phase") or "")
        if phase == self._last_phase and now - self._last_progress < 1.0:
            return
        self._last_phase = phase
        self._last_progress = now
        elapsed = max(0.001, now - self._t0)
        try:
            if phase == "scan":
                files = int(d.get("files", 0) or 0)
                by = int(d.get("bytes", 0) or 0)
                side = "左端" if d.get("side") == "left" else "右端"
                self.log("进度 scan %s：已发现 %d 个文件 %.1f MB，%.0f 文件/s，已用 %.1fs" % (
                    side, files, by / 1048576.0, files / elapsed, elapsed))
            elif phase in ("sort", "classify", "baseline"):
                files = int(d.get("files", 0) or 0)
                total = int(d.get("total", 0) or 0)
                self.log("进度 %s：%d / %d，%.0f 文件/s，已用 %.1fs" % (
                    phase, files, total, files / elapsed, elapsed))
            elif phase == "run":
                done = int(d.get("done", 0) or 0)
                total = int(d.get("total", 0) or 0)
                bd = int(d.get("bytes_done", 0) or 0)
                self.log("进度 run：%d / %d，复制=%d 删除=%d 失败=%d，"
                         "字节 %.1f MB，%.1f MB/s，%.0f 文件/s，已用 %.1fs" % (
                             done, total, int(d.get("copied", 0) or 0),
                             int(d.get("deleted", 0) or 0),
                             int(d.get("failed", 0) or 0),
                             bd / 1048576.0, bd / 1048576.0 / elapsed,
                             done / elapsed, elapsed))
            elif phase == "cleanup":
                self.log("进度 cleanup：%d / %d，已用 %.1fs" % (
                    int(d.get("done", 0) or 0), int(d.get("total", 0) or 0), elapsed))
        except Exception:
            pass


def _profile_map(profiles):
    if isinstance(profiles, dict):
        return {str(k): v for k, v in profiles.items() if isinstance(v, dict)}
    out = {}
    for p in (profiles or []):
        if isinstance(p, dict) and p.get("name"):
            out[str(p["name"])] = p
    return out


# ===================== 端点 =====================


class LocalEndpoint(object):
    kind = "local"

    def __init__(self, ep):
        raw = config.expand_local_path(ep.get("path") or "")
        self.root = os.path.abspath(raw)
        self.profile = ""
        self.follow_symlinks = False
        self.as_link = False
        self.shadow_root = None
        self.vss_lazy = False
        self.long_path = False
        self.version_dir = config.SYNC_VERSION_DIR
        self.version_skip = config.SYNC_VERSION_DIR
        # UNC / 映射网络盘：扫描可并行，但跳过逐文件 file id 的 os.stat（SMB 往返太贵）
        self.fs_remote = _is_network_path(self.root)

    def describe(self):
        return "本地 " + self.root

    def enable_long_path(self):
        """使用 \\\\?\\ 扩展路径，绕过 Win32 260 字符限制（本进程内生效）。"""
        if os.name != "nt" or self.long_path:
            return
        p = self.root
        if p.startswith("\\\\?\\"):
            self.long_path = True
            return
        if p.startswith("\\\\"):
            self.root = "\\\\?\\UNC\\" + p[2:]
        elif len(p) >= 2 and p[1] == ":":
            self.root = "\\\\?\\" + p
        self.long_path = True

    def validate(self):
        if not self.root:
            raise SyncError("本地路径为空")
        if not os.path.isdir(self.root):
            raise SyncError("本地目录不存在或不是文件夹：%s" % self.root)

    def child_path(self, rel):
        rel = R.normalize_rel(rel)
        if not rel:
            return self.root
        return os.path.join(self.root, *rel.split("/"))

    def read_path(self, rel):
        """源端读取路径；VSS 开启时读影子副本，写路径仍用 child_path。"""
        rel = R.normalize_rel(rel)
        if self.shadow_root:
            if not rel:
                return self.shadow_root
            return os.path.join(self.shadow_root, *rel.split("/"))
        return self.child_path(rel)

    def stat(self, rel):
        p = self.child_path(rel)
        if self.as_link and (_is_junction(p) or os.path.islink(p)):
            try:
                st = os.stat(p, follow_symlinks=False)
                target = _link_target(p)
                return Entry(rel, len(target), 0, "link")
            except OSError:
                return None
        try:
            st = os.stat(p, follow_symlinks=bool(self.follow_symlinks))
        except FileNotFoundError:
            return None
        except OSError as e:
            raise SyncError("读取文件属性失败：%s（%s）" % (p, e)) from e
        if not stat.S_ISREG(st.st_mode):
            return None
        return Entry(rel, st.st_size, int(st.st_mtime), "s", _file_id_of(st))

    def scan(self, flt=None, stop_event=None, progress=None, workers=1):
        """递归扫描本地目录。不跟随符号链接/目录联接；保留名跳过。"""
        if (not self.follow_symlinks and not self.as_link
                and sync_native is not None
                and hasattr(sync_native, "scan_local")):
            try:
                return self._scan_native(flt, stop_event, progress, workers)
            except SyncCancelled:
                raise
            except Exception:
                pass                         # 原生扫描异常 → 退回 Python 扫描
        if (workers and int(workers) > 1 and self.fs_remote
                and not self.follow_symlinks and not self.as_link):
            return _scan_parallel(self, flt, stop_event, progress, workers)
        res = ScanResult()
        root = self.root
        stack = [(root, "")]
        seen_dirs = set()

        def _dir_key(path):
            try:
                st = os.stat(path, follow_symlinks=True)
                return (getattr(st, "st_dev", 0), getattr(st, "st_ino", 0))
            except OSError:
                return None

        rk = _dir_key(root)
        if rk is not None:
            seen_dirs.add(rk)
        count = 0
        while stack:
            if stop_event is not None and stop_event.is_set():
                raise SyncCancelled("已停止")
            abs_dir, rel_dir = stack.pop()
            try:
                with os.scandir(abs_dir) as it:
                    entries = list(it)
            except OSError as e:
                res.errors.append((rel_dir or ".", str(e)))
                continue
            for de in entries:
                name = de.name
                if R.is_reserved_name(name, self.version_skip):
                    res.reserved += 1
                    continue
                rel = name if not rel_dir else rel_dir + "/" + name
                try:
                    is_link = de.is_symlink() or _is_junction(de.path)
                    if is_link:
                        res.links += 1
                        if self.as_link:
                            try:
                                st = os.stat(de.path, follow_symlinks=False)
                                target = _link_target(de.path)
                            except OSError as e:
                                res.errors.append((rel, str(e)))
                                continue
                            res.files[rel] = Entry(
                                rel, len(target), 0, "link")
                            count += 1
                            res.total_bytes += len(target)
                            if progress is not None and count % _SCAN_PROGRESS_EVERY == 0:
                                progress({"files": count, "bytes": res.total_bytes,
                                          "dirs": len(res.dirs)})
                            continue
                        if not self.follow_symlinks:
                            continue
                        st = os.stat(de.path, follow_symlinks=True)
                        if stat.S_ISDIR(st.st_mode):
                            dk = _dir_key(de.path)
                            if dk is not None and dk in seen_dirs:
                                continue
                            if dk is not None:
                                seen_dirs.add(dk)
                            res.dirs.add(rel)
                            stack.append((de.path, rel))
                            continue
                        if not stat.S_ISREG(st.st_mode):
                            continue
                    elif de.is_dir(follow_symlinks=False):
                        dk = _dir_key(de.path)
                        if dk is not None and dk in seen_dirs:
                            continue
                        if dk is not None:
                            seen_dirs.add(dk)
                        res.dirs.add(rel)
                        stack.append((de.path, rel))
                        continue
                    else:
                        if not de.is_file(follow_symlinks=False):
                            continue
                        # 用 DirEntry 自带的元数据（Windows 上来自 FindFirstFile，不再多一次 syscall）；
                        # file id 另按需补：没变/已有基线的文件不调 os.stat。
                        st = de.stat(follow_symlinks=False)
                except OSError as e:
                    res.errors.append((rel, str(e)))
                    continue
                if (flt is not None
                        and not R.passes_filter(rel, st.st_size, int(st.st_mtime), flt)):
                    continue
                res.files[rel] = Entry(rel, st.st_size, int(st.st_mtime), "s")
                count += 1
                res.total_bytes += int(st.st_size)
                if progress is not None and count % _SCAN_PROGRESS_EVERY == 0:
                    progress({"files": count, "bytes": res.total_bytes,
                              "dirs": len(res.dirs)})
        if progress is not None:
            progress({"files": count, "bytes": res.total_bytes, "dirs": len(res.dirs)})
        return res

    def _scan_native(self, flt, stop_event, progress, workers):
        raw = sync_native.scan_local(
            self.root, max(1, min(int(workers or 1), 8)),
            self.version_skip, config.SYNC_TMP_TAG, config.SYNC_PART_SUFFIX)
        files, dirs, reserved, links, errors, _count = raw
        res = ScanResult()
        res.reserved = int(reserved)
        res.links = int(links)
        for rel, msg in errors:
            res.errors.append((rel, msg))
        res.dirs.update(dirs)
        count = 0
        for rel, size, mtime in files:
            if flt is not None and not R.passes_filter(rel, size, mtime, flt):
                continue
            res.files[rel] = Entry(rel, size, mtime, "s")
            res.total_bytes += int(size)
            count += 1
            if progress is not None and count % _SCAN_PROGRESS_EVERY == 0:
                progress({"files": count, "bytes": res.total_bytes,
                          "dirs": len(res.dirs)})
        if progress is not None:
            progress({"files": count, "bytes": res.total_bytes,
                      "dirs": len(res.dirs)})
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        return res

    def _scan_stream_python(self, path, progress=None, stop_event=None):
        """follow 链接模式：Python 枚举并写原生扫描二进制；默认 skip 仍走 C++。"""
        dirs, errors = [], []
        reserved = links = count = total_bytes = 0
        seen_dirs = set()
        root = self.root

        def _key(p):
            try:
                st = os.stat(p, follow_symlinks=True)
                return (getattr(st, "st_dev", 0), getattr(st, "st_ino", 0))
            except OSError:
                return None

        k = _key(root)
        if k is not None:
            seen_dirs.add(k)
        stack = [(root, "")]
        with open(path, "wb", buffering=1 << 20) as f:
            while stack:
                if stop_event is not None and stop_event.is_set():
                    raise SyncCancelled("已停止")
                abs_dir, rel_dir = stack.pop()
                try:
                    with os.scandir(abs_dir) as it:
                        entries = list(it)
                except OSError as e:
                    errors.append((rel_dir or ".", str(e)))
                    continue
                for de in entries:
                    name = de.name
                    if R.is_reserved_name(name, self.version_skip):
                        reserved += 1
                        continue
                    rel = name if not rel_dir else rel_dir + "/" + name
                    try:
                        is_link = de.is_symlink() or _is_junction(de.path)
                        if is_link:
                            links += 1
                            if not self.follow_symlinks:
                                continue
                            st = os.stat(de.path, follow_symlinks=True)
                            if stat.S_ISDIR(st.st_mode):
                                dk = _key(de.path)
                                if dk is not None and dk in seen_dirs:
                                    continue
                                if dk is not None:
                                    seen_dirs.add(dk)
                                dirs.append(rel)
                                stack.append((de.path, rel))
                                continue
                            if not stat.S_ISREG(st.st_mode):
                                continue
                        elif de.is_dir(follow_symlinks=False):
                            dk = _key(de.path)
                            if dk is not None and dk in seen_dirs:
                                continue
                            if dk is not None:
                                seen_dirs.add(dk)
                            dirs.append(rel)
                            stack.append((de.path, rel))
                            continue
                        else:
                            if not de.is_file(follow_symlinks=False):
                                continue
                            st = de.stat(follow_symlinks=False)
                    except OSError as e:
                        errors.append((rel, str(e)))
                        continue
                    rel_b = rel.encode("utf-8")
                    f.write(struct.pack("<I", len(rel_b)))
                    f.write(rel_b)
                    f.write(struct.pack("<qq", int(st.st_size), int(st.st_mtime)))
                    count += 1
                    total_bytes += int(st.st_size)
                    if progress is not None and count % _SCAN_PROGRESS_EVERY == 0:
                        progress({"files": count, "bytes": total_bytes,
                                  "dirs": len(dirs)})
        if progress is not None:
            progress({"files": count, "bytes": total_bytes, "dirs": len(dirs)})
        return dirs, reserved, links, errors, count

    def scan_stream_file(self, workers=1, collect_limit=0, progress=None,
                         stop_event=None, scan_slot=0, reset_cancel=True):
        """原生扫描到临时二进制文件（供大计划流式落 SQLite；小计划再读回）。"""
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        if reset_cancel and sync_native is not None and hasattr(sync_native, "reset_cancel"):
            sync_native.reset_cancel()
        fd, path = tempfile.mkstemp(prefix=sync_tmp.pid_prefix("scan"), suffix=".bin",
                                    dir=config.DATA_DIR)
        os.close(fd)
        if self.follow_symlinks:
            try:
                dirs, reserved, links, errors, count = self._scan_stream_python(
                    path, progress, stop_event)
            except Exception:
                try:
                    os.remove(path)
                except OSError:
                    pass
                raise
            return {"path": path, "dirs": dirs, "reserved": reserved,
                    "links": links, "errors": errors, "count": count,
                    "files": [], "spilled": bool(count)}
        try:
            def _run():
                try:
                    box["raw"] = sync_native.scan_local(
                        self.root, max(1, min(int(workers or 1), 8)),
                        self.version_skip, config.SYNC_TMP_TAG,
                        config.SYNC_PART_SUFFIX, path, int(collect_limit or 0),
                        int(scan_slot))
                except BaseException as exc:      # noqa: BLE001
                    box["err"] = exc
            box = {}
            if ((progress is not None or stop_event is not None)
                    and hasattr(sync_native, "scan_status")):
                th = threading.Thread(target=_run, daemon=True)
                th.start()
                while th.is_alive():
                    th.join(0.2)
                    if th.is_alive():
                        if stop_event is not None and stop_event.is_set():
                            try:
                                sync_native.request_cancel(True)
                            except Exception:
                                pass
                        try:
                            files_n, bytes_n = sync_native.scan_status(int(scan_slot))
                            if progress is not None:
                                progress({"files": int(files_n), "bytes": int(bytes_n)})
                        except Exception:
                            pass
                if "err" in box:
                    err = box["err"]
                    if "cancelled" in str(err).lower():
                        raise SyncCancelled("已停止") from err
                    raise err
                raw = box["raw"]
            else:
                _run()
                if "err" in box:
                    err = box["err"]
                    if "cancelled" in str(err).lower():
                        raise SyncCancelled("已停止") from err
                    raise err
                raw = box["raw"]
        except Exception:
            try:
                os.remove(path)
            except OSError:
                pass
            raise
        files, dirs, reserved, links, errors, count = raw
        if progress is not None and hasattr(sync_native, "scan_status"):
            try:
                files_n, bytes_n = sync_native.scan_status(int(scan_slot))
                progress({"files": int(files_n), "bytes": int(bytes_n)})
            except Exception:
                pass
        return {"path": path, "dirs": dirs, "reserved": reserved,
                "links": links, "errors": errors, "count": count,
                "files": files, "spilled": bool(count) and not files}

    def result_from_list(self, scan, flt, stop_event, progress):
        """内存扫描列表 → ScanResult（过滤、Entry、进度）；不读二进制。"""
        res = ScanResult()
        res.dirs.update(scan.get("dirs") or ())
        res.reserved = int(scan.get("reserved") or 0)
        res.links = int(scan.get("links") or 0)
        for rel, msg in scan.get("errors") or ():
            res.errors.append((rel, msg))
        count = 0
        for rel, size, mtime in scan.get("files") or ():
            if stop_event is not None and stop_event.is_set():
                raise SyncCancelled("已停止")
            if flt is not None and not R.passes_filter(rel, size, mtime, flt):
                continue
            res.files[rel] = Entry(rel, size, mtime, "s")
            res.total_bytes += int(size)
            count += 1
            if progress is not None and count % _SCAN_PROGRESS_EVERY == 0:
                progress({"files": count, "bytes": res.total_bytes,
                          "dirs": len(res.dirs)})
        if progress is not None:
            progress({"files": count, "bytes": res.total_bytes,
                      "dirs": len(res.dirs)})
        return res

    def load_stream_file(self, scan, flt, stop_event, progress):
        """把流式扫描文件读成 ScanResult（过滤、建 Entry、进度），并删除临时文件。"""
        res = ScanResult()
        res.dirs.update(scan.get("dirs") or ())
        res.reserved = int(scan.get("reserved") or 0)
        res.links = int(scan.get("links") or 0)
        for rel, msg in scan.get("errors") or ():
            res.errors.append((rel, msg))
        count = 0
        try:
            for rel, size, mtime in _iter_scan_bin(scan["path"]):
                if stop_event is not None and stop_event.is_set():
                    raise SyncCancelled("已停止")
                if flt is not None and not R.passes_filter(rel, size, mtime, flt):
                    continue
                res.files[rel] = Entry(rel, size, mtime, "s")
                res.total_bytes += int(size)
                count += 1
                if progress is not None and count % _SCAN_PROGRESS_EVERY == 0:
                    progress({"files": count, "bytes": res.total_bytes,
                              "dirs": len(res.dirs)})
        finally:
            try:
                os.remove(scan["path"])
            except OSError:
                pass
        if progress is not None:
            progress({"files": count, "bytes": res.total_bytes,
                      "dirs": len(res.dirs)})
        return res

    def _hash_path(self, path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(_MAX_HASH_READ)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()

    def hash_file(self, entry):
        try:
            return self._hash_path(self.read_path(entry.rel))
        except OSError:
            if not self.vss_lazy or self.shadow_root:
                raise
            vol = _vss_volume_root(self.root)
            if not vol:
                raise
            sid, dev = _vss_create_shadow(vol)
            old = self.shadow_root
            try:
                rel = os.path.relpath(self.root, vol)
                self.shadow_root = (dev if rel == "." else
                                    dev + "\\" + rel.replace("/", "\\"))
                return self._hash_path(self.read_path(entry.rel))
            finally:
                self.shadow_root = old
                _vss_delete_shadow(sid)

    def move_to_version(self, rel, stamp, naming="time_folder"):
        """把 rel 移到 `root/.transfer_versions/<stamp>/<rel>`；返回版本相对路径。"""
        src = self.child_path(rel)
        for n in range(0, 1000):
            vrel = self.version_dir + "/" + R.version_rel_path(stamp, rel, n, naming)
            vabs = self.child_path(vrel)
            if os.path.exists(vabs):
                continue
            parent = os.path.dirname(vabs)
            if parent:
                os.makedirs(parent, exist_ok=True)
            os.replace(src, vabs)
            return vrel
        raise SyncError("版本目录里同名文件太多，无法版本化：%s" % rel)

    def rename_rel(self, src_rel, dst_rel):
        """把一端里的旧路径改名成新路径（跟随另一端检测到的重命名）。"""
        src = self.child_path(src_rel)
        dst = self.child_path(dst_rel)
        parent = os.path.dirname(dst)
        if parent:
            os.makedirs(parent, exist_ok=True)
        os.replace(src, dst)

    def rmdir_rel(self, rel):
        """删空目录；非空/不存在返回 False（不抛）。"""
        try:
            os.rmdir(self.child_path(rel))
            return True
        except OSError:
            return False

    def list_dir_strict(self, rel):
        files, dirs = [], []
        with os.scandir(self.child_path(rel)) as it:
            for de in it:
                if de.is_dir(follow_symlinks=False):
                    dirs.append(de.name)
                elif de.is_file(follow_symlinks=False):
                    st = de.stat(follow_symlinks=False)
                    files.append((de.name, st.st_size, int(st.st_mtime)))
        return files, dirs

    def delete_rel(self, rel):
        p = self.child_path(rel)
        if self.as_link and _is_junction(p):
            os.rmdir(p)
        else:
            os.remove(p)

    def ensure_dir(self, rel_dir):
        if not rel_dir:
            return
        os.makedirs(self.child_path(rel_dir), exist_ok=True)

    def fill_file_id(self, entry):
        """需要时才 os.stat 取稳定 file id（Windows 的 DirEntry.stat 没有 st_ino）。"""
        try:
            st = os.stat(self.child_path(entry.rel),
                         follow_symlinks=bool(self.follow_symlinks))
            entry.file_id = _file_id_of(st)
        except OSError:
            entry.file_id = None

    def close(self):
        pass


def _is_junction(path):
    fn = getattr(os.path, "isjunction", None)
    if fn is None:
        return False
    try:
        return bool(fn(path))
    except OSError:
        return False


def _link_target(path):
    """链接对象指向的路径；junction 用 realpath 去掉 \\\\?\\ 前缀。"""
    if _is_junction(path):
        return os.path.realpath(path)
    try:
        return os.readlink(path)
    except OSError:
        return os.path.realpath(path)


def _create_link(src, dst):
    """按源链接对象创建目标链接（junction 用 mklink /J，其余用 os.symlink）。"""
    target = _link_target(src)
    parent = os.path.dirname(dst)
    if parent:
        os.makedirs(parent, exist_ok=True)
    if os.path.exists(dst) or os.path.islink(dst) or _is_junction(dst):
        raise SyncError("链接目标已经存在：%s" % dst)
    if _is_junction(src):
        comspec = os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe")
        p = subprocess.run(
            [comspec, "/c", "mklink", "/J", dst, target],
            capture_output=True)
        if p.returncode != 0 or not _is_junction(dst):
            raise SyncError("创建 junction 失败：%s" % target)
    else:
        os.symlink(target, dst, target_is_directory=os.path.isdir(src))


class FtpEndpoint(object):
    """FTP / FTPS 端点。用 FTPPooledConn（带断线重连与 TLS 参数）做所有 IO。"""
    kind = "ftp"

    def __init__(self, ep, profiles=None, log=None, timeout=10):
        self.profile_name = ep.get("profile") or ""
        self.profile = _profile_map(profiles).get(self.profile_name) or {}
        raw = (ep.get("path") or "").strip() or \
            (self.profile.get("remote_dir") or "").strip()
        if raw and not raw.startswith("/"):
            raw = "/" + raw.replace("\\", "/")
        self.root = (raw.rstrip("/") or "/") if raw else "/"
        self._log = log or (lambda m: None)
        self.version_dir = config.SYNC_VERSION_DIR
        self.version_skip = config.SYNC_VERSION_DIR
        self._timeout = int(self.profile.get("timeout") or timeout)
        # 每线程一条连接（并发复制时各用各的）；close() 时统一关掉。
        self._tls = threading.local()
        self._conns = []
        self._conns_lock = threading.Lock()

    def describe(self):
        return "FTP %s%s" % (self.profile.get("host", "?"), self.root)

    def _get_conn(self):
        conn = getattr(self._tls, "conn", None)
        if conn is not None:
            return conn
        if not self.profile:
            raise SyncError("FTP 配置不存在：%r（请先在设置页新建/选择配置）" % self.profile_name)
        host = self.profile.get("host") or ""
        if not host:
            raise SyncError("FTP 配置 %r 缺少服务器地址" % self.profile_name)
        conn = ftp_client.FTPPooledConn(
            host, self.profile.get("user") or "", self.profile.get("password") or "",
            int(self.profile.get("port") or 21),
            timeout=self._timeout, log_callback=self._log,
            tls_mode=self.profile.get("tls_mode", "none"),
            allow_selfsigned=self.profile.get("allow_selfsigned", False))
        self._tls.conn = conn
        with self._conns_lock:
            self._conns.append(conn)
        return conn

    def close(self):
        with self._conns_lock:
            conns, self._conns = self._conns, []
        for conn in conns:
            try:
                conn.close()
            except Exception:
                pass
        self._tls = threading.local()

    def validate(self):
        conn = self._get_conn()
        try:
            conn.cwd(self.root)
        except Exception as e:
            raise SyncError("无法进入远程目录 %s：%s" % (self.root, e)) from e

    def _abs(self, rel):
        rel = R.normalize_rel(rel)
        if self.root == "/":
            return "/" + rel if rel else "/"
        return self.root + "/" + rel if rel else self.root

    def child_path(self, rel):
        return self._abs(rel)

    def stat(self, rel):
        conn = self._get_conn()
        abs_path = self._abs(rel)
        size = conn.size(abs_path)
        if size is None:
            # 服务器不支持 SIZE，或文件不存在 → 用父目录严格列举区分
            parent_rel = R.normalize_rel(rel).rpartition("/")[0]
            try:
                files, _dirs = conn.list_dir_strict(self._abs(parent_rel))
            except Exception as e:
                # 父目录本来就不存在（新目录还没建）→ 这个文件当然不存在，返回 None；
                # 父目录存在但列举失败（权限/断线）才是真错误。
                try:
                    conn.cwd(self._abs(parent_rel))
                except Exception:
                    return None
                raise SyncError("读取远端属性失败：%s（%s）" % (abs_path, e)) from e
            name = rel.rpartition("/")[2]
            for n, s, _mraw, mnorm, mprec in files:
                if n == name:
                    return Entry(rel, s, mnorm, mprec or "s")
            return None
        mtime = conn.mtime(abs_path)
        return Entry(rel, size, mtime, "s")

    def scan(self, flt=None, stop_event=None, progress=None, workers=1):
        res = ScanResult()
        if workers and int(workers) > 1:
            return _scan_parallel(self, flt, stop_event, progress, workers)
        conn = self._get_conn()
        stack = [("", self.root)]
        count = 0
        while stack:
            if stop_event is not None and stop_event.is_set():
                raise SyncCancelled("已停止")
            rel_dir, abs_dir = stack.pop()
            try:
                files, subdirs = conn.list_dir_strict(abs_dir)
            except Exception as e:      # noqa: BLE001 —— 交给 build_plan 判"扫描不完整"
                res.errors.append((rel_dir or ".", str(e)))
                continue
            for name, size, _mraw, mnorm, mprec in files:
                if R.is_reserved_name(name, self.version_skip):
                    res.reserved += 1
                    continue
                rel = name if not rel_dir else rel_dir + "/" + name
                if flt is not None and not R.passes_filter(rel, size, mnorm, flt):
                    continue
                res.files[rel] = Entry(rel, size, mnorm, mprec or "s")
                res.total_bytes += int(size)
                count += 1
                if progress is not None and count % _SCAN_PROGRESS_EVERY == 0:
                    progress({"files": count, "bytes": res.total_bytes,
                              "dirs": len(res.dirs)})
            for name in subdirs:
                if R.is_reserved_name(name, self.version_skip):
                    res.reserved += 1
                    continue
                rel = name if not rel_dir else rel_dir + "/" + name
                res.dirs.add(rel)
                stack.append((rel, self._abs(rel)))
        if progress is not None:
            progress({"files": count, "bytes": res.total_bytes, "dirs": len(res.dirs)})
        return res

    def hash_file(self, entry):
        return self._get_conn().hash_file(self._abs(entry.rel), "sha256")

    def move_to_version(self, rel, stamp, naming="time_folder"):
        conn = self._get_conn()
        for n in range(0, 1000):
            vrel = self.version_dir + "/" + R.version_rel_path(stamp, rel, n, naming)
            vabs = self._abs(vrel)
            try:
                if conn.size(vabs) is not None:
                    continue
            except Exception:
                pass
            conn.ensure_remote_dir(vabs.rpartition("/")[0])
            conn.rename(self._abs(rel), vabs)
            return vrel
        raise SyncError("版本目录里同名文件太多，无法版本化：%s" % rel)

    def rename_rel(self, src_rel, dst_rel):
        conn = self._get_conn()
        dst = self._abs(dst_rel)
        conn.ensure_remote_dir(dst.rpartition("/")[0])
        conn.rename(self._abs(src_rel), dst)

    def rmdir_rel(self, rel):
        try:
            self._get_conn().rmdir(self._abs(rel))
            return True
        except Exception:
            return False

    def list_dir_strict(self, rel):
        files, dirs = self._get_conn().list_dir_strict(self._abs(rel))
        return [(n, s, mnorm) for n, s, _raw, mnorm, _prec in files], list(dirs)

    def delete_rel(self, rel):
        self._get_conn().delete_file(self._abs(rel))

    def ensure_dir(self, rel_dir):
        if rel_dir:
            self._get_conn().ensure_remote_dir(self._abs(rel_dir))

    def put_local(self, local_path, rel, expected_size):
        """本地上传到本端点（远端原子 .part 上传 + SIZE 校验），返回新的远端 Entry。"""
        conn = self._get_conn()
        abs_path = self._abs(rel)
        conn.ensure_remote_dir(abs_path.rpartition("/")[0])
        conn.upload_file(local_path, abs_path)
        new = self.stat(rel)
        if new is None or new.size != expected_size:
            raise SyncError("上传后校验失败：%s" % rel)
        return new

    def get_to_local(self, rel, local_path, expected_size):
        """从本端点下载到 local_path（调用方负责给它一个临时名字）。"""
        conn = self._get_conn()
        conn.download_file(self._abs(rel), local_path, None)
        try:
            got = os.path.getsize(local_path)
        except OSError as e:
            raise SyncError("下载后读不到文件：%s（%s）" % (rel, e)) from e
        if got != expected_size:
            raise SyncError("下载字节数不符：%s（期望 %s，实际 %s）" % (rel, expected_size, got))


class SftpEndpoint(object):
    """SFTP 端点（paramiko，密码认证；主机密钥首次自动信任 —— 内网自建服务器常见）。"""
    kind = "sftp"

    def __init__(self, ep, profiles=None, log=None, timeout=10):
        self.profile_name = ep.get("profile") or ""
        self.profile = _profile_map(profiles).get(self.profile_name) or {}
        raw = (ep.get("path") or "").strip() or \
            (self.profile.get("remote_dir") or "").strip()
        if raw and not raw.startswith("/"):
            raw = "/" + raw.replace("\\", "/")
        self.root = (raw.rstrip("/") or "/") if raw else "/"
        self._log = log or (lambda m: None)
        self.version_dir = config.SYNC_VERSION_DIR
        self.version_skip = config.SYNC_VERSION_DIR
        self._timeout = int(self.profile.get("timeout") or timeout)
        self._tls = threading.local()
        self._conns = []
        self._conns_lock = threading.Lock()

    def describe(self):
        return "SFTP %s%s" % (self.profile.get("host", "?"), self.root)

    def _get_conn(self):
        sftp = getattr(self._tls, "sftp", None)
        if sftp is not None:
            return sftp
        if paramiko is None:
            raise SyncError("使用 SFTP 需要安装 paramiko：pip install -r requirements.txt")
        if not self.profile:
            raise SyncError("SFTP 配置不存在：%r（请先在设置页新建/选择配置）" % self.profile_name)
        host = self.profile.get("host") or ""
        if not host:
            raise SyncError("SFTP 配置 %r 缺少服务器地址" % self.profile_name)
        try:
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            keyfile = (self.profile.get("keyfile") or "").strip()
            if keyfile:
                keyfile = config.expand_local_path(keyfile)
            use_agent = bool(self.profile.get("use_agent", False))
            kw = dict(
                hostname=host,
                port=int(self.profile.get("port") or 22),
                username=self.profile.get("user") or "",
                timeout=self._timeout, banner_timeout=self._timeout,
                auth_timeout=self._timeout,
                compress=bool(self.profile.get("compress", False)))
            if keyfile:
                kw.update(password=None, key_filename=keyfile,
                          allow_agent=use_agent, look_for_keys=True)
            elif use_agent:
                kw.update(password=None, allow_agent=True,
                          look_for_keys=False)
            else:
                kw.update(password=self.profile.get("password") or "",
                          allow_agent=False, look_for_keys=False)
            client.connect(**kw)
            sftp = client.open_sftp()
        except Exception as e:              # noqa: BLE001
            raise SyncError("连接 SFTP 失败（%s:%s）：%s" % (
                host, self.profile.get("port") or 22, e)) from e
        self._tls.sftp = sftp
        self._tls.client = client
        with self._conns_lock:
            self._conns.append((client, sftp))
        return sftp

    def close(self):
        with self._conns_lock:
            conns, self._conns = self._conns, []
        for client, sftp in conns:
            try:
                sftp.close()
            except Exception:
                pass
            try:
                client.close()
            except Exception:
                pass
        self._tls = threading.local()

    def validate(self):
        sftp = self._get_conn()
        try:
            st = sftp.stat(self.root)
        except Exception as e:              # noqa: BLE001
            raise SyncError("无法进入远程目录 %s：%s" % (self.root, e)) from e
        if st.st_mode is not None and not stat.S_ISDIR(st.st_mode):
            raise SyncError("远程路径不是目录：%s" % self.root)

    def _abs(self, rel):
        rel = R.normalize_rel(rel)
        if self.root == "/":
            return "/" + rel if rel else "/"
        return self.root + "/" + rel if rel else self.root

    def child_path(self, rel):
        return self._abs(rel)

    def stat(self, rel):
        sftp = self._get_conn()
        try:
            st = sftp.stat(self._abs(rel))
        except FileNotFoundError:
            return None
        except IOError as e:
            if getattr(e, "errno", None) == errno.ENOENT:
                return None
            raise SyncError("读取远端属性失败：%s（%s）" % (self._abs(rel), e)) from e
        except Exception as e:              # noqa: BLE001
            raise SyncError("读取远端属性失败：%s（%s）" % (self._abs(rel), e)) from e
        if st.st_mode is not None and not stat.S_ISREG(st.st_mode):
            return None
        return Entry(rel, st.st_size, int(st.st_mtime) if st.st_mtime is not None else None, "s")

    def scan(self, flt=None, stop_event=None, progress=None, workers=1):
        res = ScanResult()
        if workers and int(workers) > 1:
            return _scan_parallel(self, flt, stop_event, progress, workers)
        sftp = self._get_conn()
        stack = [("", self.root)]
        count = 0
        while stack:
            if stop_event is not None and stop_event.is_set():
                raise SyncCancelled("已停止")
            rel_dir, abs_dir = stack.pop()
            try:
                attrs = sftp.listdir_attr(abs_dir)
            except Exception as e:          # noqa: BLE001 —— 交给 build_plan 判扫描不完整
                res.errors.append((rel_dir or ".", str(e)))
                continue
        for a in attrs:
            name = a.filename
            if R.is_reserved_name(name, self.version_skip):
                res.reserved += 1
                continue
            rel = name if not rel_dir else rel_dir + "/" + name
            mode = a.st_mode or 0
            if mode == 0:
                try:
                    mode = sftp.stat(self._abs(rel)).st_mode or 0
                except Exception:
                    mode = 0
            if stat.S_ISDIR(mode):
                res.dirs.add(rel)
                stack.append((rel, self._abs(rel)))
            elif stat.S_ISLNK(mode):
                res.links += 1
            elif stat.S_ISREG(mode):
                if (flt is not None
                        and not R.passes_filter(rel, a.st_size, a.st_mtime, flt)):
                    continue
                res.files[rel] = Entry(rel, a.st_size, a.st_mtime, "s")
                res.total_bytes += int(a.st_size or 0)
                count += 1
                if progress is not None and count % _SCAN_PROGRESS_EVERY == 0:
                    progress({"files": count, "bytes": res.total_bytes,
                              "dirs": len(res.dirs)})
        if progress is not None:
            progress({"files": count, "bytes": res.total_bytes, "dirs": len(res.dirs)})
        return res

    def hash_file(self, entry):
        sftp = self._get_conn()
        h = hashlib.sha256()
        f = sftp.open(self._abs(entry.rel), "rb")
        try:
            while True:
                chunk = f.read(_MAX_HASH_READ)
                if not chunk:
                    break
                h.update(chunk)
        finally:
            try:
                f.close()
            except Exception:
                pass
        return h.hexdigest()

    def _mkdirs(self, abs_dir):
        sftp = self._get_conn()
        if not abs_dir or abs_dir == "/":
            return
        parts = [p for p in abs_dir.strip("/").split("/") if p]
        cur = ""
        for p in parts:
            cur = cur + "/" + p
            try:
                sftp.stat(cur)
            except Exception:
                try:
                    sftp.mkdir(cur)
                except Exception:
                    # 可能是并发/别的进程刚建好；再 stat 一次确认
                    try:
                        sftp.stat(cur)
                    except Exception as e:
                        raise SyncError("创建远程目录失败：%s（%s）" % (cur, e)) from e

    def ensure_dir(self, rel_dir):
        if rel_dir:
            self._mkdirs(self._abs(rel_dir))

    def move_to_version(self, rel, stamp, naming="time_folder"):
        sftp = self._get_conn()
        for n in range(0, 1000):
            vrel = self.version_dir + "/" + R.version_rel_path(stamp, rel, n, naming)
            vabs = self._abs(vrel)
            try:
                sftp.stat(vabs)
                continue
            except Exception:
                pass
            self._mkdirs(vabs.rpartition("/")[0])
            sftp.rename(self._abs(rel), vabs)
            return vrel
        raise SyncError("版本目录里同名文件太多，无法版本化：%s" % rel)

    def rename_rel(self, src_rel, dst_rel):
        sftp = self._get_conn()
        dst = self._abs(dst_rel)
        self._mkdirs(dst.rpartition("/")[0])
        sftp.rename(self._abs(src_rel), dst)

    def rmdir_rel(self, rel):
        try:
            self._get_conn().rmdir(self._abs(rel))
            return True
        except Exception:
            return False

    def list_dir_strict(self, rel):
        attrs = self._get_conn().listdir_attr(self._abs(rel))
        files, dirs = [], []
        for a in attrs:
            mode = a.st_mode or 0
            if stat.S_ISDIR(mode):
                dirs.append(a.filename)
            elif stat.S_ISREG(mode):
                files.append((a.filename, a.st_size, a.st_mtime))
        return files, dirs

    def delete_rel(self, rel):
        self._get_conn().remove(self._abs(rel))

    def put_local(self, local_path, rel, expected_size):
        sftp = self._get_conn()
        abs_path = self._abs(rel)
        self._mkdirs(abs_path.rpartition("/")[0])
        tmp = abs_path + config.SYNC_PART_SUFFIX
        sftp.put(local_path, tmp)
        try:
            st = sftp.stat(tmp)
            if st.st_size != expected_size:
                raise SyncError("上传后校验失败：%s（远端 %s，期望 %s）" % (
                    rel, st.st_size, expected_size))
            try:
                sftp.stat(abs_path)
                sftp.remove(abs_path)       # SFTP 的 rename 不一定允许覆盖
            except Exception:
                pass
            sftp.rename(tmp, abs_path)
        except Exception:
            try:
                sftp.remove(tmp)
            except Exception:
                pass
            raise
        new = self.stat(rel)
        if new is None or new.size != expected_size:
            raise SyncError("上传后校验失败：%s" % rel)
        return new

    def get_to_local(self, rel, local_path, expected_size):
        sftp = self._get_conn()
        sftp.get(self._abs(rel), local_path)
        try:
            got = os.path.getsize(local_path)
        except OSError as e:
            raise SyncError("下载后读不到文件：%s（%s）" % (rel, e)) from e
        if got != expected_size:
            raise SyncError("下载字节数不符：%s（期望 %s，实际 %s）" % (
                rel, expected_size, got))


def _scan_chunk(ep, rel_dir, flt):
    """并行扫描 worker：列一个目录并做过滤。返回 (entries, subdirs, reserved, links)。"""
    reserved = 0
    links = 0
    entries = []
    subdirs = []
    if ep.kind == "local":
        with os.scandir(ep.child_path(rel_dir)) as it:
            des = list(it)
        for de in des:
            name = de.name
            if R.is_reserved_name(name, getattr(ep, "version_skip", None)):
                reserved += 1
                continue
            rel = name if not rel_dir else rel_dir + "/" + name
            try:
                if de.is_symlink():
                    links += 1
                    continue
                if de.is_dir(follow_symlinks=False):
                    if _is_junction(de.path):
                        links += 1
                        continue
                    subdirs.append(rel)
                    continue
                if not de.is_file(follow_symlinks=False):
                    continue
                st = de.stat(follow_symlinks=False)
            except OSError:
                continue
            if (flt is not None
                    and not R.passes_filter(rel, st.st_size, int(st.st_mtime), flt)):
                continue
            entries.append((rel, st.st_size, int(st.st_mtime), "s"))
        return entries, subdirs, reserved, links
    if ep.kind == "ftp":
        files, dirs = ep._get_conn().list_dir_strict(ep._abs(rel_dir))
        for name, size, _mraw, mnorm, mprec in files:
            if R.is_reserved_name(name, getattr(ep, "version_skip", None)):
                reserved += 1
                continue
            rel = name if not rel_dir else rel_dir + "/" + name
            if flt is not None and not R.passes_filter(rel, size, mnorm, flt):
                continue
            entries.append((rel, size, mnorm, mprec or "s"))
        for name in dirs:
            if R.is_reserved_name(name, getattr(ep, "version_skip", None)):
                reserved += 1
                continue
            rel = name if not rel_dir else rel_dir + "/" + name
            subdirs.append(rel)
        return entries, subdirs, reserved, links

    sftp = ep._get_conn()
    attrs = sftp.listdir_attr(ep._abs(rel_dir))
    for a in attrs:
        name = a.filename
        if R.is_reserved_name(name, getattr(ep, "version_skip", None)):
            reserved += 1
            continue
        rel = name if not rel_dir else rel_dir + "/" + name
        mode = a.st_mode or 0
        if mode == 0:
            try:
                mode = sftp.stat(ep._abs(rel)).st_mode or 0
            except Exception:
                mode = 0
        if stat.S_ISDIR(mode):
            subdirs.append(rel)
        elif stat.S_ISLNK(mode):
            links += 1
        elif stat.S_ISREG(mode):
            if (flt is not None
                    and not R.passes_filter(rel, a.st_size, a.st_mtime, flt)):
                continue
            entries.append((rel, a.st_size, a.st_mtime, "s"))
    return entries, subdirs, reserved, links


def _scan_parallel(ep, flt, stop_event, progress, workers):
    """FTP/SFTP 并行扫描：用 workers 条线程（每条线程一条连接）同时列目录。"""
    res = ScanResult()
    workers = max(1, int(workers or 1))
    todo = [""]
    futures = {}
    count = 0
    try:
        with ThreadPoolExecutor(max_workers=workers,
                                thread_name_prefix="sync-scan") as ex:
            while todo or futures:
                if stop_event is not None and stop_event.is_set():
                    for f in list(futures):
                        f.cancel()
                    raise SyncCancelled("已停止")
                while todo and len(futures) < workers:
                    rel_dir = todo.pop()
                    fut = ex.submit(_scan_chunk, ep, rel_dir, flt)
                    futures[fut] = rel_dir
                if not futures:
                    break
                done, _pending = wait(list(futures), return_when=FIRST_COMPLETED)
                for fut in done:
                    rel_dir = futures.pop(fut)
                    try:
                        entries, subdirs, reserved, links = fut.result()
                    except Exception as e:      # noqa: BLE001
                        res.errors.append((rel_dir or ".", str(e)))
                        continue
                    res.reserved += reserved
                    res.links += links
                    for rel, size, mnorm, mprec in entries:
                        res.files[rel] = Entry(rel, size, mnorm, mprec)
                        res.total_bytes += int(size or 0)
                        count += 1
                        if progress is not None and count % _SCAN_PROGRESS_EVERY == 0:
                            progress({"files": count, "bytes": res.total_bytes,
                                      "dirs": len(res.dirs)})
                    for rel in subdirs:
                        res.dirs.add(rel)
                        todo.append(rel)
    finally:
        if progress is not None:
            progress({"files": count, "bytes": res.total_bytes,
                      "dirs": len(res.dirs)})
    return res


def _make_endpoint(ep, profiles, log=None, timeout=10):
    kind = ep.get("kind")
    if kind == "local":
        return LocalEndpoint(ep)
    if kind == "ftp":
        return FtpEndpoint(ep, profiles, log=log, timeout=timeout)
    if kind == "sftp":
        return SftpEndpoint(ep, profiles, log=log, timeout=timeout)
    raise SyncError("不支持的端点类型：%r" % (kind,))


def list_remote_dirs(kind, profiles, profile_name, path):
    """列出 FTP/SFTP 某个目录的直接子目录（给同步页的远程目录浏览用）。

    返回 {ok, path, parent, dirs} 或 {ok: False, error}。只读，不建目录、不改文件。
    """
    if kind not in ("ftp", "sftp"):
        return {"ok": False, "error": "只有 FTP/SFTP 支持远程浏览", "dirs": []}
    ep = _make_endpoint({"kind": kind, "path": path or "/",
                         "profile": profile_name}, profiles, timeout=10)
    try:
        ep.validate()
        if kind == "ftp":
            _files, dirs = ep._get_conn().list_dir_strict(ep.root)
        else:
            attrs = ep._get_conn().listdir_attr(ep.root)
            dirs = [a.filename for a in attrs
                    if stat.S_ISDIR(a.st_mode or 0)]
        parent = ep.root.rstrip("/").rpartition("/")[0] or "/"
        return {"ok": True, "path": ep.root, "parent": parent,
                "dirs": sorted(dirs)}
    except Exception as e:                  # noqa: BLE001
        return {"ok": False, "error": str(e), "path": path or "/", "dirs": []}
    finally:
        try:
            ep.close()
        except Exception:
            pass


# ===================== 引擎 =====================


class _BaselineBatch(object):
    """批量写基线：攒够 batch_size 条或收尾时一次事务提交。

    同步执行的大批量复制用 5000 条/事务；配置/清理等小操作沿用 DB_BATCH_SIZE。
    """

    def __init__(self, db, batch_size=None):
        self._db = db
        self._batch_size = max(1, int(batch_size or config.DB_BATCH_SIZE))
        self._ops = {}
        self._pending = 0

    def _bucket(self, pair_id):
        b = self._ops.get(pair_id)
        if b is None:
            b = {"upserts": {}, "deletes": set()}
            self._ops[pair_id] = b
        return b

    def upsert(self, pair_id, row):
        b = self._bucket(pair_id)
        rel = row["rel_path"]
        b["deletes"].discard(rel)
        b["upserts"][rel] = row
        self._pending += 1
        self._maybe_flush()

    def delete(self, pair_id, rel):
        b = self._bucket(pair_id)
        b["upserts"].pop(rel, None)
        if rel not in b["deletes"]:
            b["deletes"].add(rel)
            self._pending += 1
        self._maybe_flush()

    def _maybe_flush(self):
        if self._pending >= self._batch_size:
            self.flush()

    def flush(self):
        for pair_id, b in list(self._ops.items()):
            ups = list(b["upserts"].values())
            dels = list(b["deletes"])
            if ups or dels:
                self._db.apply_sync_state_ops(pair_id, upserts=ups, deletes=dels)
        self._ops = {}
        self._pending = 0


class SyncEngine(object):
    def __init__(self, db, log=None, retry_count=0, ftp_timeout=10):
        self._db = db
        self._log = log or (lambda msg: None)
        self._retry_count = max(0, int(retry_count or 0))
        self._ftp_timeout = int(ftp_timeout or 10)

    # ---------- 任务锁 / 心跳 ----------

    @contextlib.contextmanager
    def _compare_guard(self):
        """对比是只读的：只查一次「有没有别的任务在跑」，不抢写任务锁、不写 SQLite。
        真正执行时再 claim_task（execute 里）。这样每次点「对比」省掉一次事务写入。
        """
        if self._db is not None:
            active = self._db.find_active_task()
            if active is not None:
                from state_db import TaskLockedError
                raise TaskLockedError(active)
        yield 0, {}

    @contextlib.contextmanager
    def _task_lock(self, job):
        if self._db is None:
            raise SyncError("状态库不可用，不能运行同步")
        task_id = self._db.claim_task(
            "sync", str(job.get("name") or "同步"),
            "sync", "", str(job.get("variant") or "sync"), set(), 0)
        fin = {"total_seen": 0, "done_count": 0, "skipped_count": 0,
               "failed_count": 0, "end_reason": "", "status": "finished"}
        stop_beat = threading.Event()

        def _beat():
            while not stop_beat.wait(config.DB_HEARTBEAT_INTERVAL_S):
                try:
                    self._db.heartbeat_short(task_id)
                except Exception:
                    pass

        th = threading.Thread(target=_beat, name="sync-heartbeat", daemon=True)
        th.start()
        try:
            yield task_id, fin
        except BaseException as exc:
            stop_beat.set()
            th.join(timeout=2.0)
            try:
                self._db.abort_task(
                    task_id, "stopped" if isinstance(exc, SyncCancelled) else "error")
            except Exception:
                pass
            raise
        else:
            stop_beat.set()
            th.join(timeout=2.0)
            try:
                self._db.finish_task_short(
                    task_id, fin.get("status", "finished"),
                    total_seen=fin["total_seen"], done_count=fin["done_count"],
                    skipped_count=fin["skipped_count"], failed_count=fin["failed_count"],
                    end_reason=fin["end_reason"])
            except Exception:
                pass

    # ---------- 计划 ----------

    def build_plan(self, job, profiles=None, *, stop_event=None, progress=None):
        cleaned = config._clean_sync_job(job)
        prev = (_set_process_priority(0x4000)
                if cleaned and cleaned.get("background_priority") else None)
        try:
            return self._build_plan_impl(job, profiles, stop_event=stop_event,
                                         progress=progress)
        finally:
            if prev is not None:
                _set_process_priority(prev)

    def _build_plan_impl(self, job, profiles=None, *, stop_event=None, progress=None):
        job = config._clean_sync_job(job)
        if job is None:
            raise SyncError("同步配置无效")
        self._check_variant(job)
        if not job["pairs"]:
            raise SyncError("请先添加目录对")
        pmap = _profile_map(profiles)
        for _jp in (job.get("profiles") or ()):
            if isinstance(_jp, dict) and _jp.get("name"):
                pmap.setdefault(_jp["name"], _jp)
        t0 = time.time()
        items, pair_infos, dirs_to_create, baseline_gone = [], [], {}, {}
        dirs_to_delete = {}
        equal_legacy = _EqualRows()
        equal_stores = []
        with self._compare_guard() as (task_id, fin):
            for idx, pair in enumerate(job["pairs"]):
                if stop_event is not None and stop_event.is_set():
                    raise SyncCancelled("已停止")
                one = self._plan_pair(job, pair, idx, pmap, stop_event, progress,
                                      equal_rows=equal_legacy)
                _pover = {k: pair[k] for k in _PAIR_OVERRIDE_KEYS
                          if k in pair}
                _pjob = job
                if _pover:
                    _pjob = dict(job)
                    _pjob.update(_pover)
                self._normalize_backup_actions(_pjob, one["items"])
                items.extend(one["items"])
                if one.get("equal_store") is not None:
                    equal_stores.append(one["equal_store"])
                if one["dirs"]:
                    dirs_to_create[pair["id"]] = one["dirs"]
                if one.get("dirs_delete"):
                    dirs_to_delete[pair["id"]] = one["dirs_delete"]
                if one["gone"]:
                    baseline_gone[pair["id"]] = one["gone"]
                pair_infos.append(one["info"])
                fin["total_seen"] = len(items)
        equal_rows = (_EqualRowsCollection(equal_stores, equal_legacy)
                      if equal_stores or len(equal_legacy) else [])
        plan = SyncPlan(job_token(job), job, items, pair_infos, dirs_to_create,
                        baseline_gone, _now(), elapsed_s=round(time.time() - t0, 3),
                        dirs_to_delete=dirs_to_delete, equal_rows=equal_rows)
        self._log("对比完成：%d 项（%s）" % (
            len(items), ", ".join("%s=%d" % (R.CATEGORY_LABELS.get(k, k), v)
                                  for k, v in sorted(plan.counts.items()))))
        return plan

    @staticmethod
    def _normalize_backup_actions(job, items):
        """备份端独有/修改而源端已删：保留右端，不能生成一个源端已不存在的复制动作。"""
        if job.get("variant") != "backup":
            return
        for it in items:
            if (it.action == R.ACT_COPY_L2R and it.l_size is None
                    and it.r_size is not None):
                it.action = R.ACT_NONE
                if not it.reason:
                    it.reason = "备份端文件保留"

    def _plan_pair(self, job, pair, idx, pmap, stop_event, progress,
                   equal_rows=None):
        _over = {k: pair[k] for k in _PAIR_OVERRIDE_KEYS if k in pair}
        if _over:
            job = dict(job)
            job.update(_over)
        left = _make_endpoint(pair["left"], pmap, log=self._log,
                              timeout=self._ftp_timeout)
        right = _make_endpoint(pair["right"], pmap, log=self._log,
                               timeout=self._ftp_timeout)
        if job.get("vss"):
            for _ep in (left, right):
                if getattr(_ep, "kind", "") == "local":
                    _ep.vss_lazy = True
        if job.get("long_paths"):
            for _ep in (left, right):
                if getattr(_ep, "kind", "") == "local":
                    _ep.enable_long_path()
        try:
            left.validate()
            right.validate()
            follow = job.get("symlink_mode", "skip") == "follow"
            as_link = job.get("symlink_mode") == "as_link"
            vdir = config.expand_version_dir(
                job.get("version_dir", config.SYNC_VERSION_DIR))
            if hasattr(left, "follow_symlinks"):
                left.follow_symlinks = follow
            if hasattr(right, "follow_symlinks"):
                right.follow_symlinks = follow
            if hasattr(left, "as_link"):
                left.as_link = as_link
            if hasattr(right, "as_link"):
                right.as_link = as_link
            if hasattr(left, "version_dir"):
                left.version_dir = vdir
                left.version_skip = vdir.split("/")[0]
            if hasattr(right, "version_dir"):
                right.version_dir = vdir
                right.version_skip = vdir.split("/")[0]
            if (left.kind == "local" and right.kind == "local"
                    and sync_native is not None
                    and hasattr(sync_native, "scan_local")
                    and job.get("symlink_mode") != "as_link"):
                return self._plan_pair_local_stream(
                    job, pair, idx, left, right, stop_event, progress,
                    equal_rows=equal_rows)
            try:
                baseline = self._db.load_sync_state(pair["id"]) if self._db else {}
            except Exception as e:
                raise SyncError("读取同步基线失败：%s" % e) from e
            flt = R.build_filter(job, pair)

            def _lprog(d, _idx=idx):
                if progress is not None:
                    progress({"phase": "scan", "pair": _idx, "side": "left", **d})

            def _rprog(d, _idx=idx):
                if progress is not None:
                    progress({"phase": "scan", "pair": _idx, "side": "right", **d})

            scan_workers = max(1, min(int(job.get("threads") or 1) * 2, 8))
            lres = left.scan(flt, stop_event, _lprog, workers=scan_workers)
            rres = right.scan(flt, stop_event, _rprog, workers=scan_workers)
            if lres.errors or rres.errors:
                msg = _format_scan_errors(lres.errors, "左端") + \
                    _format_scan_errors(rres.errors, "右端")
                raise SyncError("扫描不完整，本次不生成计划（避免误删）：" + msg)
            self._log("对比 [%s] %s ↔ %s：左 %d 个文件 / 右 %d 个文件" % (
                pair["id"], left.describe(), right.describe(),
                len(lres.files), len(rres.files)))
            (pair_items, pair_dirs, gone, pair_dirs_del,
             pair_equal) = self._build_pair_items(
                job, pair, left, right, baseline, lres, rres, stop_event, progress,
                equal_rows=equal_rows)
            if job.get("variant") == "custom" and job.get("custom_use_changes"):
                self._apply_change_rules(job, pair_items, baseline)
            return {
                "items": pair_items, "dirs": pair_dirs, "gone": gone,
                "dirs_delete": pair_dirs_del,
                "equal_rows": pair_equal,
                "info": {
                    "pair_id": pair["id"],
                    "left": pair["left"], "right": pair["right"],
                    "files_left": len(lres.files), "files_right": len(rres.files),
                    "baseline_rows": len(baseline),
                    "dirs_to_create": len(pair_dirs),
                },
            }
        finally:
            left.close()
            right.close()

    def _plan_pair_local_stream(self, job, pair, idx, left, right,
                                stop_event, progress, equal_rows=None):
        """本地↔本地：先流式扫描到临时文件；小计划读回旧路径，大计划走 SQLite 流式分类。"""
        flt = R.build_filter(job, pair)
        follow = job.get("symlink_mode", "skip") == "follow"
        as_link = job.get("symlink_mode") == "as_link"
        vdir = config.expand_version_dir(
                job.get("version_dir", config.SYNC_VERSION_DIR))
        if hasattr(left, "follow_symlinks"):
            left.follow_symlinks = follow
        if hasattr(right, "follow_symlinks"):
            right.follow_symlinks = follow
        if hasattr(left, "as_link"):
            left.as_link = as_link
        if hasattr(right, "as_link"):
            right.as_link = as_link
        if hasattr(left, "version_dir"):
            left.version_dir = vdir
            left.version_skip = vdir.split("/")[0]
        if hasattr(right, "version_dir"):
            right.version_dir = vdir
            right.version_skip = vdir.split("/")[0]

        def _lprog(d, _idx=idx):
            if progress is not None:
                progress({"phase": "scan", "pair": _idx, "side": "left", **d})

        def _rprog(d, _idx=idx):
            if progress is not None:
                progress({"phase": "scan", "pair": _idx, "side": "right", **d})

        if (sync_native is not None
                and hasattr(sync_native, "merge_plan")
                and hasattr(sync_native, "sort_scan")
                and hasattr(sync_native, "nonempty_dirs")
                and not follow and not as_link and not job.get("vss")):
            return self._plan_pair_native_stream(
                job, pair, idx, left, right, flt, stop_event, progress)

        # 非 Windows / 没有原生扩展时的兜底：始终流式落二进制 + SQLite 流式分类。
        # 这里不再有“文件数/模式命中阈值就换另一条路”的分支。
        scan_workers = max(1, min(int(job.get("threads") or 1) * 2, 8))
        lscan = left.scan_stream_file(scan_workers, 0, progress=_lprog,
                                      stop_event=stop_event)
        try:
            rscan = right.scan_stream_file(scan_workers, 0, progress=_rprog,
                                           stop_event=stop_event)
        except Exception:
            try:
                os.remove(lscan["path"])
            except OSError:
                pass
            raise
        try:
            if lscan["errors"] or rscan["errors"]:
                msg = _format_scan_errors(lscan["errors"], "左端") + \
                    _format_scan_errors(rscan["errors"], "右端")
                raise SyncError("扫描不完整，本次不生成计划（避免误删）：" + msg)
            nleft = int(lscan.get("count") or 0)
            nright = int(rscan.get("count") or 0)
            self._log("对比 [%s] %s ↔ %s：左 %d 个文件 / 右 %d 个文件" % (
                pair["id"], left.describe(), right.describe(), nleft, nright))
            (pair_items, pair_dirs, gone, pair_dirs_del,
             baseline_rows) = self._build_pair_items_large(
                job, pair, left, right, lscan, rscan, flt, stop_event,
                _lprog, _rprog, progress=progress, equal_rows=equal_rows)
            return {
                "items": pair_items, "dirs": pair_dirs, "gone": gone,
                "dirs_delete": pair_dirs_del, "equal_rows": equal_rows,
                "info": {
                    "pair_id": pair["id"],
                    "left": pair["left"], "right": pair["right"],
                    "files_left": nleft, "files_right": nright,
                    "baseline_rows": baseline_rows,
                    "dirs_to_create": len(pair_dirs),
                },
            }
        finally:
            for s in (lscan, rscan):
                try:
                    os.remove(s["path"])
                except OSError:
                    pass

    @staticmethod
    def _mk_temp(prefix, suffix):
        # prefix 形如 ".sync_lsort_" → ".sync_lsort_p<pid>_"（PID 标记供启动清理判断归属）
        prefix = sync_tmp.pid_prefix(prefix[len(".sync_"):].rstrip("_"))
        fd, path = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=config.DATA_DIR)
        os.close(fd)
        # 只借 mkstemp 生成唯一名字；原生写出函数自己创建文件，Windows 下对已存在
        # 目标的 rename 不允许覆盖。
        try:
            os.remove(path)
        except OSError:
            pass
        return path

    def _native_plan_call(self, fn, stop_event, progress, idx, phase,
                          sort_slot=0, reset_cancel=True):
        """在后台线程跑一个会释放 GIL 的原生调用，当前线程轮询真实进度与取消。"""
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        if reset_cancel:
            sync_native.reset_cancel()
        box = {}

        def _status():
            if (phase == "sort" and hasattr(sync_native, "sort_status")):
                return sync_native.sort_status(int(sort_slot))
            return sync_native.plan_status()

        def _run():
            try:
                box["res"] = fn()
            except BaseException as exc:      # noqa: BLE001
                box["err"] = exc

        th = threading.Thread(target=_run, name="sync-native-" + phase, daemon=True)
        th.start()
        while th.is_alive():
            th.join(0.2)
            if not th.is_alive():
                break
            if stop_event is not None and stop_event.is_set():
                try:
                    sync_native.request_cancel(True)
                except Exception:
                    pass
            if progress is not None:
                try:
                    done, total, ph = _status()
                except Exception:
                    done = total = ph = 0
                progress({"phase": ("sort" if ph == 1 else
                                    ("baseline" if ph == 3 else "classify")),
                          "pair": idx, "files": int(done),
                          "total": int(total), "native_phase": int(ph),
                          "sort_slot": int(sort_slot)})
        if progress is not None:
            try:
                done, total, ph = _status()
            except Exception:
                done = total = ph = 0
            pname = phase if phase in ("sort", "classify", "baseline") else "classify"
            if ph == 1:
                pname = "sort"
            elif ph == 3:
                pname = "baseline"
            progress({"phase": pname, "pair": idx, "files": int(done),
                      "total": int(total), "native_phase": int(ph),
                      "sort_slot": int(sort_slot)})
        if "err" in box:
            err = box["err"]
            if "cancelled" in str(err).lower():
                raise SyncCancelled("已停止") from err
            raise SyncError("原生流式对比失败：%s" % err) from err
        return box.get("res")

    def _plan_pair_native_stream(self, job, pair, idx, left, right, flt,
                                 stop_event, progress):
        """本地/UNC 的统一流式对比：扫描 → 外部排序 → SQLite baseline 三路归并。"""
        paths = []
        keep = set()
        try:
            threads = max(1, int(job.get("threads") or 1))
            # 扫描并发沿用 threads*2（上限 8）。再往上加在 SMB 上会因目录列举争用
            # 反而变慢（本机回环 UNC 4→8 实测出现数倍退化）。
            l_scan_workers = max(1, min(threads * 2, 8))
            r_scan_workers = l_scan_workers

            def _lprog(d, _idx=idx):
                if progress is not None:
                    progress({"phase": "scan", "pair": _idx, "side": "left", **d})

            def _rprog(d, _idx=idx):
                if progress is not None:
                    progress({"phase": "scan", "pair": _idx, "side": "right", **d})

            # 仅“一侧本地、一侧网络”时并行扫描，让本地盘与网络盘重叠；
            # 两侧同为 UNC 时并行会让 SMB 目录列举争用（本机 4.4M 实测 18s→131s），
            # 因此保持串行。扫描计数用两个独立槽，互不覆盖。
            left_remote = bool(getattr(left, "fs_remote", False))
            right_remote = bool(getattr(right, "fs_remote", False))
            left_drive = os.path.splitdrive(left.root)[0].lower()
            right_drive = os.path.splitdrive(right.root)[0].lower()
            same_volume = bool(left_drive and left_drive == right_drive)
            # 只要不是“两侧同一卷”且不是“两侧都是 UNC”，就并行扫描。
            # 现场 Z: 可能是网络映射但 GetDriveType 报 FIXED；按卷不同仍应重叠。
            parallel_scan = bool(
                _PARALLEL_SCAN_MIXED and not (left_remote and right_remote)
                and not same_volume)
            sync_native.reset_cancel()
            if parallel_scan:
                boxes = {"left": {}, "right": {}}

                def _scan_worker(ep, workers, prog, slot, box):
                    try:
                        box["scan"] = ep.scan_stream_file(
                            workers, 0, progress=prog, stop_event=stop_event,
                            scan_slot=slot, reset_cancel=False)
                    except BaseException as exc:      # noqa: BLE001
                        box["err"] = exc
                        try:
                            sync_native.request_cancel(True)
                        except Exception:
                            pass

                th_l = threading.Thread(
                    target=_scan_worker,
                    args=(left, l_scan_workers, _lprog, 0, boxes["left"]),
                    name="sync-scan-left", daemon=True)
                th_r = threading.Thread(
                    target=_scan_worker,
                    args=(right, r_scan_workers, _rprog, 1, boxes["right"]),
                    name="sync-scan-right", daemon=True)
                th_l.start()
                th_r.start()
                while th_l.is_alive() or th_r.is_alive():
                    for th in (th_l, th_r):
                        th.join(0.05)
                    if stop_event is not None and stop_event.is_set():
                        try:
                            sync_native.request_cancel(True)
                        except Exception:
                            pass
                errs = [b.get("err") for b in boxes.values()
                        if b.get("err") is not None]
                if errs:
                    for b in boxes.values():
                        sc = b.get("scan")
                        if sc:
                            try:
                                os.remove(sc["path"])
                            except OSError:
                                pass
                    err = errs[0]
                    if isinstance(err, SyncCancelled) or "cancelled" in str(err).lower():
                        raise SyncCancelled("已停止") from err
                    raise err
                lscan = boxes["left"]["scan"]
                rscan = boxes["right"]["scan"]
            else:
                lscan = left.scan_stream_file(
                    l_scan_workers, 0, progress=_lprog, stop_event=stop_event,
                    scan_slot=0, reset_cancel=False)
                paths.append(lscan["path"])
                rscan = right.scan_stream_file(
                    r_scan_workers, 0, progress=_rprog, stop_event=stop_event,
                    scan_slot=1, reset_cancel=False)
                paths.append(rscan["path"])
            if parallel_scan:
                paths.extend([lscan["path"], rscan["path"]])
            lsort = self._mk_temp(".sync_lsort_", ".bin")
            paths.append(lsort)
            rsort = self._mk_temp(".sync_rsort_", ".bin")
            paths.append(rsort)
            if _PARALLEL_SORT:
                sync_native.reset_cancel()
                sboxes = {"left": {}, "right": {}}
                sort_state = {0: (0, 0), 1: (0, 0)}

                def _sort_prog(d):
                    slot = int(d.get("sort_slot", 0) or 0)
                    sort_state[slot] = (int(d.get("files", 0) or 0),
                                        int(d.get("total", 0) or 0))
                    if progress is not None:
                        progress({
                            "phase": "sort", "pair": idx,
                            "files": sum(v[0] for v in sort_state.values()),
                            "total": sum(v[1] for v in sort_state.values()),
                            "sort_slots": sort_state[0] + sort_state[1],
                        })

                def _sort_worker(scan, out, slot, box):
                    try:
                        self._native_plan_call(
                            lambda: sync_native.sort_scan(
                                scan["path"], out, 500000,
                                int(scan.get("count") or 0), sort_slot=slot),
                            stop_event, _sort_prog, idx, "sort",
                            sort_slot=slot, reset_cancel=False)
                    except BaseException as exc:      # noqa: BLE001
                        box["err"] = exc
                        try:
                            sync_native.request_cancel(True)
                        except Exception:
                            pass

                st_l = threading.Thread(
                    target=_sort_worker,
                    args=(lscan, lsort, 0, sboxes["left"]),
                    name="sync-sort-left", daemon=True)
                st_r = threading.Thread(
                    target=_sort_worker,
                    args=(rscan, rsort, 1, sboxes["right"]),
                    name="sync-sort-right", daemon=True)
                st_l.start()
                st_r.start()
                while st_l.is_alive() or st_r.is_alive():
                    for th in (st_l, st_r):
                        th.join(0.05)
                    if stop_event is not None and stop_event.is_set():
                        try:
                            sync_native.request_cancel(True)
                        except Exception:
                            pass
                serrs = [b.get("err") for b in sboxes.values()
                         if b.get("err") is not None]
                if serrs:
                    err = serrs[0]
                    if isinstance(err, SyncCancelled) or "cancelled" in str(err).lower():
                        raise SyncCancelled("已停止") from err
                    raise err
            else:
                self._native_plan_call(
                    lambda: sync_native.sort_scan(
                        lscan["path"], lsort, 500000,
                        int(lscan.get("count") or 0), sort_slot=0),
                    stop_event, progress, idx, "sort", sort_slot=0)
                self._native_plan_call(
                    lambda: sync_native.sort_scan(
                        rscan["path"], rsort, 500000,
                        int(rscan.get("count") or 0), sort_slot=1),
                    stop_event, progress, idx, "sort", sort_slot=1)
            if lscan["errors"] or rscan["errors"]:
                msg = _format_scan_errors(lscan["errors"], "左端") + \
                    _format_scan_errors(rscan["errors"], "右端")
                raise SyncError("扫描不完整，本次不生成计划（避免误删）：" + msg)
            nleft = int(lscan.get("count") or 0)
            nright = int(rscan.get("count") or 0)
            self._log("对比 [%s] %s ↔ %s：左 %d 个文件 / 右 %d 个文件" % (
                pair["id"], left.describe(), right.describe(), nleft, nright))

            diff_path = self._mk_temp(".sync_diff_", ".bin")
            diff_idx = self._mk_temp(".sync_diff_", ".idx")
            equal_path = self._mk_temp(".sync_equal_", ".bin")
            equal_idx = self._mk_temp(".sync_equal_", ".idx")
            gone_path = self._mk_temp(".sync_gone_", ".bin")
            gone_idx = self._mk_temp(".sync_gone_", ".idx")
            paths.extend([diff_path, diff_idx, equal_path, equal_idx,
                          gone_path, gone_idx])
            has_base = bool(self._db is not None
                            and self._db.has_sync_state(pair["id"]))
            db_path = str(getattr(self._db, "db_path", "") or "")
            acts = []
            for cat in _NATIVE_CATS:
                act = R.action_for(
                    job["variant"], cat, allow_delete=job["allow_delete"],
                    custom_rules=job.get("custom_rules"))
                acts.append(_NATIVE_ACTS.index(act))
            if flt:
                f_exts = sorted(flt.get("exts") or ())
                f_inc = list(flt.get("include") or ())
                f_exc = list(flt.get("exclude") or ())
                f_pinc = list(flt.get("pair_include") or ())
                f_pexc = list(flt.get("pair_exclude") or ())
                f_min_size = int(flt.get("min_size") or 0)
                f_max_size = int(flt.get("max_size") or 0)
                f_min_age = int(flt.get("min_age") or 0)
                f_max_age = int(flt.get("max_age") or 0)
                f_now = float(flt.get("now") or 0)
            else:
                f_exts, f_inc, f_exc, f_pinc, f_pexc = [], [], [], [], []
                f_min_size = f_max_size = f_min_age = f_max_age = 0
                f_now = 0.0
            res = self._native_plan_call(
                lambda: sync_native.merge_plan(
                    lsort, rsort, db_path, pair["id"], has_base,
                    diff_path, diff_idx, equal_path, equal_idx,
                    gone_path, gone_idx, acts, f_exts, f_inc, f_exc,
                    f_pinc, f_pexc,
                    f_min_size, f_max_size, f_min_age, f_max_age, f_now,
                    job["compare"], float(job["mtime_tolerance_s"]),
                    left.root, right.root, _sqlite_dll_path(), nleft, nright),
                stop_event, progress, idx, "classify")
            items, bases = _read_diff_bin(diff_path, pair["id"])
            _apply_case_collisions(items)
            # 差异项才补 file id；equal 行不为重命名检测逐文件 stat。
            if bases and job["variant"] in ("backup", "mirror", "two-way"):
                for it in items:
                    if (it.l_size is not None and it.l_file_id is None
                            and not getattr(left, "fs_remote", False)
                            and hasattr(left, "fill_file_id")):
                        e = Entry(it.rel, it.l_size, it.l_mtime,
                                  it.l_precision or "s")
                        left.fill_file_id(e)
                        it.l_file_id = e.file_id
                    if (it.r_size is not None and it.r_file_id is None
                            and not getattr(right, "fs_remote", False)
                            and hasattr(right, "fill_file_id")):
                        e = Entry(it.rel, it.r_size, it.r_mtime,
                                  it.r_precision or "s")
                        right.fill_file_id(e)
                        it.r_file_id = e.file_id
            gone = _read_gone_bin(gone_path)
            l_dirs = set(lscan.get("dirs") or ())
            r_dirs = set(rscan.get("dirs") or ())
            dirs_to_create = []
            if job["sync_empty_dirs"] and l_dirs and not (flt or {}).get("no_empty_dirs"):
                nonempty = set(sync_native.nonempty_dirs(lsort))
                dirs_to_create = sorted(
                    d for d in l_dirs if d not in nonempty and d not in r_dirs
                    and not R.dir_excluded(d, flt)
                    and R.dir_included(d, flt))
            dirs_to_delete = []
            if job["variant"] in ("mirror", "two-way") and job["allow_delete"]:
                dirs_to_delete = sorted(
                    (d for d in r_dirs if d not in l_dirs),
                    key=lambda d: d.count("/"), reverse=True)
            if bases:
                l_small, r_small = ScanResult(), ScanResult()
                for it in items:
                    if it.l_size is not None:
                        l_small.files[it.rel] = Entry(
                            it.rel, it.l_size, it.l_mtime, it.l_precision,
                            it.l_file_id)
                    if it.r_size is not None:
                        r_small.files[it.rel] = Entry(
                            it.rel, it.r_size, it.r_mtime, it.r_precision,
                            it.r_file_id)
                self._detect_renames(
                    job, left, right, bases, l_small, r_small, items,
                    job["mtime_tolerance_s"], stop_event)
            if job.get("variant") == "custom" and job.get("custom_use_changes"):
                self._apply_change_rules(job, items, bases)
            store = _BinaryEqualRows(
                equal_path, equal_idx, int(res.get("equal") or 0), pair["id"],
                dirty_count=int(res.get("equal_dirty") or 0),
                plain_insert=not has_base)
            keep.add(equal_path)
            keep.add(equal_idx)
            return {
                "items": items, "dirs": dirs_to_create, "gone": gone,
                "dirs_delete": dirs_to_delete, "equal_store": store,
                "info": {
                    "pair_id": pair["id"],
                    "left": pair["left"], "right": pair["right"],
                    "files_left": nleft, "files_right": nright,
                    "baseline_rows": int(res.get("baseline_rows") or 0),
                    "dirs_to_create": len(dirs_to_create),
                },
            }
        finally:
            for p in paths:
                if p in keep:
                    continue
                try:
                    os.remove(p)
                except OSError:
                    pass

    def _build_pair_items_large(self, job, pair, left, right, lscan, rscan,
                                flt, stop_event, lprog, rprog, progress=None,
                                equal_rows=None):
        """大计划流式分类：扫描二进制 → 临时 SQLite → 与基线 JOIN，逐行建 PlanItem/equal 行。"""
        mode = job["compare"]
        tol = job["mtime_tolerance_s"]
        variant = job["variant"]
        allow_delete = job["allow_delete"]
        equal_rows = [] if equal_rows is None else equal_rows
        fd, work_path = tempfile.mkstemp(prefix=sync_tmp.pid_prefix("large"),
                                         suffix=".sqlite", dir=config.DATA_DIR)
        os.close(fd)
        conn = sqlite3.connect(work_path)
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA temp_store=FILE")
        conn.execute("PRAGMA cache_size=-65536")
        items = []
        base_rows_for_item = {}
        try:
            conn.execute(
                "CREATE TABLE l (rel TEXT PRIMARY KEY, size INTEGER, "
                "mtime INTEGER, precision TEXT, file_id TEXT, cf TEXT) WITHOUT ROWID")
            conn.execute(
                "CREATE TABLE r (rel TEXT PRIMARY KEY, size INTEGER, "
                "mtime INTEGER, precision TEXT, file_id TEXT, cf TEXT) WITHOUT ROWID")
            for table, scan, prog in (("l", lscan, lprog), ("r", rscan, rprog)):
                rows = []
                inserted = 0
                total_bytes = 0
                for rel, size, mtime in _iter_scan_bin(scan["path"]):
                    if stop_event is not None and stop_event.is_set():
                        raise SyncCancelled("已停止")
                    if flt is not None and not R.passes_filter(rel, size, mtime, flt):
                        continue
                    rows.append((rel, size, mtime, "s", None, rel.casefold()))
                    total_bytes += int(size)
                    inserted += 1
                    if len(rows) >= 20000:
                        conn.executemany(
                            "INSERT INTO %s "
                            "(rel,size,mtime,precision,file_id,cf) "
                            "VALUES (?,?,?,?,?,?)" % table, rows)
                        rows = []
                    if prog is not None and inserted % 2000 == 0:
                        prog({"files": inserted, "bytes": total_bytes,
                              "dirs": len(scan.get("dirs") or ())})
                if rows:
                    conn.executemany(
                        "INSERT INTO %s "
                        "(rel,size,mtime,precision,file_id,cf) "
                        "VALUES (?,?,?,?,?,?)" % table, rows)
                conn.commit()
                if prog is not None:
                    prog({"files": inserted, "bytes": total_bytes,
                          "dirs": len(scan.get("dirs") or ())})
            has_base = False
            db_path = getattr(self._db, "db_path", None)
            if db_path and os.path.exists(db_path):
                try:
                    conn.execute("ATTACH DATABASE ? AS base", (db_path,))
                    conn.execute("SELECT 1 FROM base.sync_state LIMIT 1")
                    has_base = bool(conn.execute(
                        "SELECT 1 FROM base.sync_state WHERE pair_id=? LIMIT 1",
                        (pair["id"],)).fetchone())
                except sqlite3.Error:
                    has_base = False
            bfields = ("rel_path", "l_size", "l_mtime", "l_precision", "l_file_id",
                       "r_size", "r_mtime", "r_precision", "r_file_id",
                       "l_hash", "r_hash", "last_action")
            if has_base:
                bcols = ", ".join("b." + f for f in bfields)
                join = ("LEFT JOIN base.sync_state b ON b.pair_id=? "
                        "AND b.rel_path=u.rel ")
                params = (pair["id"],)
                bpart = ", " + bcols
            else:
                bcols = ""
                join = ""
                params = ()
                bpart = ""
            # 仅大小写不同的跨端同名文件：与内存版一致，双方标错误、不自动处理。
            case_errors = {}
            try:
                for lrel, rrel in conn.execute(
                        "SELECT l.rel, r.rel FROM l JOIN r ON l.cf=r.cf "
                        "AND l.rel<>r.rel WHERE NOT EXISTS "
                        "(SELECT 1 FROM r r2 WHERE r2.rel=l.rel)"):
                    reason = ("仅大小写不同（左 %s / 右 %s），"
                              "不自动处理" % (lrel, rrel))
                    case_errors[lrel] = reason
                    case_errors[rrel] = reason
            except sqlite3.Error:
                case_errors = {}
            sql = (
                "SELECT COALESCE(l.rel, r.rel), l.size, l.mtime, l.precision, l.file_id, "
                "r.size, r.mtime, r.precision, r.file_id" + bpart +
                " FROM l FULL OUTER JOIN r ON l.rel=r.rel " +
                join.replace("u.rel", "COALESCE(l.rel, r.rel)") +
                "ORDER BY COALESCE(l.rel, r.rel)")
            cur = conn.execute(sql, params)
            n = 0
            progress_total = max(int(lscan.get("count") or 0),
                                 int(rscan.get("count") or 0), 1)
            if progress is not None:
                progress({"phase": "classify", "pair": 0, "files": 0,
                          "total": progress_total})
            chunk = []
            use_native = (sync_native is not None
                          and mode in ("time_size", "size")
                          and variant in ("backup", "mirror", "update", "two-way"))

            def _flush_chunk(rows):
                nonlocal n
                if not rows:
                    return
                lmap, rmap, bmap, rels = {}, {}, {}, []
                for rel, le, re_, base_row in rows:
                    rels.append(rel)
                    if le is not None:
                        lmap[rel] = le
                    if re_ is not None:
                        rmap[rel] = re_
                    if base_row is not None:
                        bmap[rel] = base_row
                nat = None
                if use_native:
                    ltmp, rtmp = ScanResult(), ScanResult()
                    ltmp.files = lmap
                    rtmp.files = rmap
                    nat = self._native_classify(job, rels, ltmp, rtmp, bmap)
                for i, (rel, le, re_, base_row) in enumerate(rows):
                    left_side = le.side() if le is not None else None
                    right_side = re_.side() if re_ is not None else None
                    lhash = rhash = None
                    reason = ""
                    case_err = rel in case_errors
                    if case_err:
                        cat, action = R.CAT_ERROR, R.ACT_SKIP
                        reason = case_errors[rel]
                        dirty = True
                    elif nat is not None:
                        cat_id, act_id, dirty, needs_hash = nat[i]
                        cat = _NATIVE_CATS[cat_id]
                        action = _NATIVE_ACTS[act_id]
                        dirty = bool(dirty)
                        if needs_hash:
                            try:
                                lhash = left.hash_file(le)
                                rhash = right.hash_file(re_)
                                if lhash == rhash:
                                    cat, action = R.CAT_EQUAL, R.ACT_NONE
                            except Exception as e:      # noqa: BLE001
                                cat, action = R.CAT_ERROR, R.ACT_SKIP
                                reason = "计算哈希失败：%s" % e
                                lhash = rhash = None
                    elif mode == "content" and le is not None and re_ is not None:
                        try:
                            lhash = left.hash_file(le)
                            rhash = right.hash_file(re_)
                            content_equal = lhash == rhash
                            cat = R.classify(left_side, right_side, base_row,
                                             mode=mode, tolerance=tol,
                                             content_equal=content_equal)
                        except Exception as e:      # noqa: BLE001
                            cat, action = R.CAT_ERROR, R.ACT_SKIP
                            reason = "计算哈希失败：%s" % e
                            lhash = rhash = None
                            dirty = True
                        if reason == "":
                            action = R.action_for(
                                variant, cat, allow_delete=allow_delete,
                                custom_rules=job.get("custom_rules"))
                            dirty = _baseline_dirty(base_row, left_side,
                                                    right_side, tol)
                    else:
                        cat = R.classify(left_side, right_side, base_row,
                                         mode=mode, tolerance=tol)
                        if R.needs_hash_check(cat, left_side, right_side):
                            try:
                                lhash = left.hash_file(le)
                                rhash = right.hash_file(re_)
                                cat = R.hash_equal_refines(cat, lhash == rhash)
                            except Exception as e:      # noqa: BLE001
                                cat = R.CAT_ERROR
                                reason = "计算哈希失败：%s" % e
                                lhash = rhash = None
                        action = R.action_for(
                            variant, cat, allow_delete=allow_delete,
                            custom_rules=job.get("custom_rules"))
                        dirty = _baseline_dirty(base_row, left_side,
                                                right_side, tol)
                    if (cat == R.CAT_EQUAL and lhash is None and rhash is None
                            and not reason):
                        equal_rows.append((
                            pair["id"], rel,
                            le.size if le is not None else None,
                            le.mtime if le is not None else None,
                            le.precision if le is not None else None,
                            re_.size if re_ is not None else None,
                            re_.mtime if re_ is not None else None,
                            re_.precision if re_ is not None else None,
                            le.file_id if le is not None else None,
                            re_.file_id if re_ is not None else None,
                            bool(dirty)))
                    else:
                        # 差异项才补 file id（4.4M 相同项不做逐文件 stat）
                        if le is not None and le.file_id is None and \
                                not getattr(left, "fs_remote", False) and \
                                hasattr(left, "fill_file_id"):
                            try:
                                left.fill_file_id(le)
                            except Exception:
                                pass
                        if re_ is not None and re_.file_id is None and \
                                not getattr(right, "fs_remote", False) and \
                                hasattr(right, "fill_file_id"):
                            try:
                                right.fill_file_id(re_)
                            except Exception:
                                pass
                        items.append(PlanItem(
                            pair["id"], rel, cat, action, reason,
                            l_size=le.size if le is not None else None,
                            l_mtime=le.mtime if le is not None else None,
                            l_precision=le.precision if le is not None else None,
                            r_size=re_.size if re_ is not None else None,
                            r_mtime=re_.mtime if re_ is not None else None,
                            r_precision=re_.precision if re_ is not None else None,
                            l_file_id=le.file_id if le is not None else None,
                            r_file_id=re_.file_id if re_ is not None else None,
                            l_hash=lhash, r_hash=rhash, baseline_dirty=dirty))
                        if base_row is not None and not case_err:
                            base_rows_for_item[rel] = base_row
                    n += 1
                    if progress is not None and n % 1000 == 0:
                        progress({"phase": "classify", "pair": 0, "files": n,
                                  "total": progress_total})

            def _flush_chunk_raw(rows):
                nonlocal n
                if not rows:
                    return
                nat = (self._native_classify_raw(job, rows, has_base=has_base)
                       if use_native else None)
                raw_meta = []
                for rel, ls, lm, lp, lf, rs, rm, rp, rf, base_row in rows:
                    raw_meta.append((rel, ls, lm, lp, lf, rs, rm, rp, rf, base_row))
                for i, (rel, ls, lm, lp, lf, rs, rm, rp, rf, base_vals) in enumerate(raw_meta):
                    left_side = (ls, lm, lp) if ls is not None else None
                    right_side = (rs, rm, rp) if rs is not None else None
                    lhash = rhash = None
                    reason = ""
                    case_err = rel in case_errors
                    le = re_ = None
                    base_row = None
                    if case_err:
                        cat, action = R.CAT_ERROR, R.ACT_SKIP
                        reason = case_errors[rel]
                        dirty = True
                        le = Entry(rel, ls, lm, lp or "s", lf) if ls is not None else None
                        re_ = Entry(rel, rs, rm, rp or "s", rf) if rs is not None else None
                    elif nat is not None:
                        cat_id, act_id, dirty, needs_hash = nat[i]
                        cat = _NATIVE_CATS[cat_id]
                        action = _NATIVE_ACTS[act_id]
                        dirty = bool(dirty)
                        if needs_hash:
                            le = Entry(rel, ls, lm, lp or "s", lf) if ls is not None else None
                            re_ = Entry(rel, rs, rm, rp or "s", rf) if rs is not None else None
                            try:
                                lhash = left.hash_file(le)
                                rhash = right.hash_file(re_)
                                if lhash == rhash:
                                    cat, action = R.CAT_EQUAL, R.ACT_NONE
                            except Exception as e:      # noqa: BLE001
                                cat, action = R.CAT_ERROR, R.ACT_SKIP
                                reason = "计算哈希失败：%s" % e
                                lhash = rhash = None
                    else:
                        base_row = (dict(zip(bfields, base_vals, strict=True))
                                    if base_vals is not None
                                    and base_vals[0] is not None else None)
                        le = Entry(rel, ls, lm, lp or "s", lf) if ls is not None else None
                        re_ = Entry(rel, rs, rm, rp or "s", rf) if rs is not None else None
                        if mode == "content" and le is not None and re_ is not None:
                            try:
                                lhash = left.hash_file(le)
                                rhash = right.hash_file(re_)
                                content_equal = lhash == rhash
                                cat = R.classify(left_side, right_side, base_row,
                                                 mode=mode, tolerance=tol,
                                                 content_equal=content_equal)
                            except Exception as e:      # noqa: BLE001
                                cat, action = R.CAT_ERROR, R.ACT_SKIP
                                reason = "计算哈希失败：%s" % e
                                lhash = rhash = None
                                dirty = True
                            if not reason:
                                action = R.action_for(
                                    variant, cat, allow_delete=allow_delete,
                                    custom_rules=job.get("custom_rules"))
                                dirty = _baseline_dirty(base_row, left_side,
                                                        right_side, tol)
                        else:
                            cat = R.classify(left_side, right_side, base_row,
                                             mode=mode, tolerance=tol)
                            if R.needs_hash_check(cat, left_side, right_side):
                                try:
                                    lhash = left.hash_file(le)
                                    rhash = right.hash_file(re_)
                                    cat = R.hash_equal_refines(cat, lhash == rhash)
                                except Exception as e:      # noqa: BLE001
                                    cat = R.CAT_ERROR
                                    reason = "计算哈希失败：%s" % e
                                    lhash = rhash = None
                            action = R.action_for(
                                variant, cat, allow_delete=allow_delete,
                                custom_rules=job.get("custom_rules"))
                            dirty = _baseline_dirty(base_row, left_side,
                                                    right_side, tol)
                    if (nat is not None and cat == R.CAT_EQUAL
                            and lhash is None and rhash is None and not reason):
                        equal_rows.append((
                            pair["id"], rel, ls, lm, lp, rs, rm, rp, lf, rf,
                            bool(dirty)))
                    else:
                        if le is None and ls is not None:
                            le = Entry(rel, ls, lm, lp or "s", lf)
                        if re_ is None and rs is not None:
                            re_ = Entry(rel, rs, rm, rp or "s", rf)
                        if le is not None and le.file_id is None and \
                                not getattr(left, "fs_remote", False) and \
                                hasattr(left, "fill_file_id"):
                            try:
                                left.fill_file_id(le)
                            except Exception:
                                pass
                        if re_ is not None and re_.file_id is None and \
                                not getattr(right, "fs_remote", False) and \
                                hasattr(right, "fill_file_id"):
                            try:
                                right.fill_file_id(re_)
                            except Exception:
                                pass
                        items.append(PlanItem(
                            pair["id"], rel, cat, action, reason,
                            l_size=le.size if le is not None else None,
                            l_mtime=le.mtime if le is not None else None,
                            l_precision=le.precision if le is not None else None,
                            r_size=re_.size if re_ is not None else None,
                            r_mtime=re_.mtime if re_ is not None else None,
                            r_precision=re_.precision if re_ is not None else None,
                            l_file_id=le.file_id if le is not None else None,
                            r_file_id=re_.file_id if re_ is not None else None,
                            l_hash=lhash, r_hash=rhash, baseline_dirty=dirty))
                        if (base_vals is not None and base_vals[0] is not None
                                and not case_err
                                and base_row is None):
                            base_row = dict(zip(bfields, base_vals, strict=True))
                        if base_row is not None and not case_err:
                            base_rows_for_item[rel] = base_row
                    n += 1
                    if progress is not None and n % 1000 == 0:
                        progress({"phase": "classify", "pair": 0, "files": n,
                                  "total": progress_total})

            for row in cur:
                if stop_event is not None and stop_event.is_set():
                    raise SyncCancelled("已停止")
                rel = row[0]
                ls, lm, lp, lf = row[1], row[2], row[3], row[4]
                rs, rm, rp, rf = row[5], row[6], row[7], row[8]
                base_vals = row[9:] if has_base else None
                if base_vals is not None and base_vals[0] is not None:
                    if (ls is not None and base_vals[4]
                            and base_vals[1] == ls and base_vals[2] == lm):
                        lf = base_vals[4]
                    if (rs is not None and base_vals[8]
                            and base_vals[5] == rs and base_vals[6] == rm):
                        rf = base_vals[8]
                chunk.append((rel, ls, lm, lp, lf, rs, rm, rp, rf, base_vals))
                if len(chunk) >= 20000:
                    _flush_chunk_raw(chunk)
                    chunk = []
            _flush_chunk_raw(chunk)
            cur.close()
            # 目录创建/删除（与内存版同逻辑）
            l_dirs = set(lscan.get("dirs") or ())
            r_dirs = set(rscan.get("dirs") or ())
            dirs_to_create = []
            if job["sync_empty_dirs"] and not (flt or {}).get("no_empty_dirs"):
                ancestors = set()
                for (r,) in conn.execute("SELECT rel FROM l"):
                    parts = r.split("/")
                    for i in range(1, len(parts)):
                        ancestors.add("/".join(parts[:i]))
                for d in sorted(l_dirs):
                    if (d not in ancestors and d not in r_dirs
                            and not R.dir_excluded(d, flt)
                            and R.dir_included(d, flt)):
                        dirs_to_create.append(d)
            gone = []
            if has_base:
                gone = [r[0] for r in conn.execute(
                    "SELECT rel_path FROM base.sync_state b WHERE pair_id=? "
                    "AND NOT EXISTS (SELECT 1 FROM l WHERE l.rel=b.rel_path) "
                    "AND NOT EXISTS (SELECT 1 FROM r WHERE r.rel=b.rel_path) "
                    "ORDER BY rel_path", (pair["id"],))]
            dirs_to_delete = []
            if variant in ("mirror", "two-way") and allow_delete:
                dirs_to_delete = sorted((d for d in r_dirs if d not in l_dirs),
                                        key=lambda d: d.count("/"), reverse=True)
            # 重命名检测只针对差异项（15k 级），不扫 4.4M 全表
            if base_rows_for_item:
                l_small = ScanResult()
                r_small = ScanResult()
                for it in items:
                    if it.l_size is not None:
                        l_small.files[it.rel] = Entry(
                            it.rel, it.l_size, it.l_mtime, it.l_precision,
                            it.l_file_id)
                    if it.r_size is not None:
                        r_small.files[it.rel] = Entry(
                            it.rel, it.r_size, it.r_mtime, it.r_precision,
                            it.r_file_id)
                self._detect_renames(
                    job, left, right, base_rows_for_item, l_small, r_small,
                    items, tol, stop_event)
            baseline_rows = 0
            if has_base:
                row = conn.execute(
                    "SELECT COUNT(*) FROM base.sync_state WHERE pair_id=?",
                    (pair["id"],)).fetchone()
                baseline_rows = int(row[0] if row else 0)
            return items, dirs_to_create, gone, dirs_to_delete, baseline_rows
        finally:
            try:
                conn.close()
            except Exception:
                pass
            if work_path:
                try:
                    os.remove(work_path)
                except OSError:
                    pass

    def _check_variant(self, job):
        variant = job.get("variant")
        if variant not in R.SUPPORTED_VARIANTS:
            raise SyncError("同步模式「%s」尚未实现；当前支持 备份/镜像/更新/双向" % (
            config.SYNC_VARIANT_LABELS.get(variant, variant)))

    def _build_pair_items_mem(self, job, pair, left, right, lscan, rscan, flt,
                              stop_event, progress, equal_rows=None, baseline=None):
        """无 baseline 的 20～60 万级内存快路径：不建 ScanResult/Entry（equal 行不建对象）。"""
        mode = job["compare"]
        tol = job["mtime_tolerance_s"]
        variant = job["variant"]
        allow_delete = job["allow_delete"]
        equal_rows = [] if equal_rows is None else equal_rows
        lmap, rmap = {}, {}
        all_lower = True
        for rel, size, mtime in lscan.get("files") or ():
            if flt is None or R.passes_filter(rel, size, mtime, flt):
                lmap[rel] = (size, mtime)
                if all_lower and not rel.islower():
                    all_lower = False
        for rel, size, mtime in rscan.get("files") or ():
            if flt is None or R.passes_filter(rel, size, mtime, flt):
                rmap[rel] = (size, mtime)
                if all_lower and not rel.islower():
                    all_lower = False
        rels = sorted(set(lmap) | set(rmap))
        case_errors = {}
        if not all_lower:
            r_case = {}
            for rel in rmap:
                cf = rel.casefold()
                prev = r_case.get(cf)
                if prev is None:
                    r_case[cf] = rel
                elif isinstance(prev, str):
                    r_case[cf] = [prev, rel]
                else:
                    prev.append(rel)
            for rel in lmap:
                if rel in rmap:
                    continue
                val = r_case.get(rel.casefold())
                if val is None:
                    continue
                others = (val,) if isinstance(val, str) else val
                for other in others:
                    if other != rel:
                        reason = "仅大小写不同（左 %s / 右 %s），不自动处理" % (rel, other)
                        case_errors[rel] = reason
                        case_errors[other] = reason
        items = []
        n = len(rels)
        has_base = bool(baseline)
        mem_total = max(n, 1)
        for start in range(0, n, 20000):
            chunk = rels[start:start + 20000]
            rows = []
            cdata = []
            for rel in chunk:
                l = lmap.get(rel)  # noqa: E741
                r = rmap.get(rel)
                b = baseline.get(rel) if baseline else None
                bt = None
                if b is not None:
                    bt = (rel, b.get("l_size"), b.get("l_mtime"), b.get("l_precision"),
                          b.get("l_file_id"), b.get("r_size"), b.get("r_mtime"),
                          b.get("r_precision"), b.get("r_file_id"), b.get("l_hash"),
                          b.get("r_hash"), b.get("last_action"))
                cdata.append((rel, l, r, b))
                rows.append((rel,
                             l[0] if l else None, l[1] if l else None,
                             "s" if l else None, None,
                             r[0] if r else None, r[1] if r else None,
                             "s" if r else None, None, bt))
            nat = self._native_classify_raw(job, rows, has_base=has_base)
            for i, (rel, l, r, b) in enumerate(cdata):  # noqa: E741
                lhash = rhash = None
                reason = ""
                lhash_edge = False
                if rel in case_errors:
                    cat, action = R.CAT_ERROR, R.ACT_SKIP
                    reason = case_errors[rel]
                    dirty = True
                elif nat is not None:
                    cat_id, act_id, dirty, needs_hash = nat[i]
                    cat = _NATIVE_CATS[cat_id]
                    action = _NATIVE_ACTS[act_id]
                    dirty = bool(dirty)
                    if needs_hash:
                        le = Entry(rel, l[0], l[1], "s") if l else None
                        re_ = Entry(rel, r[0], r[1], "s") if r else None
                        try:
                            lhash = left.hash_file(le)
                            rhash = right.hash_file(re_)
                            if lhash == rhash:
                                cat, action = R.CAT_EQUAL, R.ACT_NONE
                        except Exception as e:      # noqa: BLE001
                            cat, action = R.CAT_ERROR, R.ACT_SKIP
                            reason = "计算哈希失败：%s" % e
                            lhash = rhash = None
                else:
                    left_side = (l[0], l[1], "s") if l else None
                    right_side = (r[0], r[1], "s") if r else None
                    le = Entry(rel, l[0], l[1], "s") if l else None
                    re_ = Entry(rel, r[0], r[1], "s") if r else None
                    content_equal = None
                    if mode == "content" and le is not None and re_ is not None:
                        try:
                            lhash = left.hash_file(le)
                            rhash = right.hash_file(re_)
                            content_equal = lhash == rhash
                        except Exception as e:      # noqa: BLE001
                            cat, action = R.CAT_ERROR, R.ACT_SKIP
                            reason = "计算哈希失败：%s" % e
                            lhash_edge = True
                    if not lhash_edge:
                        cat = R.classify(left_side, right_side, b, mode=mode,
                                         tolerance=tol, content_equal=content_equal)
                        if R.needs_hash_check(cat, left_side, right_side):
                            try:
                                lhash = left.hash_file(le)
                                rhash = right.hash_file(re_)
                                cat = R.hash_equal_refines(cat, lhash == rhash)
                            except Exception as e:      # noqa: BLE001
                                cat = R.CAT_ERROR
                                reason = "计算哈希失败：%s" % e
                                lhash = rhash = None
                        action = R.action_for(variant, cat, allow_delete=allow_delete,
                                              custom_rules=job.get("custom_rules"))
                    dirty = _baseline_dirty(b, left_side, right_side, tol)
                if cat == R.CAT_EQUAL and not reason:
                    equal_rows.append((
                        pair["id"], rel,
                        l[0] if l else None, l[1] if l else None,
                        "s" if l else None,
                        r[0] if r else None, r[1] if r else None,
                        "s" if r else None, None, None, bool(dirty)))
                else:
                    items.append(PlanItem(
                        pair["id"], rel, cat, action, reason,
                        l_size=l[0] if l else None,
                        l_mtime=l[1] if l else None,
                        l_precision="s" if l else None,
                        r_size=r[0] if r else None,
                        r_mtime=r[1] if r else None,
                        r_precision="s" if r else None,
                        l_file_id=None, r_file_id=None,
                        l_hash=lhash, r_hash=rhash, baseline_dirty=dirty))
                if progress is not None and (start + i + 1) % 1000 == 0:
                    progress({"phase": "classify", "pair": 0,
                              "files": start + i + 1, "total": mem_total})
        l_dirs = set(lscan.get("dirs") or ())
        r_dirs = set(rscan.get("dirs") or ())
        dirs_to_create = []
        if job["sync_empty_dirs"]:
            ancestors = set()
            for rel in lmap:
                parts = rel.split("/")
                for i in range(1, len(parts)):
                    ancestors.add("/".join(parts[:i]))
            for d in sorted(l_dirs):
                if d not in ancestors and d not in r_dirs:
                    dirs_to_create.append(d)
        dirs_to_delete = []
        if variant in ("mirror", "two-way") and allow_delete:
            dirs_to_delete = sorted((d for d in r_dirs if d not in l_dirs),
                                    key=lambda d: d.count("/"), reverse=True)
        return items, dirs_to_create, [], dirs_to_delete, equal_rows

    def _build_pair_items(self, job, pair, left, right, baseline, lres, rres,
                          stop_event, progress, equal_rows=None, fill_ids=True):
        mode = job["compare"]
        tol = job["mtime_tolerance_s"]
        variant = job["variant"]
        allow_delete = job["allow_delete"]
        # 本地端 file id 按需补：路径没变且侧边大小/mtime 与基线一致 → 复用基线里的 id，
        # 不调 os.stat；新增/改过的文件才 stat 一次（Windows DirEntry.stat 没有 st_ino）。
        if fill_ids:
            self._fill_side_file_ids(left, lres, baseline, "l")
            self._fill_side_file_ids(right, rres, baseline, "r")
        items = []
        equal_rows = [] if equal_rows is None else equal_rows
        rels = sorted(set(lres.files) | set(rres.files))

        # 仅大小写不同的跨端同名文件：Windows 本地端会撞在一起。双方都标错误、不执行。
        case_errors = {}
        r_case = {}
        for rel in rres.files:
            r_case.setdefault(rel.casefold(), []).append(rel)
        for rel in lres.files:
            if rel in rres.files:
                continue
            for other in r_case.get(rel.casefold(), ()):
                if other != rel:
                    reason = "仅大小写不同（左 %s / 右 %s），不自动处理" % (rel, other)
                    case_errors[rel] = reason
                    case_errors[other] = reason

        nat = self._native_classify(job, rels, lres, rres, baseline)
        for n, rel in enumerate(rels):
            if stop_event is not None and stop_event.is_set():
                raise SyncCancelled("已停止")
            le = lres.files.get(rel)
            re_ = rres.files.get(rel)
            lhash = rhash = None
            reason = ""
            if rel in case_errors:
                cat, action = R.CAT_ERROR, R.ACT_SKIP
                reason = case_errors[rel]
                base_row = None
                dirty = True
            elif nat is not None:
                cat_id, act_id, dirty, needs_hash = nat[n]
                cat = _NATIVE_CATS[cat_id]
                action = _NATIVE_ACTS[act_id]
                dirty = bool(dirty)
                lhash = rhash = None
                if needs_hash:
                    try:
                        lhash = left.hash_file(le)
                        rhash = right.hash_file(re_)
                        if lhash == rhash:
                            cat = R.CAT_EQUAL
                            action = R.ACT_NONE
                    except Exception as e:      # noqa: BLE001
                        cat, action = R.CAT_ERROR, R.ACT_SKIP
                        reason = "计算哈希失败：%s" % e
            else:
                base_row = baseline.get(rel)
                left_side = le.side() if le is not None else None
                right_side = re_.side() if re_ is not None else None
                content_equal = None
                if mode == "content" and le is not None and re_ is not None:
                    try:
                        lhash = left.hash_file(le)
                        rhash = right.hash_file(re_)
                        content_equal = lhash == rhash
                    except Exception as e:      # noqa: BLE001 —— 单个文件读失败只影响这一条
                        cat, action = R.CAT_ERROR, R.ACT_SKIP
                        reason = "计算哈希失败：%s" % e
                        items.append(PlanItem(
                            pair["id"], rel, cat, action, reason,
                            l_size=le.size if le else None,
                            l_mtime=le.mtime if le else None,
                            l_precision=le.precision if le else None,
                            r_size=re_.size if re_ else None,
                            r_mtime=re_.mtime if re_ else None,
                            r_precision=re_.precision if re_ else None,
                            l_file_id=le.file_id if le else None,
                            r_file_id=re_.file_id if re_ else None,
                            baseline_dirty=True))
                        continue
                cat = R.classify(left_side, right_side, base_row, mode=mode,
                                 tolerance=tol, content_equal=content_equal)
                if R.needs_hash_check(cat, left_side, right_side):
                    try:
                        lhash = left.hash_file(le)
                        rhash = right.hash_file(re_)
                        cat = R.hash_equal_refines(cat, lhash == rhash)
                    except Exception as e:      # noqa: BLE001
                        cat = R.CAT_ERROR
                        reason = "计算哈希失败：%s" % e
                action = R.action_for(variant, cat, allow_delete=allow_delete,
                                      custom_rules=job.get("custom_rules"))
                dirty = _baseline_dirty(base_row, left_side, right_side, tol)
            if (nat is not None and cat == R.CAT_EQUAL
                    and lhash is None and rhash is None and not reason):
                equal_rows.append((
                    pair["id"], rel,
                    le.size if le is not None else None,
                    le.mtime if le is not None else None,
                    le.precision if le is not None else None,
                    re_.size if re_ is not None else None,
                    re_.mtime if re_ is not None else None,
                    re_.precision if re_ is not None else None,
                    le.file_id if le is not None else None,
                    re_.file_id if re_ is not None else None,
                    bool(dirty)))
                if progress is not None and n and n % 1000 == 0:
                    progress({"phase": "classify", "pair": 0, "files": n})
                continue
            item = PlanItem(
                pair["id"], rel, cat, action, reason,
                l_size=le.size if le is not None else None,
                l_mtime=le.mtime if le is not None else None,
                l_precision=le.precision if le is not None else None,
                r_size=re_.size if re_ is not None else None,
                r_mtime=re_.mtime if re_ is not None else None,
                r_precision=re_.precision if re_ is not None else None,
                l_file_id=le.file_id if le is not None else None,
                r_file_id=re_.file_id if re_ is not None else None,
                l_hash=lhash, r_hash=rhash, baseline_dirty=dirty)
            items.append(item)
            if progress is not None and n and n % 1000 == 0:
                progress({"phase": "classify", "pair": 0, "files": n})
        # 源端的空目录（其下没有文件）→ 目标端缺的那些
        dirs_to_create = []
        pair_flt = R.build_filter(job, pair) or {}
        if (job["sync_empty_dirs"]
                and not pair_flt.get("no_empty_dirs")):
            ancestors = set()
            for rel in lres.files:
                parts = rel.split("/")
                for i in range(1, len(parts)):
                    ancestors.add("/".join(parts[:i]))
            for d in sorted(lres.dirs):
                if d in ancestors:
                    continue
                if (d not in rres.dirs and not R.dir_excluded(d, pair_flt)
                        and R.dir_included(d, pair_flt)):
                    dirs_to_create.append(d)
        gone = [rel for rel in baseline if rel not in lres.files and rel not in rres.files]
        dirs_to_delete = []
        if job["variant"] in ("mirror", "two-way") and job["allow_delete"]:
            dirs_to_delete = sorted(
                (d for d in rres.dirs if d not in lres.dirs),
                key=lambda d: d.count("/"), reverse=True)
        self._detect_renames(job, left, right, baseline, lres, rres, items, tol,
                             stop_event)
        return items, dirs_to_create, gone, dirs_to_delete, equal_rows

    @staticmethod
    def _native_classify(job, rels, lres, rres, baseline):
        """调 C++ 热路径；不可用/不支持的模式返回 None（调用方退回纯 Python）。"""
        if sync_native is None:
            return None
        mode = job.get("compare")
        variant = job.get("variant")
        if mode not in ("time_size", "size"):
            return None
        if variant not in ("backup", "mirror", "update", "two-way"):
            return None
        try:
            lent = [lres.files.get(r) for r in rels]
            rent = [rres.files.get(r) for r in rels]
            notime = _NATIVE_NO_TIME
            ns = -1
            l_size = [e.size if e is not None else ns for e in lent]
            l_time = [e.mtime if e is not None and e.mtime is not None else notime
                      for e in lent]
            l_prec = [_NATIVE_PREC.get(e.precision if e is not None else None, 0)
                      for e in lent]
            r_size = [e.size if e is not None else ns for e in rent]
            r_time = [e.mtime if e is not None and e.mtime is not None else notime
                      for e in rent]
            r_prec = [_NATIVE_PREC.get(e.precision if e is not None else None, 0)
                      for e in rent]
            brows = [baseline.get(r) for r in rels]
            b_has = [1 if b is not None else 0 for b in brows]
            b_l_size = [b.get("l_size") if b is not None
                        and b.get("l_size") is not None else ns for b in brows]
            b_l_time = [b.get("l_mtime") if b is not None
                        and b.get("l_mtime") is not None else notime for b in brows]
            b_l_prec = [_NATIVE_PREC.get(b.get("l_precision") if b is not None else None, 0)
                        for b in brows]
            b_r_size = [b.get("r_size") if b is not None
                        and b.get("r_size") is not None else ns for b in brows]
            b_r_time = [b.get("r_mtime") if b is not None
                        and b.get("r_mtime") is not None else notime for b in brows]
            b_r_prec = [_NATIVE_PREC.get(b.get("r_precision") if b is not None else None, 0)
                        for b in brows]
            return sync_native.classify_batch(
                l_size, l_time, l_prec, r_size, r_time, r_prec,
                b_has, b_l_size, b_l_time, b_l_prec, b_r_size, b_r_time,
                b_r_prec, variant, mode, float(job.get("mtime_tolerance_s", 2)),
                bool(job.get("allow_delete")))
        except Exception:
            return None

    @staticmethod
    def _native_classify_raw(job, rows, has_base=True):
        """大路径：直接用原始行 (rel,l_size,l_mtime,l_prec,l_fid,r_...,base) 调 C++，
        避免为 4.4M 个 equal 行先创建 Entry 对象。"""
        if sync_native is None:
            return None
        mode = job.get("compare")
        variant = job.get("variant")
        if mode not in ("time_size", "size"):
            return None
        if variant not in ("backup", "mirror", "update", "two-way"):
            return None
        ns = -1
        notime = _NATIVE_NO_TIME
        l_size, l_time, l_prec = [], [], []
        r_size, r_time, r_prec = [], [], []
        if not has_base:
            b_has = b_ls = b_lt = b_lp = b_rs = b_rt = b_rp = []
        else:
            b_has, b_ls, b_lt, b_lp, b_rs, b_rt, b_rp = [], [], [], [], [], [], []
        for row in rows:
            ls, lm, lp = row[1], row[2], row[3]
            rs, rm, rp = row[5], row[6], row[7]
            l_size.append(ls if ls is not None else ns)
            l_time.append(lm if ls is not None and lm is not None else notime)
            l_prec.append(_NATIVE_PREC.get(lp if ls is not None else None, 0))
            r_size.append(rs if rs is not None else ns)
            r_time.append(rm if rs is not None and rm is not None else notime)
            r_prec.append(_NATIVE_PREC.get(rp if rs is not None else None, 0))
            if has_base:
                b = row[9]
                has_b = b is not None and b[0] is not None
                b_has.append(1 if has_b else 0)
                b_ls.append(b[1] if has_b and b[1] is not None else ns)
                b_lt.append(b[2] if has_b and b[2] is not None else notime)
                b_lp.append(_NATIVE_PREC.get(b[3] if has_b else None, 0))
                b_rs.append(b[5] if has_b and b[5] is not None else ns)
                b_rt.append(b[6] if has_b and b[6] is not None else notime)
                b_rp.append(_NATIVE_PREC.get(b[7] if has_b else None, 0))
        try:
            return sync_native.classify_batch(
                l_size, l_time, l_prec, r_size, r_time, r_prec,
                b_has, b_ls, b_lt, b_lp, b_rs, b_rt, b_rp,
                variant, mode, float(job.get("mtime_tolerance_s", 2)),
                bool(job.get("allow_delete")))
        except Exception:
            return None

    @staticmethod
    def _fill_side_file_ids(ep, res, baseline, side):
        if getattr(ep, "kind", "") != "local" or getattr(ep, "fs_remote", False):
            return
        for rel, e in res.files.items():
            row = baseline.get(rel)
            bid = row.get(side + "_file_id") if row else None
            if (bid and row.get(side + "_size") == e.size
                    and row.get(side + "_mtime") == e.mtime):
                e.file_id = bid
            elif hasattr(ep, "fill_file_id"):
                ep.fill_file_id(e)

    def _detect_renames(self, job, left, right, baseline, lres, rres, items, tol,
                        stop_event):
        """内容哈希重命名检测（不依赖 file id，本地 / FTP / SFTP 都可用）。

        什么时候认：某一端旧路径不见了、出现一个「大小与 mtime 和基线一致」的新路径，
        另一端旧路径还在且没变、新路径不存在，并且新旧两份的 SHA-256 相同 → 认为改名。
        左端改名 → 右端跟随（backup/mirror/two-way）；右端改名 → 左端跟随（只 two-way）。
        update 不做 —— 它的语义是「只增不删」，把右端旧名改走会违背它。
        任何一项不满足就原样不动 → 退回原来的复制/删除行为。
        """
        variant = job["variant"]
        if variant not in ("backup", "mirror", "two-way") or not baseline:
            return
        if stop_event is not None and stop_event.is_set():
            return
        by_rel = {it.rel: it for it in items}
        drop, used_new = set(), set()

        def _match_new(entries, base_size, base_mtime, base_file_id=None):
            if base_file_id:
                for rel, e in sorted(entries.items()):
                    if rel in baseline or rel in used_new:
                        continue
                    if e.file_id and e.file_id == base_file_id:
                        return rel, e
            for rel, e in sorted(entries.items()):
                if rel in baseline or rel in used_new:
                    continue
                same_time = (e.size == base_size and e.mtime == base_mtime)
                if same_time:
                    return rel, e
            return None, None

        # 左端改名 → 右端跟随
        for old_rel in sorted(baseline):
            row = baseline[old_rel]
            if row.get("l_size") is None or old_rel in lres.files:
                continue
            if row.get("r_size") is None:
                continue
            r_old = rres.files.get(old_rel)
            if r_old is None:
                continue
            if not R.side_unchanged(r_old.side(), row.get("r_size"),
                                    row.get("r_mtime"), row.get("r_precision"), tol):
                continue
            new_rel, l_new = _match_new(lres.files, row.get("l_size"),
                                        row.get("l_mtime"), row.get("l_file_id"))
            if new_rel is None or new_rel in rres.files:
                continue
            by_id = bool(row.get("l_file_id") and l_new.file_id
                         and l_new.file_id == row.get("l_file_id"))
            if not by_id and not self._same_content(left, right, l_new, r_old):
                continue
            old_item, new_item = by_rel.get(old_rel), by_rel.get(new_rel)
            if old_item is None or new_item is None:
                continue
            old_item.action = R.ACT_RENAME_R
            old_item.new_rel = new_rel
            old_item.new_side = l_new.side()
            old_item.reason = "检测到左端重命名（%s）" % (
                "file ID" if by_id else "内容一致")
            drop.add(new_rel)
            used_new.add(new_rel)

        # 右端改名 → 左端跟随（只双向）
        if variant == "two-way":
            for old_rel in sorted(baseline):
                row = baseline[old_rel]
                if row.get("r_size") is None or old_rel in rres.files:
                    continue
                if row.get("l_size") is None:
                    continue
                l_old = lres.files.get(old_rel)
                if l_old is None:
                    continue
                if not R.side_unchanged(l_old.side(), row.get("l_size"),
                                        row.get("l_mtime"), row.get("l_precision"), tol):
                    continue
                new_rel, r_new = _match_new(rres.files, row.get("r_size"),
                                            row.get("r_mtime"), row.get("r_file_id"))
                if new_rel is None or new_rel in lres.files:
                    continue
                by_id = bool(row.get("r_file_id") and r_new.file_id
                             and r_new.file_id == row.get("r_file_id"))
                if not by_id and not self._same_content(left, right, l_old, r_new):
                    continue
                old_item, new_item = by_rel.get(old_rel), by_rel.get(new_rel)
                if old_item is None or new_item is None:
                    continue
                old_item.action = R.ACT_RENAME_L
                old_item.new_rel = new_rel
                old_item.new_side = r_new.side()
                old_item.reason = "检测到右端重命名（%s）" % (
                    "file ID" if by_id else "内容一致")
                drop.add(new_rel)
                used_new.add(new_rel)
        if drop:
            items[:] = [it for it in items if it.rel not in drop]

    @staticmethod
    def _same_content(left, right, l_entry, r_entry):
        """两端文件内容是否一致（SHA-256）；读不到/算不了就当不一致（退回 copy/delete）。"""
        try:
            return left.hash_file(l_entry) == right.hash_file(r_entry)
        except Exception:
            return False

    def _verify_pair(self, job, left, right, l_rel, r_rel):
        """FFS VerifyCopiedFiles：复制后对源/目标做二进制（SHA-256）比较。"""
        if not job.get("verify_copied_files"):
            return
        l_now = left.stat(l_rel)
        r_now = right.stat(r_rel)
        if l_now is None or r_now is None:
            raise SyncError("复制后二进制校验失败（文件缺失）：%s" % r_rel)
        try:
            lh = left.hash_file(l_now)
            rh = right.hash_file(r_now)
        except Exception as e:                  # noqa: BLE001
            raise SyncError("复制后二进制校验无法读取：%s（%s）" % (r_rel, e)) from e
        if lh != rh:
            raise SyncError("复制后二进制校验失败（内容不一致）：%s" % r_rel)

    def _verify_copied(self, job, left, right, rel):
        self._verify_pair(job, left, right, rel, rel)

    def _fill_equal_file_ids(self, plan, endpoints, writer, stop_event=None):
        """detect_moves：给基线中的相同行补 file ID（只补本机本地端点，非 UNC）。"""
        rows = getattr(plan, "_equal_rows", None)
        if not rows:
            return 0
        filled = 0
        for n, t in enumerate(rows, 1):
            if stop_event is not None and stop_event.is_set():
                break
            (pid, rel, ls, lm, lp, rs, rm, rp, lf, rf, _dirty) = t
            if lf is not None and rf is not None:
                continue
            eps = endpoints.get(pid)
            if eps is None:
                continue
            left, right = eps
            changed = False
            if (lf is None and ls is not None
                    and hasattr(left, "fill_file_id")
                    and not getattr(left, "fs_remote", False)):
                e = Entry(rel, ls, lm, lp or "s")
                left.fill_file_id(e)
                lf = e.file_id
                changed = changed or lf is not None
            if (rf is None and rs is not None
                    and hasattr(right, "fill_file_id")
                    and not getattr(right, "fs_remote", False)):
                e = Entry(rel, rs, rm, rp or "s")
                right.fill_file_id(e)
                rf = e.file_id
                changed = changed or rf is not None
            if changed:
                writer.upsert(pid, _row_from_equal(
                    (pid, rel, ls, lm, lp, rs, rm, rp, lf, rf, True)))
                filled += 1
            if n % 5000 == 0:
                writer.flush()
        return filled

    def _apply_change_rules(self, job, items, baseline):
        """custom_use_changes：按基线把每项归到 left/right create/update/delete 桶。

        现有 5 桶 custom_rules 继续使用：left_only=左新建/右删除，right_only=右新建/左删除，
        left_newer=左更新，right_newer=右更新，conflict=两端都变或两端都新建。
        """
        if job.get("variant") != "custom" or not job.get("custom_use_changes"):
            return
        tol = job["mtime_tolerance_s"]
        rules = job.get("custom_rules") or {}
        for it in items:
            if it.action in (R.ACT_RENAME_R, R.ACT_RENAME_L, R.ACT_COPY_DATED,
                             R.ACT_KEEP_BOTH):
                continue
            base = (baseline or {}).get(it.rel)

            def state(old, now, b_size, b_mtime, b_prec, size, mtime, prec):
                if not old and now:
                    return "created"
                if old and not now:
                    return "deleted"
                if old and now:
                    if b_size is None or R.side_unchanged(
                            (size, mtime, prec or "s"), b_size, b_mtime,
                            b_prec or "s", tol):
                        return "unchanged"
                    return "updated"
                return "absent"

            lc = state(bool(base and base.get("l_size") is not None),
                       it.l_size is not None,
                       base.get("l_size") if base else None,
                       base.get("l_mtime") if base else None,
                       base.get("l_precision") if base else None,
                       it.l_size, it.l_mtime, it.l_precision)
            rc = state(bool(base and base.get("r_size") is not None),
                       it.r_size is not None,
                       base.get("r_size") if base else None,
                       base.get("r_mtime") if base else None,
                       base.get("r_precision") if base else None,
                       it.r_size, it.r_mtime, it.r_precision)
            if it.l_size is not None and it.r_size is not None:
                lch = lc in ("created", "updated")
                rch = rc in ("created", "updated")
                if lch and rch:
                    bucket = "conflict"
                elif lch:
                    bucket = "left_only" if lc == "created" else "left_newer"
                elif rch:
                    bucket = "right_only" if rc == "created" else "right_newer"
                else:
                    bucket = "conflict"
            elif it.l_size is not None:
                bucket = "left_only"
            elif it.r_size is not None:
                bucket = "right_only"
            else:
                bucket = None
            act = R.ACT_NONE
            if bucket:
                act = rules.get(bucket, R.ACT_NONE)
                if act not in config.SYNC_CUSTOM_ACTIONS:
                    act = R.ACT_NONE
                if (act in (R.ACT_DELETE_L, R.ACT_DELETE_R)
                        and not job.get("allow_delete")):
                    act = R.ACT_NONE
            it.action = act
            it.reason = "按数据库变化检测：%s" % (bucket or "gone")

    def _tune_copy_workers(self, eligible, default_workers, network, tol, stop_event):
        """在真实链路上用小样本测 4 个并发档位，选实测吞吐最高的一个。

        只读源文件、写目标根下以 SYNC_TMP_TAG 开头的临时探测目录（扫描会跳过），
        探测后逐文件删除、逐空目录移除，不进入计划/基线。样本不足 1MB 时直接用默认值。
        """
        if (sync_native is None or not eligible
                or not hasattr(sync_native, "copy_local_batch")):
            return default_workers
        groups = {}
        for c in eligible:
            it, _dst_side, _src_ep, dst_ep, ss, sm, _ow, _ds, _dm = c
            if ss is None or sm is None:
                continue
            groups.setdefault(dst_ep.root, []).append(c)
        if not groups:
            return default_workers
        # 选文件最多的目标根做探测，避免多目录对时混测不同服务器。
        root, items = max(groups.items(), key=lambda kv: len(kv[1]))
        sample, total = [], 0
        step = max(1, len(items) // 32)
        for c in items[::step]:
            size = int(c[4] or 0)
            if size <= 0 or size > 8 * 1024 * 1024:
                continue
            if len(sample) >= 32 or total + size > 16 * 1024 * 1024:
                break
            sample.append(c)
            total += size
        if len(sample) < 8 or total < 8 * 1024 * 1024:
            return default_workers
        # 先顺序读一遍样本，避免第一个候选因源文件冷缓存被低估。
        for c in sample:
            try:
                with open(c[2].read_path(c[0].rel), "rb", buffering=1 << 20) as f:
                    while f.read(1 << 20):
                        pass
            except OSError:
                pass
        candidates = (8, 16, 24, 32) if network else (4, 8, 16)
        best, best_rate = default_workers, 0.0
        for cand in candidates:
            if stop_event is not None and stop_event.is_set():
                raise SyncCancelled("已停止")
            probe_name = config.SYNC_TMP_TAG + "probe_" + uuid.uuid4().hex
            probe_root = os.path.join(root, probe_name)
            probe_ep = LocalEndpoint({"kind": "local", "path": probe_root})
            tasks, files, rel_dirs = [], [], set()
            for c in sample:
                it, _ds, src_ep, dst_ep, ss, sm, _ow, _dsz, _dm = c
                rel_probe = probe_name + "/" + it.rel
                src = src_ep.read_path(it.rel)
                dst = dst_ep.child_path(rel_probe)
                tasks.append((src, dst, probe_root, it.rel, int(ss), int(sm),
                              False, -1, 0, float(tol)))
                files.append(dst)
                d = os.path.dirname(dst)
                while d and len(d) > len(probe_root):
                    rel_dirs.add(os.path.relpath(d, probe_root).replace("\\", "/"))
                    d = os.path.dirname(d)
            try:
                sync_native.reset_cancel()
                t0 = time.perf_counter()
                res = sync_native.copy_local_batch(
                    tasks, int(cand), config.SYNC_TMP_TAG, "probe")
                dt = max(0.001, time.perf_counter() - t0)
                ok_bytes = sum(int(r[1] or 0) for r in res if r[0] == 0)
                if ok_bytes:
                    rate = ok_bytes / 1048576.0 / dt
                    self._log("复制探测：%d worker %.1f MB/s" % (cand, rate))
                    if rate > best_rate:
                        best, best_rate = cand, rate
            except Exception as e:              # noqa: BLE001
                self._log("复制探测失败（%d worker）：%s" % (cand, e))
            finally:
                for p in files:
                    try:
                        os.remove(p)
                    except OSError:
                        pass
                for rel in sorted(rel_dirs, key=lambda s: s.count("/"), reverse=True):
                    probe_ep.rmdir_rel(rel)
                probe_ep.rmdir_rel("")
            if stop_event is not None and stop_event.is_set():
                raise SyncCancelled("已停止")
        if best_rate > 0:
            self._log("复制探测选择：%d worker（%.1f MB/s）" % (best, best_rate))
            return best
        return default_workers

    # ---------- 执行 ----------

    def execute(self, job, plan, profiles=None, *, stop_event=None, progress=None):
        cleaned = config._clean_sync_job(job)
        prev = (_set_process_priority(0x4000)
                if cleaned and cleaned.get("background_priority") else None)
        try:
            return self._execute_impl(job, plan, profiles, stop_event=stop_event,
                                      progress=progress)
        finally:
            if prev is not None:
                _set_process_priority(prev)

    def _execute_impl(self, job, plan, profiles=None, *, stop_event=None, progress=None):
        job = config._clean_sync_job(job)
        if job is None:
            raise SyncError("同步配置无效")
        self._check_variant(job)
        if plan is None:
            raise SyncError("还没有对比结果")
        pair_overrides = any(
            any(k in p for k in _PAIR_OVERRIDE_KEYS)
            for p in job["pairs"])
        if plan.job_token != job_token(job):
            raise SyncError("设置已变化，请重新对比后再开始同步")
        pmap = _profile_map(profiles)
        for _jp in (job.get("profiles") or ()):
            if isinstance(_jp, dict) and _jp.get("name"):
                pmap.setdefault(_jp["name"], _jp)
        result = RunResult(total=plan.total())
        result.started_at = _now()
        pending_items = [it for it in plan.real_items
                         if it.status in ("pending", "failed")]
        resuming = bool(plan.equal_baseline_done or any(
            it.status in ("done", "skipped") for it in plan.real_items))
        result.bytes_total = sum(
            (it.l_size or 0) for it in pending_items if it.action == R.ACT_COPY_L2R)
        result.bytes_total += sum(
            (it.l_size or 0) for it in pending_items
            if it.action == R.ACT_COPY_DATED)
        result.bytes_total += sum(
            (it.r_size or 0) for it in pending_items if it.action == R.ACT_COPY_R2L)
        result.bytes_total += sum(
            (it.l_size or 0) + (it.r_size or 0)
            for it in pending_items if it.action == R.ACT_KEEP_BOTH)

        with self._task_lock(job) as (task_id, fin):
            fin["total_seen"] = plan.total()
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-%d" % task_id
            writer = _BaselineBatch(self._db, batch_size=_SYNC_BASELINE_BATCH)
            pairs = {p["id"]: p for p in job["pairs"]}
            endpoints = {}
            for p in job["pairs"]:
                endpoints[p["id"]] = (
                    _make_endpoint(p["left"], pmap, log=self._log,
                                   timeout=self._ftp_timeout),
                    _make_endpoint(p["right"], pmap, log=self._log,
                                   timeout=self._ftp_timeout))
            vdir = config.expand_version_dir(
                job.get("version_dir", config.SYNC_VERSION_DIR))
            for _left_ep, _right_ep in endpoints.values():
                if hasattr(_left_ep, "version_dir"):
                    _left_ep.version_dir = vdir
                    _left_ep.version_skip = vdir.split("/")[0]
                if hasattr(_right_ep, "version_dir"):
                    _right_ep.version_dir = vdir
                    _right_ep.version_skip = vdir.split("/")[0]
                if hasattr(_left_ep, "as_link"):
                    _left_ep.as_link = job.get("symlink_mode") == "as_link"
                if hasattr(_right_ep, "as_link"):
                    _right_ep.as_link = job.get("symlink_mode") == "as_link"
                if job.get("long_paths"):
                    if hasattr(_left_ep, "enable_long_path"):
                        _left_ep.enable_long_path()
                    if hasattr(_right_ep, "enable_long_path"):
                        _right_ep.enable_long_path()
            for _p in job["pairs"]:
                if _p.get("version_dir"):
                    _vd = config.expand_version_dir(_p["version_dir"])
                    for _ep in endpoints.get(_p["id"], ()):
                        if hasattr(_ep, "version_dir"):
                            _ep.version_dir = _vd
                            _ep.version_skip = _vd.split("/")[0]
            stopped = False
            lock_handles = []
            vss_shadows = []
            try:
                if job.get("vss"):
                    vss_shadows = _attach_vss_shadows(endpoints, self._log)
                if job.get("lock_directories"):
                    lock_handles = _acquire_local_locks(endpoints)
                if resuming:
                    self._log("继续同步：跳过已完成项，只处理剩余 %d 项" % len(pending_items))
                # 基线里「两端都没了」的行：直接清掉
                for pair_id, rels in plan.baseline_gone.items():
                    for rel in rels:
                        writer.delete(pair_id, rel)

                # 无动作 / 相同 / 跳过：标状态；相同但基线脏的刷新基线
                work = []
                for it in plan.real_items:
                    if it.status in ("done", "skipped"):
                        continue
                    if it.status == "failed":
                        it.status = "pending"
                        it.error = None
                    if it.action in (R.ACT_COPY_L2R, R.ACT_COPY_R2L,
                                     R.ACT_COPY_DATED,
                                     R.ACT_DELETE_L, R.ACT_DELETE_R,
                                     R.ACT_KEEP_BOTH, R.ACT_RENAME_R,
                                     R.ACT_RENAME_L):
                        work.append(it)
                        continue
                    it.status = "skipped"
                    result.skipped += 1
                    if it.category == R.CAT_EQUAL and it.baseline_dirty:
                        writer.upsert(it.pair_id, _row_from_item(it, "equal"))
                if plan._equal_rows and not plan.equal_baseline_done:
                    result.skipped += len(plan._equal_rows)
                    native_stores = getattr(plan._equal_rows, "native_stores", None)
                    legacy = (getattr(plan._equal_rows, "_legacy", None)
                              if native_stores is not None else plan._equal_rows)
                    if native_stores:
                        writer.flush()
                        now_text = config._now_text()
                        for store in native_stores:
                            if not store.dirty_count:
                                continue
                            if stop_event is not None and stop_event.is_set():
                                stopped = True
                                break
                            if (sync_native is not None
                                    and hasattr(sync_native, "write_equal_baseline")):
                                try:
                                    self._native_plan_call(
                                        lambda s=store: sync_native.write_equal_baseline(
                                            self._db.db_path, s.pair_id, s.path,
                                            now_text, _sqlite_dll_path(), len(s),
                                            bool(getattr(s, "plain_insert", False))),
                                        stop_event, progress, 0, "baseline")
                                except SyncCancelled:
                                    stopped = True
                                    break
                                store.dirty_count = 0
                            else:
                                for t in store.iter_dirty():
                                    writer.upsert(t[0], _row_from_equal(t))
                                store.dirty_count = 0
                    if legacy:
                        if (len(legacy) > _EQUAL_BASELINE_BULK
                                and hasattr(self._db, "upsert_sync_equal_rows")):
                            writer.flush()
                            drows = (legacy.iter_dirty()
                                     if hasattr(legacy, "iter_dirty")
                                     else (t for t in legacy if t[10]))
                            self._db.upsert_sync_equal_rows(drows)
                        else:
                            for t in legacy:
                                if t[10]:
                                    writer.upsert(t[0], _row_from_equal(t))
                    if not stopped:
                        plan.equal_baseline_done = True
                        if job.get("detect_moves"):
                            try:
                                filled = self._fill_equal_file_ids(
                                    plan, endpoints, writer, stop_event)
                                if filled:
                                    self._log("已为 %d 条相同基线补充 file ID（移动检测）"
                                              % filled)
                            except Exception as e:      # noqa: BLE001
                                self._log("补充基线 file ID 失败（不影响本次同步）：%s" % e)

                # 先写入类（复制），后删除类 —— 少一个「删了还没补」的窗口
                ordered = [it for it in work
                           if it.action in (R.ACT_COPY_L2R, R.ACT_COPY_R2L,
                                            R.ACT_COPY_DATED)]
                ordered += [it for it in work if it.action == R.ACT_KEEP_BOTH]
                ordered += [it for it in work if it.action in (R.ACT_RENAME_R, R.ACT_RENAME_L)]
                ordered += [it for it in work if it.action in (R.ACT_DELETE_L, R.ACT_DELETE_R)]
                done_n = 0
                manual_n = sum(1 for it in plan.real_items
                               if it.action == R.ACT_MANUAL)
                if manual_n:
                    self._log("有 %d 条冲突还没有处理，本次会跳过它们" % manual_n)

                def _report(it):
                    if progress is not None:
                        progress({
                            "phase": "run", "done": done_n, "total": len(ordered),
                            "copied": result.copied, "deleted": result.deleted,
                            "failed": result.failed, "skipped": result.skipped,
                            "bytes_done": result.bytes_done,
                            "bytes_total": result.bytes_total,
                            "current": it.rel,
                        })

                def _fail(it, exc):
                    nonlocal stopped
                    it.status = "failed"
                    it.error = str(exc)
                    result.failed += 1
                    result.errors.append({"pair_id": it.pair_id, "rel": it.rel,
                                          "error": str(exc)})
                    self._log("[失败] %s：%s" % (it.rel, exc))
                    if job.get("cancel_on_error"):
                        stopped = True

                def _run_serial(items_):
                    nonlocal done_n, stopped
                    for it in items_:
                        if stopped:
                            break
                        if stop_event is not None and stop_event.is_set():
                            stopped = True
                            break
                        if pairs.get(it.pair_id) is None:
                            _fail(it, SyncError("目录对已不存在"))
                        else:
                            left, right = endpoints[it.pair_id]
                            p = pairs.get(it.pair_id)
                            over = ({k: p[k] for k in _PAIR_OVERRIDE_KEYS
                                     if k in p} if p else {})
                            pjob = job
                            if over:
                                pjob = dict(job)
                                pjob.update(over)
                            try:
                                out = self._run_item(pjob, it, left, right, stamp,
                                                     stop_event)
                                self._apply_outcome(it, out, writer, result)
                            except SyncCancelled:
                                stopped = True
                                break
                            except Exception as e:      # noqa: BLE001
                                _fail(it, e)
                        done_n += 1
                        _report(it)

                def _run_native_batch(fn):
                    """跑一批原生操作；有进度/取消需求时轮询原子计数，不冻结界面。"""
                    nonlocal stopped
                    if stop_event is not None and stop_event.is_set():
                        stopped = True
                        return None
                    sync_native.reset_cancel()
                    if progress is None and stop_event is None:
                        return fn()
                    box = {}

                    def _work():
                        try:
                            box["res"] = fn()
                        except BaseException as exc:      # noqa: BLE001
                            box["err"] = exc

                    th = threading.Thread(target=_work, name="sync-native-batch",
                                          daemon=True)
                    th.start()
                    while th.is_alive():
                        th.join(0.1)
                        if not th.is_alive():
                            break
                        if stop_event is not None and stop_event.is_set():
                            try:
                                sync_native.request_cancel(True)
                            except Exception:
                                pass
                        if progress is not None:
                            try:
                                (bd, _bt, _bp, bcopied, bbytes,
                                 bfailed, bdeleted, _bver) = sync_native.batch_status()
                            except Exception:
                                bd = bcopied = bbytes = bfailed = bdeleted = 0
                            progress({
                                "phase": "run", "done": done_n + int(bd),
                                "total": len(ordered),
                                "copied": result.copied + int(bcopied),
                                "deleted": result.deleted + int(bdeleted),
                                "failed": result.failed + int(bfailed),
                                "skipped": result.skipped,
                                "bytes_done": result.bytes_done + int(bbytes),
                                "bytes_total": result.bytes_total,
                                "current": "",
                            })
                    if "err" in box:
                        err = box["err"]
                        if "cancelled" in str(err).lower():
                            stopped = True
                            return None
                        raise SyncError("原生批量执行失败：%s" % err) from err
                    return box.get("res")

                # 并发只对「本地↔本地 的复制」生效（LocalEndpoint 无状态，可共享）；
                # FTP 端点持有连接，仍按顺序走。删除永远在复制之后、串行。
                threads = max(1, int(job.get("threads") or 1))
                has_remote = any(
                    getattr(ep, "fs_remote", False)
                    for pair_eps in endpoints.values() for ep in pair_eps)
                if not has_remote:
                    for a, b in endpoints.values():
                        if a.kind == "local" and b.kind == "local":
                            da = os.path.splitdrive(a.root)[0].lower()
                            db = os.path.splitdrive(b.root)[0].lower()
                            if da and db and da != db:
                                has_remote = True
                                break
                # 网络盘上 24 并发在回环 SMB 的 512KB 文件测试里最快；本地盘不盲目拉高。
                workers = 24 if has_remote else min(max(threads * 2, 8), 16)
                self._log("复制并发：%d（%s）" % (
                    workers, "网络/跨卷" if has_remote else "本地"))
                parallel, serial, dated_items = [], [], []
                for it in ordered:
                    if it.action in (R.ACT_COPY_L2R, R.ACT_COPY_R2L):
                        parallel.append(it)
                    elif (it.action == R.ACT_COPY_DATED
                          and sync_native is not None
                          and hasattr(sync_native, "copy_dated_batch")
                          and it.pair_id in endpoints
                          and endpoints[it.pair_id][0].kind == "local"
                          and endpoints[it.pair_id][1].kind == "local"
                          and job.get("symlink_mode") != "as_link"
                          and not job.get("copy_permissions")
                          and not pair_overrides):
                        dated_items.append(it)
                    else:
                        serial.append(it)
                # 原生批量复制：本地/UNC 的新增与覆盖（覆盖先版本化），不按模式或文件数分路。
                if (sync_native is not None
                        and hasattr(sync_native, "copy_local_batch")
                        and parallel and not stopped
                        and job.get("symlink_mode") != "as_link"
                        and not job.get("copy_permissions")
                        and not pair_overrides):
                    overwrite_eligible, eligible = [], []
                    for it in parallel:
                        eps = endpoints.get(it.pair_id)
                        if not eps:
                            continue
                        lep, rep = eps
                        if lep.kind != "local" or rep.kind != "local":
                            continue
                        if it.action == R.ACT_COPY_L2R:
                            if it.l_size is None or it.l_mtime is None:
                                continue
                            src_ep, dst_ep = lep, rep
                            exp_ss, exp_sm = it.l_size, it.l_mtime
                            overwrite = it.r_size is not None
                            exp_ds = it.r_size if overwrite else -1
                            exp_dm = it.r_mtime if overwrite and it.r_mtime is not None else 0
                            dst_side = "r"
                        elif it.action == R.ACT_COPY_R2L:
                            if it.r_size is None or it.r_mtime is None:
                                continue
                            src_ep, dst_ep = rep, lep
                            exp_ss, exp_sm = it.r_size, it.r_mtime
                            overwrite = it.l_size is not None
                            exp_ds = it.l_size if overwrite else -1
                            exp_dm = it.l_mtime if overwrite and it.l_mtime is not None else 0
                            dst_side = "l"
                        else:
                            continue
                        rec = (it, dst_side, src_ep, dst_ep, exp_ss, exp_sm,
                               bool(overwrite), exp_ds, exp_dm)
                        if overwrite:
                            overwrite_eligible.append(rec)
                        else:
                            eligible.append(rec)
                    if (eligible or overwrite_eligible) and not stopped \
                            and job.get("symlink_mode") != "as_link":
                        try:
                            workers = self._tune_copy_workers(
                                eligible + overwrite_eligible, workers, has_remote,
                                job["mtime_tolerance_s"], stop_event)
                        except SyncCancelled:
                            stopped = True
                    pre_versioned = set()
                    if (overwrite_eligible
                            and hasattr(sync_native, "prepare_overwrite_batch")
                            and job.get("symlink_mode") != "as_link"):
                        for start in range(0, len(overwrite_eligible), 5000):
                            if stopped or (stop_event is not None and stop_event.is_set()):
                                stopped = True
                                break
                            chunk = overwrite_eligible[start:start + 5000]
                            tasks = []
                            for c in chunk:
                                it, _ds, src_ep, dst_ep, ss, sm, _ow, ds, dm = c
                                tasks.append((
                                    src_ep.read_path(it.rel), dst_ep.child_path(it.rel),
                                    dst_ep.root, it.rel, int(ss), int(sm),
                                    int(ds), int(dm),
                                    float(job["mtime_tolerance_s"])))
                            try:
                                nres = _run_native_batch(
                                    lambda tasks=tasks:
                                    sync_native.prepare_overwrite_batch(
                                        tasks, stamp,
                                        job.get("version_naming", "time_folder"),
                                        job.get("delete_mode", "version"),
                                        job.get("version_dir", config.SYNC_VERSION_DIR)))
                            except Exception:
                                nres = None
                            if nres is None:
                                break
                            for c, r in zip(chunk, nres, strict=False):
                                it, dst_side, src_ep, dst_ep, ss, sm, _ow, _ds, _dm = c
                                code, _vrel, err = r
                                if code == 5:
                                    stopped = True
                                    continue
                                if code == 0:
                                    pre_versioned.add((it.pair_id, it.rel))
                                    # 旧目标已经进版本目录；若本批因停止没复制，
                                    # 下次“继续”时把它当新增文件处理，不能再次版本化。
                                    if dst_side == "r":
                                        it.r_size = None
                                        it.r_mtime = None
                                        it.r_precision = None
                                    else:
                                        it.l_size = None
                                        it.l_mtime = None
                                        it.l_precision = None
                                    if not stopped:
                                        eligible.append((it, dst_side, src_ep, dst_ep,
                                                         ss, sm, False, -1, 0))
                                else:
                                    if code == 1:
                                        exc = PlanStaleError(
                                            "对比后源文件已变化，请重新对比：%s" % it.rel)
                                    elif code == 2:
                                        exc = PlanStaleError(
                                            "对比后目标文件已变化，请重新对比：%s" % it.rel)
                                    else:
                                        exc = SyncError(
                                            (err or "处理旧文件失败") + "：" + it.rel)
                                    _fail(it, exc)
                                    done_n += 1
                                    _report(it)
                        if stopped:
                            eligible = []
                    else:
                        eligible.extend(overwrite_eligible)
                    devs = {}
                    for start in range(0, len(eligible), 5000):
                        if stopped or (stop_event is not None and stop_event.is_set()):
                            stopped = True
                            break
                        chunk = eligible[start:start + 5000]
                        tasks = []
                        for c in chunk:
                            it, _ds, src_ep, dst_ep, ss, sm, ow, ds, dm = c
                            tasks.append((
                                src_ep.read_path(it.rel), dst_ep.child_path(it.rel),
                                dst_ep.root, it.rel, int(ss), int(sm), bool(ow),
                                int(ds), int(dm), float(job["mtime_tolerance_s"])))
                        try:
                            nres = _run_native_batch(
                                lambda tasks=tasks: sync_native.copy_local_batch(
                                    tasks, workers, config.SYNC_TMP_TAG, stamp,
                                    job.get("version_naming", "time_folder"),
                                    job.get("delete_mode", "version"),
                                    job.get("version_dir", config.SYNC_VERSION_DIR)))
                        except Exception:
                            nres = None
                        if nres is None:
                            break
                        for c, r in zip(chunk, nres, strict=False):
                            it, dst_side, _se, dst_ep, _ss, _sm, ow, _ds, _dm = c
                            code, size, mtime, fid, _vrel, err = r
                            if code == 5:
                                stopped = True
                                continue
                            if code != 0:
                                if code == 1:
                                    exc = PlanStaleError("对比后源文件已变化，请重新对比：%s"
                                                         % it.rel)
                                elif code == 2:
                                    exc = PlanStaleError(
                                        ("对比后目标文件已变化，请重新对比：%s"
                                         if ow else
                                         "对比后目标文件已出现，请重新对比：%s") % it.rel)
                                elif code == 4:
                                    exc = SyncError((err or "写入后校验失败") + "：" + it.rel)
                                else:
                                    exc = SyncError((err or "复制失败") + "：" + it.rel)
                                _fail(it, exc)
                                done_n += 1
                                _report(it)
                                continue
                            if fid:
                                k = (it.pair_id, dst_side)
                                if k not in devs:
                                    try:
                                        devs[k] = os.stat(dst_ep.root).st_dev
                                    except Exception:
                                        devs[k] = None
                                if devs[k] is None:
                                    fid = None
                                else:
                                    fid = "%d:%s" % (
                                        devs[k], str(fid).rsplit(":", 1)[-1])
                            new_entry = Entry(it.rel, size, mtime, "s", fid or None)
                            if job.get("verify_copied_files"):
                                eps = endpoints.get(it.pair_id)
                                try:
                                    if eps is None:
                                        raise SyncError("复制后二进制校验失败（目录对不存在）")
                                    self._verify_copied(job, eps[0], eps[1], it.rel)
                                except Exception as e:      # noqa: BLE001
                                    _fail(it, e if isinstance(e, SyncError) else
                                          SyncError("复制后二进制校验失败：%s（%s）"
                                                    % (it.rel, e)))
                                    done_n += 1
                                    _report(it)
                                    continue
                            if it.action == R.ACT_COPY_L2R:
                                src_entry = Entry(it.rel, it.l_size, it.l_mtime,
                                                  it.l_precision or "s", it.l_file_id)
                                row = _row_from_entries(
                                    it.rel, src_entry, new_entry, it.action,
                                    it.l_hash, it.r_hash)
                            else:
                                src_entry = Entry(it.rel, it.r_size, it.r_mtime,
                                                  it.r_precision or "s", it.r_file_id)
                                row = _row_from_entries(
                                    it.rel, new_entry, src_entry, it.action,
                                    it.l_hash, it.r_hash)
                            out = {"copied": 1, "bytes": size,
                                   "versioned": 1 if (
                                       job.get("delete_mode", "version") == "version"
                                       and (ow or (it.pair_id, it.rel) in pre_versioned)) else 0,
                                   "deleted": 0, "upsert": row}
                            self._apply_outcome(it, out, writer, result)
                            done_n += 1
                            _report(it)
                    parallel = [it for it in parallel if it.status == "pending"]
                if dated_items and not stopped:
                    date_tag = datetime.datetime.now().strftime("%Y%m%d")
                    for start in range(0, len(dated_items), 5000):
                        if stopped or (stop_event is not None and stop_event.is_set()):
                            stopped = True
                            break
                        chunk = dated_items[start:start + 5000]
                        tasks = []
                        for it in chunk:
                            lep, rep = endpoints[it.pair_id]
                            tasks.append((
                                lep.read_path(it.rel), rep.root, it.rel,
                                int(it.l_size if it.l_size is not None else -1),
                                int(it.l_mtime if it.l_mtime is not None else 0),
                                date_tag))
                        try:
                            nres = _run_native_batch(
                                lambda tasks=tasks: sync_native.copy_dated_batch(
                                    tasks, workers, config.SYNC_TMP_TAG))
                        except Exception:
                            nres = None
                        if nres is None:
                            break
                        for it, r in zip(chunk, nres, strict=False):
                            code, new_rel, size, mtime, fid, err = r
                            if code == 5:
                                stopped = True
                                continue
                            if code == 6:
                                it.status = "skipped"
                                it.error = None
                                result.skipped += 1
                                done_n += 1
                                _report(it)
                                continue
                            if code != 0:
                                if code == 1:
                                    exc = PlanStaleError(
                                        "对比后源文件已变化，请重新对比：%s" % it.rel)
                                elif code == 4:
                                    exc = SyncError((err or "日期副本校验失败")
                                                    + "：" + it.rel)
                                else:
                                    exc = SyncError((err or "创建日期副本失败")
                                                    + "：" + it.rel)
                                _fail(it, exc)
                                done_n += 1
                                _report(it)
                                continue
                            rep = endpoints[it.pair_id][1]
                            if fid:
                                try:
                                    dev = os.stat(rep.root).st_dev
                                    fid = "%d:%s" % (
                                        dev, str(fid).rsplit(":", 1)[-1])
                                except Exception:
                                    fid = None
                            ent = Entry(new_rel, size, mtime, "s", fid or None)
                            if job.get("verify_copied_files"):
                                try:
                                    lep, _rep = endpoints[it.pair_id]
                                    self._verify_pair(job, lep, rep, it.rel, new_rel)
                                except Exception as e:      # noqa: BLE001
                                    _fail(it, e if isinstance(e, SyncError) else
                                          SyncError("日期副本二进制校验失败：%s（%s）"
                                                    % (it.rel, e)))
                                    done_n += 1
                                    _report(it)
                                    continue
                            row = _row_from_entries(new_rel, None, ent,
                                                    "date_copy")
                            out = {"copied": 1, "bytes": size, "versioned": 0,
                                   "deleted": 0, "upsert": row}
                            self._log("[日期副本] %s → %s" % (it.rel, new_rel))
                            self._apply_outcome(it, out, writer, result)
                            done_n += 1
                            _report(it)
                if workers > 1 and len(parallel) > 1:
                    with ThreadPoolExecutor(max_workers=workers,
                                            thread_name_prefix="sync-copy") as ex:
                        fut_map = {}
                        for it in parallel:
                            if stop_event is not None and stop_event.is_set():
                                stopped = True
                                break
                            if pairs.get(it.pair_id) is None:
                                _fail(it, SyncError("目录对已不存在"))
                                done_n += 1
                                _report(it)
                                continue
                            left, right = endpoints[it.pair_id]
                            fut = ex.submit(self._run_item, job, it, left, right,
                                            stamp, stop_event)
                            fut_map[fut] = it
                        for fut in as_completed(fut_map):
                            if stopped:
                                break
                            it = fut_map[fut]
                            try:
                                out = fut.result()
                                self._apply_outcome(it, out, writer, result)
                            except SyncCancelled:
                                stopped = True
                            except Exception as e:      # noqa: BLE001
                                _fail(it, e)
                            done_n += 1
                            _report(it)
                else:
                    _run_serial(parallel)
                if not stopped:
                    serial_other, delete_batch = [], []
                    for it in serial:
                        eps = endpoints.get(it.pair_id)
                        if (it.action in (R.ACT_DELETE_L, R.ACT_DELETE_R)
                                and eps
                                and eps[0].kind == "local"
                                and eps[1].kind == "local"
                                and sync_native is not None
                                and hasattr(sync_native, "move_to_version_batch")
                                and job.get("symlink_mode") != "as_link"
                                and not pair_overrides):
                            delete_batch.append(it)
                        else:
                            serial_other.append(it)
                    _run_serial(serial_other)
                    if delete_batch and not stopped:
                        tol = float(job["mtime_tolerance_s"])
                        for start in range(0, len(delete_batch), 5000):
                            if stopped or (stop_event is not None and stop_event.is_set()):
                                stopped = True
                                break
                            chunk = delete_batch[start:start + 5000]
                            tasks = []
                            for it in chunk:
                                eps = endpoints[it.pair_id]
                                if it.action == R.ACT_DELETE_R:
                                    ep = eps[1]
                                    sz, mt = it.r_size, it.r_mtime
                                else:
                                    ep = eps[0]
                                    sz, mt = it.l_size, it.l_mtime
                                tasks.append((ep.child_path(it.rel), ep.root, it.rel,
                                              int(sz if sz is not None else -1),
                                              int(mt if mt is not None else 0), tol))
                            try:
                                nres = _run_native_batch(
                                    lambda tasks=tasks: sync_native.move_to_version_batch(
                                        tasks, 1, stamp,
                                        job.get("version_naming", "time_folder"),
                                        job.get("delete_mode", "version"),
                                        job.get("version_dir", config.SYNC_VERSION_DIR)))
                            except Exception:
                                nres = None
                            if nres is None:
                                break
                            for it, r in zip(chunk, nres, strict=False):
                                code, _vrel, err = r
                                if code == 5:
                                    stopped = True
                                    continue
                                if code == 0:
                                    out = {"deleted": 1,
                                           "versioned": 1 if job.get(
                                               "delete_mode", "version") == "version" else 0,
                                           "delete": it.rel}
                                    self._apply_outcome(it, out, writer, result)
                                elif code == 2:
                                    _fail(it, PlanStaleError(
                                        "目标文件已经不存在，请重新对比：%s" % it.rel))
                                elif code == 1:
                                    _fail(it, PlanStaleError(
                                        "对比后文件已变化，请重新对比：%s" % it.rel))
                                else:
                                    _fail(it, SyncError(
                                        (err or "处理旧文件失败") + "：" + it.rel))
                                done_n += 1
                                _report(it)
                # 多余空目录删除（镜像/双向；allow_delete 才在计划里）
                for pair_id, dirs in (plan.dirs_to_delete or {}).items():
                    if stop_event is not None and stop_event.is_set():
                        stopped = True
                        break
                    eps = endpoints.get(pair_id)
                    if not eps:
                        continue
                    for d in sorted(dirs, key=lambda x: x.count("/"), reverse=True):
                        try:
                            if eps[1].rmdir_rel(d):
                                result.dirs_deleted += 1
                        except Exception:      # noqa: BLE001 —— 清空目录是尽力而为，不中断同步
                            pass
                # 空目录创建
                for pair_id, dirs in plan.dirs_to_create.items():
                    if stop_event is not None and stop_event.is_set():
                        stopped = True
                        break
                    eps = endpoints.get(pair_id)
                    if not eps:
                        continue
                    for d in dirs:
                        try:
                            eps[1].ensure_dir(d)
                            result.dirs_created += 1
                        except Exception as e:      # noqa: BLE001
                            result.dirs_failed += 1
                            result.errors.append({"pair_id": pair_id, "rel": d,
                                                  "error": "创建目录失败：%s" % e})
                # 清理过期版本目录（version_keep_days；0 = 不清理）
                if not stopped:
                    try:
                        result.versions_purged = self._purge_old_versions(
                            job, endpoints)
                        if result.versions_purged:
                            self._log("已清理过期的版本目录：%d 个" % result.versions_purged)
                    except Exception as e:      # noqa: BLE001 —— 清理失败不影响本次同步结果
                        self._log("清理过期版本目录失败：%s" % e)
            finally:
                writer.flush()
                for left_ep, right_ep in endpoints.values():
                    left_ep.close()
                    right_ep.close()
                _release_local_locks(lock_handles)
                for _sid, _dev in vss_shadows:
                    _vss_delete_shadow(_sid)

            if stopped:
                result.status = "stopped"
                result.end_reason = "stopped"
            elif result.failed or result.dirs_failed:
                result.status = "partial" if (result.copied + result.deleted) else "error"
                result.end_reason = "errors"
            else:
                result.status = "done"
                result.end_reason = "finished"
            fin["done_count"] = result.copied + result.deleted + result.renamed
            fin["skipped_count"] = result.skipped
            fin["failed_count"] = result.failed + result.dirs_failed
            fin["status"] = "aborted" if result.status in ("stopped", "error", "partial") \
                else "finished"
            fin["end_reason"] = result.end_reason
        result.finished_at = _now()
        self._log("同步结束：%s（复制 %d / 删除 %d / 跳过 %d / 失败 %d / 版本 %d）" % (
            result.status, result.copied, result.deleted, result.skipped,
            result.failed, result.versioned))
        return result

    def _run_item(self, job, item, left, right, stamp, stop_event):
        """执行一条动作，返回 outcome（不碰 result/writer —— 由主线程合并）。"""
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        tol = job["mtime_tolerance_s"]
        action = item.action
        out = {"copied": 0, "deleted": 0, "versioned": 0, "bytes": 0,
               "upsert": None, "delete": None}
        if action == R.ACT_COPY_L2R:
            l_now = left.stat(item.rel)
            r_now = right.stat(item.rel)
            self._assert_planned(item, l_now, r_now, tol)
            if l_now is None:
                raise SyncError("源文件不存在：%s" % item.rel)
            if r_now is not None:
                _dispose_endpoint(
                    right, item.rel, stamp,
                    job.get("version_naming", "time_folder"),
                    job.get("delete_mode", "version"))
                if job.get("delete_mode", "version") == "version":
                    out["versioned"] += 1
            new = self._retry(
                lambda: self._copy_payload(job, left, right, item, l_now, tol),
                stop_event)
            self._verify_copied(job, left, right, item.rel)
            out["upsert"] = _row_from_entries(
                item.rel, l_now, new, item.action, item.l_hash, item.r_hash)
            out["copied"] = 1
            out["bytes"] = l_now.size
            return out
        if action == R.ACT_COPY_R2L:
            r_now = right.stat(item.rel)
            l_now = left.stat(item.rel)
            self._assert_planned(item, l_now, r_now, tol)
            if r_now is None:
                raise SyncError("源文件不存在：%s" % item.rel)
            if l_now is not None:
                _dispose_endpoint(
                    left, item.rel, stamp,
                    job.get("version_naming", "time_folder"),
                    job.get("delete_mode", "version"))
                if job.get("delete_mode", "version") == "version":
                    out["versioned"] += 1
            new = self._retry(
                lambda: self._copy_payload(job, right, left, item, r_now, tol),
                stop_event)
            self._verify_copied(job, left, right, item.rel)
            out["upsert"] = _row_from_entries(
                item.rel, new, r_now, item.action, item.l_hash, item.r_hash)
            out["copied"] = 1
            out["bytes"] = r_now.size
            return out
        if action == R.ACT_DELETE_R:
            l_now = left.stat(item.rel)
            r_now = right.stat(item.rel)
            self._assert_planned(item, l_now, r_now, tol)
            if r_now is None:
                raise PlanStaleError("目标文件已经不存在，请重新对比")
            _dispose_endpoint(
                right, item.rel, stamp,
                job.get("version_naming", "time_folder"),
                job.get("delete_mode", "version"))
            out["delete"] = item.rel
            out["deleted"] = 1
            out["versioned"] = 1 if job.get("delete_mode", "version") == "version" else 0
            return out
        if action == R.ACT_DELETE_L:
            l_now = left.stat(item.rel)
            r_now = right.stat(item.rel)
            self._assert_planned(item, l_now, r_now, tol)
            if l_now is None:
                raise PlanStaleError("源文件已经不存在，请重新对比")
            _dispose_endpoint(
                left, item.rel, stamp,
                job.get("version_naming", "time_folder"),
                job.get("delete_mode", "version"))
            out["delete"] = item.rel
            out["deleted"] = 1
            out["versioned"] = 1 if job.get("delete_mode", "version") == "version" else 0
            return out
        if action == R.ACT_KEEP_BOTH:
            return self._keep_both(job, item, left, right, stamp, stop_event)
        if action == R.ACT_COPY_DATED:
            return self._copy_dated_item(job, item, left, right, stop_event)
        if action in (R.ACT_RENAME_R, R.ACT_RENAME_L):
            return self._rename_follow(job, item, left, right, stop_event, stamp)
        raise SyncError("一期不执行这个动作：%r" % (action,))

    @staticmethod
    def _apply_outcome(item, out, writer, result):
        for row in (out.get("upserts") or ()):
            writer.upsert(item.pair_id, row)
        if out.get("upsert"):
            writer.upsert(item.pair_id, out["upsert"])
        if out.get("delete"):
            writer.delete(item.pair_id, out["delete"])
        result.copied += out.get("copied", 0)
        result.skipped += out.get("skipped", 0)
        result.deleted += out.get("deleted", 0)
        result.renamed += out.get("renamed", 0)
        result.versioned += out.get("versioned", 0)
        result.bytes_done += out.get("bytes", 0)
        item.status = "skipped" if out.get("skipped") and not out.get("copied") else "done"
        item.error = None

    def _assert_planned(self, item, l_now, r_now, tol):
        if not R.side_unchanged(_side(l_now), item.l_size, item.l_mtime,
                                item.l_precision, tol):
            raise PlanStaleError("对比后左端文件已变化，请重新对比：%s" % item.rel)
        if not R.side_unchanged(_side(r_now), item.r_size, item.r_mtime,
                                item.r_precision, tol):
            raise PlanStaleError("对比后右端文件已变化，请重新对比：%s" % item.rel)

    def _copy_payload(self, job, src, dst, item, src_now, tol):
        """把 src.rel 的内容复制到 dst.rel（原子），返回目标端的新 Entry。"""
        if src.kind == "local" and dst.kind == "local":
            return self._copy_local_to_local(job, src, dst, item, src_now, tol)
        if src.kind == "local" and dst.kind in ("ftp", "sftp"):
            return self._copy_local_to_ftp(job, src, dst, item, src_now, tol)
        if src.kind in ("ftp", "sftp") and dst.kind == "local":
            return self._copy_ftp_to_local(job, src, dst, item, src_now, tol)
        raise SyncError("不支持的复制方向：%s → %s" % (src.kind, dst.kind))

    def _copy_local_to_local(self, job, src, dst, item, src_now, tol):
        rel = item.rel
        src_path = src.read_path(rel)
        dst_path = dst.child_path(rel)
        parent = os.path.dirname(dst_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if (getattr(src, "as_link", False)
                and (_is_junction(src_path) or os.path.islink(src_path))):
            _create_link(src_path, dst_path)
            new = dst.stat(rel)
            if new is None or new.size != src_now.size:
                raise SyncError("创建链接后校验失败：%s" % rel)
            return new
        tmp = os.path.join(parent or ".", config.SYNC_TMP_TAG + uuid.uuid4().hex +
                           "." + os.path.basename(dst_path))
        try:
            shutil.copy2(src_path, tmp,
                         follow_symlinks=not bool(getattr(src, "follow_symlinks", False)))
            if os.path.getsize(tmp) != src_now.size:
                raise SyncError("复制字节数不符：%s" % rel)
            again = src.stat(rel)
            if again is None or not R.side_unchanged(
                    again.side(), src_now.size, src_now.mtime, src_now.precision, tol):
                raise PlanStaleError("复制过程中源文件发生变化：%s" % rel)
            os.replace(tmp, dst_path)
            tmp = None
            if job.get("copy_permissions"):
                _copy_dacl(src_path, dst_path)
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        new = dst.stat(rel)
        if new is None or new.size != src_now.size:
            raise SyncError("写入后校验失败：%s" % rel)
        return new

    def _copy_local_to_ftp(self, job, src, dst, item, src_now, tol):
        # 目标端若原来有文件，_run_item 已经把它移到版本目录了；这里直接原子上传。
        new = dst.put_local(src.read_path(item.rel), item.rel, src_now.size)
        return new

    def _copy_ftp_to_local(self, job, src, dst, item, src_now, tol):
        rel = item.rel
        dst_path = dst.child_path(rel)
        parent = os.path.dirname(dst_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = os.path.join(parent or ".", config.SYNC_TMP_TAG + uuid.uuid4().hex +
                           "." + os.path.basename(dst_path))
        try:
            src.get_to_local(rel, tmp, src_now.size)
            after = src.stat(rel)
            if after is None or not R.side_unchanged(
                    after.side(), src_now.size, src_now.mtime, src_now.precision, tol):
                raise PlanStaleError("下载过程中源文件发生变化：%s" % rel)
            os.replace(tmp, dst_path)
            tmp = None
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        new = dst.stat(rel)
        if new is None or new.size != src_now.size:
            raise SyncError("写入后校验失败：%s" % rel)
        return new

    def _copy_explicit(self, job, src, dst, src_rel, dst_rel, src_now, tol):
        """把 src.src_rel 复制到 dst.dst_rel（显式两个相对路径，日期副本用）。"""
        if src.kind == "local" and dst.kind == "local":
            src_path = src.read_path(src_rel)
            dst_path = dst.child_path(dst_rel)
            parent = os.path.dirname(dst_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp = os.path.join(parent or ".", config.SYNC_TMP_TAG +
                               uuid.uuid4().hex + "." + os.path.basename(dst_path))
            if (getattr(src, "as_link", False)
                    and (_is_junction(src_path) or os.path.islink(src_path))):
                _create_link(src_path, dst_path)
                new = dst.stat(dst_rel)
                if new is None:
                    raise SyncError("创建链接后校验失败：%s" % dst_rel)
                return new
            try:
                shutil.copy2(src_path, tmp,
                             follow_symlinks=not bool(
                                 getattr(src, "follow_symlinks", False)))
                if os.path.getsize(tmp) != src_now.size:
                    raise SyncError("复制字节数不符：%s" % dst_rel)
                again = src.stat(src_rel)
                if again is None or not R.side_unchanged(
                        again.side(), src_now.size, src_now.mtime,
                        src_now.precision, tol):
                    raise PlanStaleError("复制过程中源文件发生变化：%s" % src_rel)
                os.replace(tmp, dst_path)
                tmp = None
                if job.get("copy_permissions"):
                    _copy_dacl(src_path, dst_path)
            finally:
                if tmp and os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
            new = dst.stat(dst_rel)
            if new is None or new.size != src_now.size:
                raise SyncError("写入后校验失败：%s" % dst_rel)
            return new
        if src.kind == "local" and dst.kind in ("ftp", "sftp"):
            return dst.put_local(src.read_path(src_rel), dst_rel, src_now.size)
        if src.kind in ("ftp", "sftp") and dst.kind == "local":
            dst_path = dst.child_path(dst_rel)
            parent = os.path.dirname(dst_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp = os.path.join(parent or ".", config.SYNC_TMP_TAG +
                               uuid.uuid4().hex + "." + os.path.basename(dst_path))
            try:
                src.get_to_local(src_rel, tmp, src_now.size)
                after = src.stat(src_rel)
                if after is None or not R.side_unchanged(
                        after.side(), src_now.size, src_now.mtime,
                        src_now.precision, tol):
                    raise PlanStaleError("下载过程中源文件发生变化：%s" % src_rel)
                os.replace(tmp, dst_path)
                tmp = None
            finally:
                if tmp and os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
            new = dst.stat(dst_rel)
            if new is None or new.size != src_now.size:
                raise SyncError("写入后校验失败：%s" % dst_rel)
            return new
        raise SyncError("不支持的复制方向：%s → %s" % (src.kind, dst.kind))

    def _copy_dated_item(self, job, item, left, right, stop_event):
        """通用端点路径的备份日期副本（本地批量走原生热路径）。"""
        tol = job["mtime_tolerance_s"]
        l_now = left.stat(item.rel)
        r_now = right.stat(item.rel)
        self._assert_planned(item, l_now, r_now, tol)
        if l_now is None or r_now is None:
            raise PlanStaleError("备份日期副本两端文件已变化，请重新对比：%s" % item.rel)
        day = datetime.datetime.now().strftime("%Y%m%d")
        chosen = None
        for n in range(0, 1000):
            cand = R.dated_copy_rel(item.rel, day, n)
            lc = left.stat(cand)
            if lc is not None:
                continue
            rc = right.stat(cand)
            if rc is not None:
                if (rc.size == l_now.size and rc.mtime == l_now.mtime):
                    row = _row_from_entries(cand, None, rc, "date_copy", None, None)
                    return {"copied": 0, "skipped": 1, "bytes": 0,
                            "versioned": 0, "upsert": row}
                continue
            chosen = cand
            break
        if chosen is None:
            raise SyncError("日期副本重名太多：%s" % item.rel)
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        new = self._retry(
            lambda: self._copy_explicit(job, left, right, item.rel, chosen,
                                        l_now, tol),
            stop_event)
        self._verify_pair(job, left, right, item.rel, chosen)
        row = _row_from_entries(chosen, None, new, "date_copy", None, None)
        self._log("[日期副本] %s → %s" % (item.rel, chosen))
        return {"copied": 1, "bytes": l_now.size, "versioned": 0,
                "upsert": row}

    def _copy_within_endpoint(self, ep, src_rel, dst_rel, expected_size,
                              job=None):
        """同一端点内复制（为「保留两份」把右端原内容另存一份）。返回目标 Entry。"""
        if ep.kind == "local":
            src = ep.read_path(src_rel)
            dst = ep.child_path(dst_rel)
            parent = os.path.dirname(dst)
            if parent:
                os.makedirs(parent, exist_ok=True)
            if (getattr(ep, "as_link", False)
                    and (_is_junction(src) or os.path.islink(src))):
                _create_link(src, dst)
                new = ep.stat(dst_rel)
                if new is None:
                    raise SyncError("创建链接后校验失败：%s" % dst_rel)
                return new
            tmp = os.path.join(parent or ".", config.SYNC_TMP_TAG +
                               uuid.uuid4().hex + "." + os.path.basename(dst))
            try:
                shutil.copy2(src, tmp,
                             follow_symlinks=not bool(getattr(ep, "follow_symlinks", False)))
                if os.path.getsize(tmp) != expected_size:
                    raise SyncError("复制字节数不符：%s" % dst_rel)
                os.replace(tmp, dst)
                tmp = None
                if job is not None and job.get("copy_permissions"):
                    _copy_dacl(src, dst)
            finally:
                if tmp and os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
            new = ep.stat(dst_rel)
            if new is None or new.size != expected_size:
                raise SyncError("写入后校验失败：%s" % dst_rel)
            return new
        if ep.kind in ("ftp", "sftp"):
            # 远端没有服务端 copy：下载到本机临时区再传回。
            fd, tmp_path = tempfile.mkstemp(prefix=sync_tmp.pid_prefix("copy"),
                                            suffix=".bin", dir=config.DATA_DIR)
            os.close(fd)
            try:
                ep.get_to_local(src_rel, tmp_path, expected_size)
                return ep.put_local(tmp_path, dst_rel, expected_size)
            finally:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
        raise SyncError("不支持的端点类型：%s" % ep.kind)

    def _keep_both(self, job, item, left, right, stamp, stop_event):
        """双向冲突「保留两份」：

        结果：两端都有 原名=左端内容，以及 `<原文件名>.conflict-<时间戳>`=右端内容；
        右端原来的同名文件仍然先移到右端版本目录（与覆盖同一条纪律）。
        """
        tol = job["mtime_tolerance_s"]
        if item.l_size is None or item.r_size is None:
            raise SyncError("只有两端都存在时才能保留两份")
        l_now = left.stat(item.rel)
        r_now = right.stat(item.rel)
        self._assert_planned(item, l_now, r_now, tol)
        if l_now is None or r_now is None:
            raise SyncError("两端不都存在，不能保留两份")
        base_stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        c_rel = None
        for n in range(0, 1000):
            cand = R.conflict_copy_rel(item.rel, base_stamp, n)
            if left.stat(cand) is None and right.stat(cand) is None:
                c_rel = cand
                break
        if c_rel is None:
            raise SyncError("冲突副本重名太多，无法保留两份：%s" % item.rel)
        # 1) 右端原内容 → 右端副本
        r_copy = self._copy_within_endpoint(
            right, item.rel, c_rel, r_now.size, job=job)
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        # 2) 右端原名版本化 → 左端原名复制过去
        _dispose_endpoint(
            right, item.rel, stamp,
            job.get("version_naming", "time_folder"),
            job.get("delete_mode", "version"))
        new_r = self._copy_payload(job, left, right, item, l_now, tol)
        self._verify_pair(job, left, right, item.rel, item.rel)
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        # 3) 右端副本 → 左端，让两端都保留两份
        fake = PlanItem(item.pair_id, c_rel, R.CAT_LEFT_ONLY, R.ACT_COPY_L2R)
        new_l_c = self._copy_payload(job, right, left, fake, r_copy, tol)
        self._verify_pair(job, left, right, c_rel, c_rel)
        return {
            "copied": 1, "deleted": 0,
            "versioned": 1 if job.get("delete_mode", "version") == "version" else 0,
            "bytes": l_now.size + r_now.size, "upsert": None, "delete": None,
            "upserts": [
                _row_from_entries(item.rel, l_now, new_r, item.action,
                                  item.l_hash, item.r_hash),
                _row_from_entries(c_rel, new_l_c, r_copy, "conflict_copy",
                                  None, None),
            ],
        }

    def _rename_follow(self, job, item, left, right, stop_event, stamp):
        """跟随另一端检测到的重命名：把本端旧路径改名成新路径，并更新基线。"""
        tol = job["mtime_tolerance_s"]
        new_rel, new_side = item.new_rel, item.new_side
        if not new_rel or new_side is None:
            raise SyncError("重命名项缺少新路径信息：%s" % item.rel)
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        if item.action == R.ACT_RENAME_R:
            mover, other = right, left
        else:
            mover, other = left, right
        old_now_m = mover.stat(item.rel)
        new_now_m = mover.stat(new_rel)
        old_now_o = other.stat(item.rel)
        new_now_o = other.stat(new_rel)
        if old_now_m is None:
            raise PlanStaleError("要改名的文件已经不存在：%s" % item.rel)
        if new_now_m is not None:
            raise PlanStaleError("改名目标已经存在：%s" % new_rel)
        if old_now_o is not None:
            raise PlanStaleError("另一端的旧文件名又出现了：%s" % item.rel)
        if new_now_o is None or not R.side_unchanged(
                new_now_o.side(), new_side[0], new_side[1], new_side[2], tol):
            raise PlanStaleError("另一端的新文件名状态变了：%s" % new_rel)
        mover.rename_rel(item.rel, new_rel)
        l_new = left.stat(new_rel)
        r_new = right.stat(new_rel)
        if l_new is None or r_new is None:
            raise SyncError("改名后校验失败：%s → %s" % (item.rel, new_rel))
        content_diff = (
            l_new.size != r_new.size
            or l_new.mtime is None or r_new.mtime is None
            or not R.times_equal(l_new.mtime, r_new.mtime,
                                 l_new.precision, r_new.precision, tol))
        if content_diff:
            # file ID 证明是同一文件的移动，但内容也改了：先把目标端刚改名的旧内容
            # 版本化，再把源端新内容覆盖过去；否则基线会把两份不同内容记成已同步。
            _dispose_endpoint(
                mover, new_rel, stamp,
                job.get("version_naming", "time_folder"),
                job.get("delete_mode", "version"))
            src_ep, dst_ep = (left, right) if item.action == R.ACT_RENAME_R else (right, left)
            src_entry = l_new if item.action == R.ACT_RENAME_R else r_new
            self._copy_explicit(job, src_ep, dst_ep, new_rel, new_rel, src_entry, tol)
            l_new = left.stat(new_rel)
            r_new = right.stat(new_rel)
            if l_new is None or r_new is None:
                raise SyncError("改名并更新内容后校验失败：%s → %s" % (item.rel, new_rel))
        self._log("[改名] %s → %s" % (item.rel, new_rel))
        return {
            "copied": 1 if content_diff else 0,
            "deleted": 0, "renamed": 1,
            "versioned": 1 if (
                content_diff and job.get("delete_mode", "version") == "version") else 0,
            "bytes": (l_new.size or 0) if content_diff else 0,
            "upsert": None, "delete": item.rel,
            "upserts": [_row_from_entries(new_rel, l_new, r_new, item.action,
                                          item.l_hash, item.r_hash)],
        }

    def _purge_old_versions(self, job, endpoints):
        days = int(job.get("version_keep_days") or 0)
        max_count = int(job.get("version_keep_max") or 0)
        min_count = int(job.get("version_keep_min") or 0)
        if days <= 0 and max_count <= 0:
            return 0
        removed = 0
        naming = job.get("version_naming", "time_folder")
        for _pid, (left, right) in endpoints.items():
            for ep in (left, right):
                try:
                    removed += self._purge_grouped_versions(
                        ep, naming, days, min_count, max_count)
                except Exception as e:      # noqa: BLE001
                    self._log("清理版本目录失败：%s" % e)
        return removed

    def _collect_version_groups(self, ep, naming, vdir):
        import re
        groups = {}
        if naming == "time_file":
            pat = re.compile(r"^(.*) (\d{8}-\d{6})(?:-\d+)?(\.[^.]*)?$")

            def walk_file(rel_dir):
                try:
                    files, dirs = ep.list_dir_strict(rel_dir)
                except Exception:
                    return
                for name, *_rest in files:
                    m = pat.match(name)
                    if not m:
                        continue
                    orig = m.group(1) + (m.group(3) or "")
                    try:
                        ts = time.mktime(datetime.datetime.strptime(
                            m.group(2), "%Y%m%d-%H%M%S").timetuple())
                    except Exception:   # noqa: S112
                        continue
                    groups.setdefault(orig, []).append(
                        (name, rel_dir + "/" + name, ts))
                for d in dirs:
                    walk_file(rel_dir + "/" + d)

            walk_file(vdir)
            return groups
        if naming == "time_folder":
            try:
                _files, dirs = ep.list_dir_strict(vdir)
            except Exception:
                return groups

            def walk_folder(rel_dir, stamp, prefix, ts):
                try:
                    files, subdirs = ep.list_dir_strict(rel_dir)
                except Exception:
                    return
                for name, *_rest in files:
                    groups.setdefault(prefix + name, []).append(
                        (stamp, rel_dir + "/" + name, ts))
                for d in subdirs:
                    walk_folder(rel_dir + "/" + d, stamp + "/" + d,
                                prefix + d + "/", ts)

            for name in dirs:
                try:
                    ts = time.mktime(datetime.datetime.strptime(
                        name[:15], "%Y%m%d-%H%M%S").timetuple())
                except Exception:       # noqa: S112
                    continue
                walk_folder(vdir + "/" + name, name, "", ts)
            return groups
        return groups

    def _prune_empty_version_dirs(self, ep, rel_dir, root):
        try:
            _files, dirs = ep.list_dir_strict(rel_dir)
        except Exception:
            return
        for d in dirs:
            self._prune_empty_version_dirs(ep, rel_dir + "/" + d, root)
        try:
            files, dirs = ep.list_dir_strict(rel_dir)
            if rel_dir != root and not files and not dirs:
                ep.rmdir_rel(rel_dir)
        except Exception:
            pass

    def _purge_grouped_versions(self, ep, naming, days, min_count,
                                max_count):
        vdir = getattr(ep, "version_dir", config.SYNC_VERSION_DIR)
        if naming not in ("time_folder", "time_file"):
            return 0
        cutoff = time.time() - days * 86400 if days > 0 else 0
        groups = self._collect_version_groups(ep, naming, vdir)
        removed = 0
        for items in groups.values():
            items = sorted(items, key=lambda x: (x[2], x[0]))
            n = len(items)
            if days > 0:
                n_keep = sum(1 for it in items if it[2] >= cutoff)
                if min_count > 0:
                    n_keep = max(n_keep, min_count)
            else:
                n_keep = n
            if max_count > 0:
                n_keep = min(n_keep, max_count)
            n_keep = max(0, min(n_keep, n))
            for _stamp, rel, _ts in items[:n - n_keep]:
                try:
                    ep.delete_rel(rel)
                    removed += 1
                except Exception as e:  # noqa: BLE001
                    self._log("清理版本文件失败 %s：%s" % (rel, e))
        if naming == "time_folder":
            self._prune_empty_version_dirs(ep, vdir, vdir)
        return removed

    def _purge_endpoint_versions(self, ep, cutoff, naming="time_folder"):
        vdir = getattr(ep, "version_dir", config.SYNC_VERSION_DIR)
        if naming == "replace":
            return 0                        # FFS Replace 不保存 MaxAge
        if naming == "time_file":
            return self._purge_time_file_versions(ep, vdir, cutoff)
        try:
            _files, dirs = ep.list_dir_strict(vdir)
        except Exception:
            return 0                        # 没有版本目录（或读不到）→ 没什么可清
        removed = 0
        for name in dirs:
            try:
                ts = time.mktime(datetime.datetime.strptime(
                    name[:15], "%Y%m%d-%H%M%S").timetuple())
            except Exception:
                ts = None
            if ts is None or ts >= cutoff:
                continue
            try:
                self._purge_tree(ep, vdir + "/" + name)
                removed += 1
            except Exception as e:          # noqa: BLE001
                self._log("清理版本目录失败 %s：%s" % (name, e))
        return removed

    def _purge_time_file_versions(self, ep, vdir, cutoff):
        """TimeStamp [File]：从文件名里的 YYYYMMDD-HHMMSS 判断版本时间。"""
        import re
        pat = re.compile(r" (\d{8}-\d{6})(?:-\d+)?(?:\.[^.]*)?$")
        removed = [0]

        def walk(rel_dir):
            try:
                files, dirs = ep.list_dir_strict(rel_dir)
            except Exception:
                return
            for name, *_rest in files:
                m = pat.search(name)
                if not m:
                    continue
                try:
                    ts = time.mktime(datetime.datetime.strptime(
                        m.group(1), "%Y%m%d-%H%M%S").timetuple())
                except Exception:  # noqa: S112
                    continue
                if ts < cutoff:
                    try:
                        ep.delete_rel(rel_dir + "/" + name)
                        removed[0] += 1
                    except Exception as e:  # noqa: BLE001
                        self._log("清理旧版本文件失败 %s：%s" % (name, e))
            for name in dirs:
                walk(rel_dir + "/" + name)

        walk(vdir)
        return removed[0]

    def _purge_count_versions(self, ep, naming, max_count):
        """按原始相对路径分组，每组只保留最新 max_count 个版本。"""
        import re
        vdir = getattr(ep, "version_dir", config.SYNC_VERSION_DIR)
        if naming == "replace" or max_count <= 0:
            return 0
        groups = {}

        def walk_time_folder(rel_dir, stamp, prefix):
            try:
                files, dirs = ep.list_dir_strict(rel_dir)
            except Exception:
                return
            for name, *_rest in files:
                groups.setdefault(prefix + name, []).append(
                    (stamp, rel_dir + "/" + name))
            for d in dirs:
                walk_time_folder(rel_dir + "/" + d, stamp, prefix + d + "/")

        if naming == "time_folder":
            try:
                _files, dirs = ep.list_dir_strict(vdir)
            except Exception:
                return 0
            for name in dirs:
                if not re.match(r"^\d{8}-\d{6}", name):
                    continue
                walk_time_folder(vdir + "/" + name, name, "")
        elif naming == "time_file":
            pat = re.compile(r"^(.*) (\d{8}-\d{6})(?:-\d+)?(\.[^.]*)?$")

            def walk_time_file(rel_dir):
                try:
                    files, dirs = ep.list_dir_strict(rel_dir)
                except Exception:
                    return
                for name, *_rest in files:
                    m = pat.match(name)
                    if not m:
                        continue
                    orig = m.group(1) + (m.group(3) or "")
                    groups.setdefault(orig, []).append(
                        (m.group(2), rel_dir + "/" + name))
                for d in dirs:
                    walk_time_file(rel_dir + "/" + d)

            walk_time_file(vdir)
        else:
            return 0
        removed = 0
        for items in groups.values():
            items.sort(key=lambda x: x[0])
            for _stamp, rel in items[:-max_count]:
                try:
                    ep.delete_rel(rel)
                    removed += 1
                except Exception as e:      # noqa: BLE001
                    self._log("清理超额版本失败 %s：%s" % (rel, e))
        return removed

    def _purge_tree(self, ep, rel_dir):
        files, dirs = ep.list_dir_strict(rel_dir)
        for name, *_rest in files:
            ep.delete_rel(rel_dir + "/" + name)
        for name in dirs:
            self._purge_tree(ep, rel_dir + "/" + name)
        if not ep.rmdir_rel(rel_dir):
            raise SyncError("删除版本目录失败：%s" % rel_dir)

    def _retry(self, fn, stop_event=None):
        attempts = 1 + self._retry_count
        last = None
        for i in range(attempts):
            if stop_event is not None and stop_event.is_set():
                raise SyncCancelled("已停止")
            try:
                return fn()
            except (PlanStaleError, SyncCancelled, SyncError):
                raise
            except OSError as e:
                last = e
                if i + 1 >= attempts:
                    raise
                wait = config.RETRY_BACKOFF_S[min(i, len(config.RETRY_BACKOFF_S) - 1)]
                self._log("[重试] %s 失败（%s），%d 秒后再试" % (getattr(fn, "__name__", "复制"), e, wait))
                time.sleep(wait)
        raise last

    # ---------- 清理备份独有文件 ----------

    def cleanup_backup_only(self, job, targets, profiles=None, *, stop_event=None,
                            progress=None):
        """把备份端独有文件移到右端版本目录（显式操作；只用于 backup 模式）。

        targets: [(pair_id, rel), ...]。执行前会重新核实：源端现在没有、目标端还在。
        """
        job = config._clean_sync_job(job)
        if job is None:
            raise SyncError("同步配置无效")
        if job["variant"] != "backup":
            raise SyncError("「清理备份独有文件」只在备份模式下提供")
        targets = [(str(pid), str(rel)) for pid, rel in (targets or [])]
        pmap = _profile_map(profiles)
        for _jp in (job.get("profiles") or ()):
            if isinstance(_jp, dict) and _jp.get("name"):
                pmap.setdefault(_jp["name"], _jp)
        result = RunResult(total=len(targets))
        result.started_at = _now()
        if not targets:
            result.status = "done"
            result.end_reason = "finished"
            result.finished_at = _now()
            return result
        with self._task_lock(job) as (task_id, fin):
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-%d" % task_id
            writer = _BaselineBatch(self._db)
            pairs = {p["id"]: p for p in job["pairs"]}
            endpoints = {p["id"]: (
                _make_endpoint(p["left"], pmap, log=self._log,
                               timeout=self._ftp_timeout),
                _make_endpoint(p["right"], pmap, log=self._log,
                               timeout=self._ftp_timeout))
                         for p in job["pairs"]}
            vdir = config.expand_version_dir(
                job.get("version_dir", config.SYNC_VERSION_DIR))
            for _left_ep, _right_ep in endpoints.values():
                if hasattr(_left_ep, "version_dir"):
                    _left_ep.version_dir = vdir
                    _left_ep.version_skip = vdir.split("/")[0]
                if hasattr(_right_ep, "version_dir"):
                    _right_ep.version_dir = vdir
                    _right_ep.version_skip = vdir.split("/")[0]
                if job.get("long_paths"):
                    if hasattr(_left_ep, "enable_long_path"):
                        _left_ep.enable_long_path()
                    if hasattr(_right_ep, "enable_long_path"):
                        _right_ep.enable_long_path()
            stopped = False
            lock_handles = []
            try:
                if job.get("lock_directories"):
                    lock_handles = _acquire_local_locks(endpoints)
                done = 0
                for pair_id, rel in targets:
                    if stop_event is not None and stop_event.is_set():
                        stopped = True
                        break
                    try:
                        if pair_id not in pairs:
                            raise SyncError("目录对已不存在")
                        left, right = endpoints[pair_id]
                        l_now = left.stat(rel)
                        r_now = right.stat(rel)
                        if l_now is not None:
                            raise SyncError("源端现在有这个文件，已取消清理")
                        if r_now is None:
                            raise PlanStaleError("备份端文件已经不存在")
                        _dispose_endpoint(
                            right, rel, stamp,
                            job.get("version_naming", "time_folder"),
                            job.get("delete_mode", "version"))
                        writer.delete(pair_id, rel)
                        result.deleted += 1
                        if job.get("delete_mode", "version") == "version":
                            result.versioned += 1
                    except SyncCancelled:
                        stopped = True
                        break
                    except Exception as e:          # noqa: BLE001
                        result.failed += 1
                        result.errors.append({"pair_id": pair_id, "rel": rel,
                                              "error": str(e)})
                    done += 1
                    if progress is not None:
                        progress({"phase": "cleanup", "done": done, "total": len(targets),
                                  "current": rel})
            finally:
                writer.flush()
                for left_ep, right_ep in endpoints.values():
                    left_ep.close()
                    right_ep.close()
                _release_local_locks(lock_handles)
            if stopped:
                result.status = "stopped"
            elif result.failed:
                result.status = "partial" if result.deleted else "error"
            else:
                result.status = "done"
            result.end_reason = result.status
            fin.update({"total_seen": len(targets),
                        "done_count": result.deleted,
                        "failed_count": result.failed,
                        "status": "aborted" if result.status != "done" else "finished",
                        "end_reason": result.end_reason})
        result.finished_at = _now()
        return result


def _format_scan_errors(errors, side):
    if not errors:
        return ""
    head = "；".join("%s: %s" % (p, e) for p, e in errors[:3])
    more = " 等 %d 处" % len(errors) if len(errors) > 3 else ""
    return " [%s] %s%s" % (side, head, more)


def _baseline_dirty(base_row, left_side, right_side, tol):
    """这一条的基线要不要刷新（两端相对基线任一端变过 / 基线根本不存在）。"""
    if base_row is None:
        return True
    if not R.side_unchanged(left_side, base_row.get("l_size"),
                            base_row.get("l_mtime"), base_row.get("l_precision"), tol):
        return True
    if not R.side_unchanged(right_side, base_row.get("r_size"),
                            base_row.get("r_mtime"), base_row.get("r_precision"), tol):
        return True
    return False


def _row_from_entries(rel, l_entry, r_entry, last_action, l_hash=None, r_hash=None):
    return {
        "rel_path": rel,
        "l_size": l_entry.size if l_entry is not None else None,
        "l_mtime": l_entry.mtime if l_entry is not None else None,
        "l_precision": l_entry.precision if l_entry is not None else None,
        "r_size": r_entry.size if r_entry is not None else None,
        "r_mtime": r_entry.mtime if r_entry is not None else None,
        "r_precision": r_entry.precision if r_entry is not None else None,
        "l_file_id": l_entry.file_id if l_entry is not None else None,
        "r_file_id": r_entry.file_id if r_entry is not None else None,
        "l_hash": l_hash, "r_hash": r_hash, "last_action": last_action,
    }


def _row_from_item(item, last_action):
    return {
        "rel_path": item.rel,
        "l_size": item.l_size, "l_mtime": item.l_mtime, "l_precision": item.l_precision,
        "r_size": item.r_size, "r_mtime": item.r_mtime, "r_precision": item.r_precision,
        "l_file_id": item.l_file_id, "r_file_id": item.r_file_id,
        "l_hash": item.l_hash, "r_hash": item.r_hash, "last_action": last_action,
    }


def _equal_row_item(t):
    (pid, rel, ls, lm, lp, rs, rm, rp, lf, rf, dirty) = t
    return PlanItem(pid, rel, R.CAT_EQUAL, R.ACT_NONE, "",
                    l_size=ls, l_mtime=lm, l_precision=lp,
                    r_size=rs, r_mtime=rm, r_precision=rp,
                    l_file_id=lf, r_file_id=rf, baseline_dirty=dirty)


def _row_from_equal(t):
    (pid, rel, ls, lm, lp, rs, rm, rp, lf, rf, dirty) = t
    return {
        "rel_path": rel,
        "l_size": ls, "l_mtime": lm, "l_precision": lp,
        "r_size": rs, "r_mtime": rm, "r_precision": rp,
        "l_file_id": lf, "r_file_id": rf,
        "l_hash": None, "r_hash": None, "last_action": "equal",
    }
