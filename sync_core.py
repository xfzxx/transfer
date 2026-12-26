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
import tempfile
import threading
import time
import uuid
from concurrent.futures import (FIRST_COMPLETED, ThreadPoolExecutor, as_completed,
                                wait)

import config
import ftp_client
import sync_rules as R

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
                R.ACT_RENAME_R, R.ACT_RENAME_L)
_NATIVE_PREC = {None: 0, "ns": 0, "s": 1, "min": 60}
_NATIVE_NO_TIME = sync_native.NO_TIME if sync_native is not None else -1

_MAX_HASH_READ = 1024 * 1024
_SCAN_PROGRESS_EVERY = 200
_LARGE_PLAN_FILES = 200000
_EQUAL_BASELINE_BULK = 100000
_LARGE_SQLITE_MEMORY = 500000   # 300k～50 万左右用内存 SQLite，省磁盘临时库
_MEDIUM_SCAN_LIMIT = 5000000     # 每侧最多收 500 万条到内存；超过则落二进制
_MEDIUM_PLAN_FILES = 12000000    # 无 baseline 时两侧合计 ≤1200 万走内存 raw 分类
_MEDIUM_BASELINE_PLAN_FILES = 600000  # 有 baseline 时只对 ≤60 万用内存路径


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
        fd, self.path = tempfile.mkstemp(prefix=".sync_equal_", suffix=".sqlite",
                                         dir=config.DATA_DIR)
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


class SyncPlan(object):
    __slots__ = ("job_token", "job", "_real_items", "_equal_rows", "_items_cache",
                 "pair_infos", "dirs_to_create",
                 "dirs_to_delete", "baseline_gone", "counts", "action_counts",
                 "created_at", "elapsed_s", "rev")

    def __init__(self, job_token, job, items, pair_infos, dirs_to_create,
                 baseline_gone, created_at, elapsed_s=0.0, dirs_to_delete=None,
                 equal_rows=None):
        self.job_token = job_token
        self.job = job
        self._real_items = items
        self._equal_rows = equal_rows or []
        self._items_cache = None
        self.pair_infos = pair_infos
        self.dirs_to_create = dirs_to_create
        self.dirs_to_delete = dirs_to_delete or {}
        self.baseline_gone = baseline_gone
        self.created_at = created_at
        self.elapsed_s = elapsed_s
        self.rev = 0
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
            limit = max(1, min(1000, int(limit)))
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
        self.root = os.path.abspath(ep.get("path") or "")
        self.profile = ""
        # UNC / 映射网络盘：扫描可并行，但跳过逐文件 file id 的 os.stat（SMB 往返太贵）
        self.fs_remote = _is_network_path(self.root)

    def describe(self):
        return "本地 " + self.root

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

    def stat(self, rel):
        p = self.child_path(rel)
        try:
            st = os.stat(p, follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError as e:
            raise SyncError("读取文件属性失败：%s（%s）" % (p, e)) from e
        if not stat.S_ISREG(st.st_mode):
            return None
        return Entry(rel, st.st_size, int(st.st_mtime), "s", _file_id_of(st))

    def scan(self, flt=None, stop_event=None, progress=None, workers=1):
        """递归扫描本地目录。不跟随符号链接/目录联接；保留名跳过。"""
        if sync_native is not None and hasattr(sync_native, "scan_local"):
            try:
                return self._scan_native(flt, stop_event, progress, workers)
            except SyncCancelled:
                raise
            except Exception:
                pass                         # 原生扫描异常 → 退回 Python 扫描
        if workers and int(workers) > 1 and self.fs_remote:
            return _scan_parallel(self, flt, stop_event, progress, workers)
        res = ScanResult()
        root = self.root
        stack = [(root, "")]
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
                if R.is_reserved_name(name):
                    res.reserved += 1
                    continue
                rel = name if not rel_dir else rel_dir + "/" + name
                try:
                    if de.is_symlink():
                        res.links += 1
                        continue
                    if de.is_dir(follow_symlinks=False):
                        # junction 只可能是目录；文件不用逐个 lstat（这一下原来每文件都要付）
                        if _is_junction(de.path):
                            res.links += 1
                            continue
                        res.dirs.add(rel)
                        stack.append((de.path, rel))
                        continue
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
            config.SYNC_VERSION_DIR, config.SYNC_TMP_TAG, config.SYNC_PART_SUFFIX)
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

    def scan_stream_file(self, workers=1, collect_limit=0, progress=None):
        """原生扫描到临时二进制文件（供大计划流式落 SQLite；小计划再读回）。"""
        fd, path = tempfile.mkstemp(prefix=".sync_scan_", suffix=".bin",
                                    dir=config.DATA_DIR)
        os.close(fd)
        try:
            def _run():
                try:
                    box["raw"] = sync_native.scan_local(
                        self.root, max(1, min(int(workers or 1), 8)),
                        config.SYNC_VERSION_DIR, config.SYNC_TMP_TAG,
                        config.SYNC_PART_SUFFIX, path, int(collect_limit or 0))
                except BaseException as exc:      # noqa: BLE001
                    box["err"] = exc
            box = {}
            if progress is not None and hasattr(sync_native, "scan_status"):
                th = threading.Thread(target=_run, daemon=True)
                th.start()
                while th.is_alive():
                    th.join(0.2)
                    if th.is_alive():
                        try:
                            files_n, bytes_n = sync_native.scan_status()
                            progress({"files": int(files_n), "bytes": int(bytes_n)})
                        except Exception:
                            pass
                if "err" in box:
                    raise box["err"]
                raw = box["raw"]
            else:
                _run()
                if "err" in box:
                    raise box["err"]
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
                files_n, bytes_n = sync_native.scan_status()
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

    def hash_file(self, entry):
        h = hashlib.sha256()
        path = self.child_path(entry.rel)
        with open(path, "rb") as f:
            while True:
                chunk = f.read(_MAX_HASH_READ)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()

    def move_to_version(self, rel, stamp):
        """把 rel 移到 `root/.transfer_versions/<stamp>/<rel>`；返回版本相对路径。"""
        src = self.child_path(rel)
        for n in range(0, 1000):
            vrel = config.SYNC_VERSION_DIR + "/" + R.version_rel_path(stamp, rel, n)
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
        os.remove(self.child_path(rel))

    def ensure_dir(self, rel_dir):
        if not rel_dir:
            return
        os.makedirs(self.child_path(rel_dir), exist_ok=True)

    def fill_file_id(self, entry):
        """需要时才 os.stat 取稳定 file id（Windows 的 DirEntry.stat 没有 st_ino）。"""
        try:
            st = os.stat(self.child_path(entry.rel), follow_symlinks=False)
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
        self._timeout = timeout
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
                if R.is_reserved_name(name):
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
                if R.is_reserved_name(name):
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

    def move_to_version(self, rel, stamp):
        conn = self._get_conn()
        for n in range(0, 1000):
            vrel = config.SYNC_VERSION_DIR + "/" + R.version_rel_path(stamp, rel, n)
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
        self._timeout = timeout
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
            client.connect(
                hostname=host,
                port=int(self.profile.get("port") or 22),
                username=self.profile.get("user") or "",
                password=self.profile.get("password") or "",
                timeout=self._timeout, banner_timeout=self._timeout,
                auth_timeout=self._timeout,
                allow_agent=False, look_for_keys=False)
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
            if R.is_reserved_name(name):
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

    def move_to_version(self, rel, stamp):
        sftp = self._get_conn()
        for n in range(0, 1000):
            vrel = config.SYNC_VERSION_DIR + "/" + R.version_rel_path(stamp, rel, n)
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
            if R.is_reserved_name(name):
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
            if R.is_reserved_name(name):
                reserved += 1
                continue
            rel = name if not rel_dir else rel_dir + "/" + name
            if flt is not None and not R.passes_filter(rel, size, mnorm, flt):
                continue
            entries.append((rel, size, mnorm, mprec or "s"))
        for name in dirs:
            if R.is_reserved_name(name):
                reserved += 1
                continue
            rel = name if not rel_dir else rel_dir + "/" + name
            subdirs.append(rel)
        return entries, subdirs, reserved, links

    sftp = ep._get_conn()
    attrs = sftp.listdir_attr(ep._abs(rel_dir))
    for a in attrs:
        name = a.filename
        if R.is_reserved_name(name):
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
    """批量写基线：攒够 config.DB_BATCH_SIZE 条或收尾时一次事务提交。"""

    def __init__(self, db):
        self._db = db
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
        if self._pending >= config.DB_BATCH_SIZE:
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
        job = config._clean_sync_job(job)
        if job is None:
            raise SyncError("同步配置无效")
        self._check_variant(job)
        if not job["pairs"]:
            raise SyncError("请先添加目录对")
        pmap = _profile_map(profiles)
        t0 = time.time()
        items, pair_infos, dirs_to_create, baseline_gone = [], [], {}, {}
        dirs_to_delete = {}
        equal_rows = _EqualRows()
        with self._compare_guard() as (task_id, fin):
            for idx, pair in enumerate(job["pairs"]):
                if stop_event is not None and stop_event.is_set():
                    raise SyncCancelled("已停止")
                one = self._plan_pair(job, pair, idx, pmap, stop_event, progress,
                                      equal_rows=equal_rows)
                items.extend(one["items"])
                if one["dirs"]:
                    dirs_to_create[pair["id"]] = one["dirs"]
                if one.get("dirs_delete"):
                    dirs_to_delete[pair["id"]] = one["dirs_delete"]
                if one["gone"]:
                    baseline_gone[pair["id"]] = one["gone"]
                pair_infos.append(one["info"])
                fin["total_seen"] = len(items)
        plan = SyncPlan(job_token(job), job, items, pair_infos, dirs_to_create,
                        baseline_gone, _now(), elapsed_s=round(time.time() - t0, 3),
                        dirs_to_delete=dirs_to_delete, equal_rows=equal_rows)
        self._log("对比完成：%d 项（%s）" % (
            len(items), ", ".join("%s=%d" % (R.CATEGORY_LABELS.get(k, k), v)
                                  for k, v in sorted(plan.counts.items()))))
        return plan

    def _plan_pair(self, job, pair, idx, pmap, stop_event, progress,
                   equal_rows=None):
        left = _make_endpoint(pair["left"], pmap, log=self._log,
                              timeout=self._ftp_timeout)
        right = _make_endpoint(pair["right"], pmap, log=self._log,
                               timeout=self._ftp_timeout)
        try:
            left.validate()
            right.validate()
            if (left.kind == "local" and right.kind == "local"
                    and sync_native is not None
                    and hasattr(sync_native, "scan_local")):
                return self._plan_pair_local_stream(
                    job, pair, idx, left, right, stop_event, progress,
                    equal_rows=equal_rows)
            try:
                baseline = self._db.load_sync_state(pair["id"]) if self._db else {}
            except Exception as e:
                raise SyncError("读取同步基线失败：%s" % e) from e
            flt = R.build_filter(job)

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
        flt = R.build_filter(job)

        def _lprog(d, _idx=idx):
            if progress is not None:
                progress({"phase": "scan", "pair": _idx, "side": "left", **d})

        def _rprog(d, _idx=idx):
            if progress is not None:
                progress({"phase": "scan", "pair": _idx, "side": "right", **d})

        scan_workers = max(1, min(int(job.get("threads") or 1) * 2, 8))
        has_base = bool(self._db is not None
                        and self._db.has_sync_state(pair["id"]))
        raw_ok = (job.get("compare") in ("time_size", "size")
                  and job.get("variant") in ("backup", "mirror", "update", "two-way")
                  and sync_native is not None)
        scan_limit = (_MEDIUM_SCAN_LIMIT if raw_ok
                      else _MEDIUM_BASELINE_PLAN_FILES // 2)
        lscan = left.scan_stream_file(scan_workers, scan_limit, progress=_lprog)
        try:
            rscan = right.scan_stream_file(scan_workers, scan_limit, progress=_rprog)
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
            use_memory = (not lscan.get("spilled") and not rscan.get("spilled")
                          and nleft + nright <= _MEDIUM_PLAN_FILES)
            if (use_memory and nleft + nright > _MEDIUM_BASELINE_PLAN_FILES
                    and has_base and not raw_ok):
                use_memory = False
            if use_memory:
                try:
                    baseline = self._db.load_sync_state(pair["id"]) if self._db else {}
                except Exception as e:
                    raise SyncError("读取同步基线失败：%s" % e) from e
                if (nleft + nright > _LARGE_PLAN_FILES
                        and raw_ok
                        and job.get("compare") in ("time_size", "size")
                        and job.get("variant") in ("backup", "mirror",
                                                   "update", "two-way")
                        and sync_native is not None):
                    (pair_items, pair_dirs, gone, pair_dirs_del,
                     pair_equal) = self._build_pair_items_mem(
                        job, pair, left, right, lscan, rscan, flt, stop_event,
                        progress, equal_rows=equal_rows, baseline=baseline)
                    return {
                        "items": pair_items, "dirs": pair_dirs, "gone": gone,
                        "dirs_delete": pair_dirs_del, "equal_rows": pair_equal,
                        "info": {
                            "pair_id": pair["id"],
                            "left": pair["left"], "right": pair["right"],
                            "files_left": nleft, "files_right": nright,
                            "baseline_rows": 0,
                            "dirs_to_create": len(pair_dirs),
                        },
                    }
                lres = left.result_from_list(lscan, flt, stop_event, _lprog)
                rres = right.result_from_list(rscan, flt, stop_event, _rprog)
                (pair_items, pair_dirs, gone, pair_dirs_del,
                 pair_equal) = self._build_pair_items(
                    job, pair, left, right, baseline, lres, rres, stop_event,
                    progress, equal_rows=equal_rows,
                    fill_ids=(nleft + nright <= _LARGE_PLAN_FILES))
                return {
                    "items": pair_items, "dirs": pair_dirs, "gone": gone,
                    "dirs_delete": pair_dirs_del, "equal_rows": pair_equal,
                    "info": {
                        "pair_id": pair["id"],
                        "left": pair["left"], "right": pair["right"],
                        "files_left": len(lres.files),
                        "files_right": len(rres.files),
                        "baseline_rows": len(baseline),
                        "dirs_to_create": len(pair_dirs),
                    },
                }
            # 大计划：流式写 SQLite，按 (pair, rel) 与 baseline 合并分类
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

    def _build_pair_items_large(self, job, pair, left, right, lscan, rscan,
                                flt, stop_event, lprog, rprog, progress=None,
                                equal_rows=None):
        """大计划流式分类：扫描二进制 → 临时 SQLite → 与基线 JOIN，逐行建 PlanItem/equal 行。"""
        mode = job["compare"]
        tol = job["mtime_tolerance_s"]
        variant = job["variant"]
        allow_delete = job["allow_delete"]
        equal_rows = [] if equal_rows is None else equal_rows
        if int(lscan.get("count") or 0) + int(rscan.get("count") or 0) <= _LARGE_SQLITE_MEMORY:
            work_path = None
            conn = sqlite3.connect(":memory:")
        else:
            fd, work_path = tempfile.mkstemp(prefix=".sync_large_", suffix=".sqlite",
                                             dir=config.DATA_DIR)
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
            if job["sync_empty_dirs"]:
                ancestors = set()
                for (r,) in conn.execute("SELECT rel FROM l"):
                    parts = r.split("/")
                    for i in range(1, len(parts)):
                        ancestors.add("/".join(parts[:i]))
                for d in sorted(l_dirs):
                    if d not in ancestors and d not in r_dirs:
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
                if (nat is not None and cat == R.CAT_EQUAL
                        and lhash is None and rhash is None and not reason):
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
        if job["sync_empty_dirs"]:
            ancestors = set()
            for rel in lres.files:
                parts = rel.split("/")
                for i in range(1, len(parts)):
                    ancestors.add("/".join(parts[:i]))
            for d in sorted(lres.dirs):
                if d in ancestors:
                    continue
                if d not in rres.dirs:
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
            for rel, e in sorted(entries.items()):
                if rel in baseline or rel in used_new:
                    continue
                same_time = (e.size == base_size and e.mtime == base_mtime)
                same_id = bool(base_file_id and e.file_id
                               and e.file_id == base_file_id)
                if same_time or same_id:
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
            if not self._same_content(left, right, l_new, r_old):
                continue
            old_item, new_item = by_rel.get(old_rel), by_rel.get(new_rel)
            if old_item is None or new_item is None:
                continue
            old_item.action = R.ACT_RENAME_R
            old_item.new_rel = new_rel
            old_item.new_side = l_new.side()
            old_item.reason = "检测到左端重命名（内容一致）"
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
                if not self._same_content(left, right, l_old, r_new):
                    continue
                old_item, new_item = by_rel.get(old_rel), by_rel.get(new_rel)
                if old_item is None or new_item is None:
                    continue
                old_item.action = R.ACT_RENAME_L
                old_item.new_rel = new_rel
                old_item.new_side = r_new.side()
                old_item.reason = "检测到右端重命名（内容一致）"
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

    # ---------- 执行 ----------

    def execute(self, job, plan, profiles=None, *, stop_event=None, progress=None):
        job = config._clean_sync_job(job)
        if job is None:
            raise SyncError("同步配置无效")
        self._check_variant(job)
        if plan is None:
            raise SyncError("还没有对比结果")
        if plan.job_token != job_token(job):
            raise SyncError("设置已变化，请重新对比后再开始同步")
        pmap = _profile_map(profiles)
        result = RunResult(total=plan.total())
        result.started_at = _now()
        result.bytes_total = sum(
            (it.l_size or 0) for it in plan.real_items if it.action == R.ACT_COPY_L2R)
        result.bytes_total += sum(
            (it.r_size or 0) for it in plan.real_items if it.action == R.ACT_COPY_R2L)
        result.bytes_total += sum(
            (it.l_size or 0) + (it.r_size or 0)
            for it in plan.real_items if it.action == R.ACT_KEEP_BOTH)

        with self._task_lock(job) as (task_id, fin):
            fin["total_seen"] = plan.total()
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-%d" % task_id
            writer = _BaselineBatch(self._db)
            pairs = {p["id"]: p for p in job["pairs"]}
            endpoints = {}
            for p in job["pairs"]:
                endpoints[p["id"]] = (
                    _make_endpoint(p["left"], pmap, log=self._log,
                                   timeout=self._ftp_timeout),
                    _make_endpoint(p["right"], pmap, log=self._log,
                                   timeout=self._ftp_timeout))
            stopped = False
            try:
                # 基线里「两端都没了」的行：直接清掉
                for pair_id, rels in plan.baseline_gone.items():
                    for rel in rels:
                        writer.delete(pair_id, rel)

                # 无动作 / 相同 / 跳过：标状态；相同但基线脏的刷新基线
                work = []
                for it in plan.real_items:
                    if it.action in (R.ACT_COPY_L2R, R.ACT_COPY_R2L,
                                     R.ACT_DELETE_L, R.ACT_DELETE_R,
                                     R.ACT_KEEP_BOTH, R.ACT_RENAME_R,
                                     R.ACT_RENAME_L):
                        work.append(it)
                        continue
                    it.status = "skipped"
                    result.skipped += 1
                    if it.category == R.CAT_EQUAL and it.baseline_dirty:
                        writer.upsert(it.pair_id, _row_from_item(it, "equal"))
                if plan._equal_rows:
                    result.skipped += len(plan._equal_rows)
                    if (len(plan._equal_rows) > _EQUAL_BASELINE_BULK
                            and hasattr(self._db, "upsert_sync_equal_rows")):
                        writer.flush()
                        drows = (plan._equal_rows.iter_dirty()
                                 if hasattr(plan._equal_rows, "iter_dirty")
                                 else (t for t in plan._equal_rows if t[10]))
                        self._db.upsert_sync_equal_rows(drows)
                    else:
                        for t in plan._equal_rows:
                            if t[10]:
                                writer.upsert(t[0], _row_from_equal(t))

                # 先写入类（复制），后删除类 —— 少一个「删了还没补」的窗口
                ordered = [it for it in work if it.action in (R.ACT_COPY_L2R, R.ACT_COPY_R2L)]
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
                    it.status = "failed"
                    it.error = str(exc)
                    result.failed += 1
                    result.errors.append({"pair_id": it.pair_id, "rel": it.rel,
                                          "error": str(exc)})
                    self._log("[失败] %s：%s" % (it.rel, exc))

                def _run_serial(items_):
                    nonlocal done_n, stopped
                    for it in items_:
                        if stop_event is not None and stop_event.is_set():
                            stopped = True
                            break
                        if pairs.get(it.pair_id) is None:
                            _fail(it, SyncError("目录对已不存在"))
                        else:
                            left, right = endpoints[it.pair_id]
                            try:
                                out = self._run_item(job, it, left, right, stamp,
                                                     stop_event)
                                self._apply_outcome(it, out, writer, result)
                            except SyncCancelled:
                                stopped = True
                                break
                            except Exception as e:      # noqa: BLE001
                                _fail(it, e)
                        done_n += 1
                        _report(it)

                # 并发只对「本地↔本地 的复制」生效（LocalEndpoint 无状态，可共享）；
                # FTP 端点持有连接，仍按顺序走。删除永远在复制之后、串行。
                workers = max(1, min(int(job.get("threads") or 1), 8))
                parallel, serial = [], []
                for it in ordered:
                    if it.action in (R.ACT_COPY_L2R, R.ACT_COPY_R2L):
                        parallel.append(it)
                    else:
                        serial.append(it)
                # 原生批量复制：只处理「本地↔本地、计划时目标不存在」的新文件（覆盖/版本/删除仍走通用路径）
                if (sync_native is not None
                        and hasattr(sync_native, "copy_new_files")
                        and parallel and not stopped):
                    eligible = []
                    for it in parallel:
                        eps = endpoints.get(it.pair_id)
                        if not eps:
                            continue
                        lep, rep = eps
                        if lep.kind != "local" or rep.kind != "local":
                            continue
                        if (it.action == R.ACT_COPY_L2R and it.r_size is None
                                and it.l_size is not None and it.l_mtime is not None):
                            src = lep.child_path(it.rel)
                            dst = rep.child_path(it.rel)
                            eligible.append((it, src, dst, it.l_size, it.l_mtime, "l"))
                        elif (it.action == R.ACT_COPY_R2L and it.l_size is None
                                and it.r_size is not None and it.r_mtime is not None):
                            src = rep.child_path(it.rel)
                            dst = lep.child_path(it.rel)
                            eligible.append((it, src, dst, it.r_size, it.r_mtime, "r"))
                    devs = {}
                    for start in range(0, len(eligible), 200):
                        if stop_event is not None and stop_event.is_set():
                            break
                        chunk = eligible[start:start + 200]
                        for d in {os.path.dirname(c[2]) for c in chunk}:
                            try:
                                os.makedirs(d, exist_ok=True)
                            except Exception:
                                pass
                        try:
                            nres = sync_native.copy_new_files(
                                [(c[1], c[2], int(c[3]), int(c[4])) for c in chunk],
                                workers, config.SYNC_TMP_TAG)
                        except Exception:
                            break
                        for c, r in zip(chunk, nres, strict=False):
                            it, _src, _dst, _sz, _mt, side = c
                            code, size, mtime, fid = r
                            if code != 0:
                                continue        # 目标已出现/源变了/失败 → 留给通用路径重验
                            if fid:
                                k = (it.pair_id, side)
                                if k not in devs:
                                    troot = (endpoints[it.pair_id][1].root
                                             if side == "l"
                                             else endpoints[it.pair_id][0].root)
                                    try:
                                        devs[k] = os.stat(troot).st_dev
                                    except Exception:
                                        devs[k] = None
                                if devs[k] is None:
                                    fid = None
                                else:
                                    fid = "%d:%s" % (devs[k],
                                                     str(fid).rsplit(":", 1)[-1])
                            new_entry = Entry(it.rel, size, mtime, "s", fid or None)
                            if side == "l":
                                src_entry = Entry(it.rel, it.l_size, it.l_mtime,
                                                  it.l_precision or "s", it.l_file_id)
                                row = _row_from_entries(it.rel, src_entry, new_entry,
                                                        it.action, it.l_hash, it.r_hash)
                            else:
                                src_entry = Entry(it.rel, it.r_size, it.r_mtime,
                                                  it.r_precision or "s", it.r_file_id)
                                row = _row_from_entries(it.rel, new_entry, src_entry,
                                                        it.action, it.l_hash, it.r_hash)
                            out = {"copied": 1, "bytes": size, "versioned": 0,
                                   "deleted": 0, "upsert": row}
                            self._apply_outcome(it, out, writer, result)
                            done_n += 1
                            _report(it)
                    parallel = [it for it in parallel if it.status == "pending"]
                ordered = parallel + serial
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
                    if not stopped:
                        _run_serial(serial)
                else:
                    _run_serial(ordered)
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
                right.move_to_version(item.rel, stamp)
                out["versioned"] += 1
            new = self._retry(
                lambda: self._copy_payload(job, left, right, item, l_now, tol),
                stop_event)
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
                left.move_to_version(item.rel, stamp)
                out["versioned"] += 1
            new = self._retry(
                lambda: self._copy_payload(job, right, left, item, r_now, tol),
                stop_event)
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
            right.move_to_version(item.rel, stamp)
            out["delete"] = item.rel
            out["deleted"] = 1
            out["versioned"] = 1
            return out
        if action == R.ACT_DELETE_L:
            l_now = left.stat(item.rel)
            r_now = right.stat(item.rel)
            self._assert_planned(item, l_now, r_now, tol)
            if l_now is None:
                raise PlanStaleError("源文件已经不存在，请重新对比")
            left.move_to_version(item.rel, stamp)
            out["delete"] = item.rel
            out["deleted"] = 1
            out["versioned"] = 1
            return out
        if action == R.ACT_KEEP_BOTH:
            return self._keep_both(job, item, left, right, stamp, stop_event)
        if action in (R.ACT_RENAME_R, R.ACT_RENAME_L):
            return self._rename_follow(job, item, left, right, stop_event)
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
        result.deleted += out.get("deleted", 0)
        result.renamed += out.get("renamed", 0)
        result.versioned += out.get("versioned", 0)
        result.bytes_done += out.get("bytes", 0)
        item.status = "done"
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
        src_path = src.child_path(rel)
        dst_path = dst.child_path(rel)
        parent = os.path.dirname(dst_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = os.path.join(parent or ".", config.SYNC_TMP_TAG + uuid.uuid4().hex +
                           "." + os.path.basename(dst_path))
        try:
            shutil.copy2(src_path, tmp, follow_symlinks=False)
            if os.path.getsize(tmp) != src_now.size:
                raise SyncError("复制字节数不符：%s" % rel)
            again = src.stat(rel)
            if again is None or not R.side_unchanged(
                    again.side(), src_now.size, src_now.mtime, src_now.precision, tol):
                raise PlanStaleError("复制过程中源文件发生变化：%s" % rel)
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

    def _copy_local_to_ftp(self, job, src, dst, item, src_now, tol):
        # 目标端若原来有文件，_run_item 已经把它移到版本目录了；这里直接原子上传。
        new = dst.put_local(src.child_path(item.rel), item.rel, src_now.size)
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

    def _copy_within_endpoint(self, ep, src_rel, dst_rel, expected_size):
        """同一端点内复制（为「保留两份」把右端原内容另存一份）。返回目标 Entry。"""
        if ep.kind == "local":
            src = ep.child_path(src_rel)
            dst = ep.child_path(dst_rel)
            parent = os.path.dirname(dst)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp = os.path.join(parent or ".", config.SYNC_TMP_TAG +
                               uuid.uuid4().hex + "." + os.path.basename(dst))
            try:
                shutil.copy2(src, tmp, follow_symlinks=False)
                if os.path.getsize(tmp) != expected_size:
                    raise SyncError("复制字节数不符：%s" % dst_rel)
                os.replace(tmp, dst)
                tmp = None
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
            fd, tmp_path = tempfile.mkstemp(prefix="sync-copy-", suffix=".bin",
                                            dir=config.DATA_DIR)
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
        r_copy = self._copy_within_endpoint(right, item.rel, c_rel, r_now.size)
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        # 2) 右端原名版本化 → 左端原名复制过去
        right.move_to_version(item.rel, stamp)
        new_r = self._copy_payload(job, left, right, item, l_now, tol)
        if stop_event is not None and stop_event.is_set():
            raise SyncCancelled("已停止")
        # 3) 右端副本 → 左端，让两端都保留两份
        fake = PlanItem(item.pair_id, c_rel, R.CAT_LEFT_ONLY, R.ACT_COPY_L2R)
        new_l_c = self._copy_payload(job, right, left, fake, r_copy, tol)
        return {
            "copied": 1, "deleted": 0, "versioned": 1,
            "bytes": l_now.size + r_now.size, "upsert": None, "delete": None,
            "upserts": [
                _row_from_entries(item.rel, l_now, new_r, item.action,
                                  item.l_hash, item.r_hash),
                _row_from_entries(c_rel, new_l_c, r_copy, "conflict_copy",
                                  None, None),
            ],
        }

    def _rename_follow(self, job, item, left, right, stop_event):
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
        self._log("[改名] %s → %s" % (item.rel, new_rel))
        return {
            "copied": 0, "deleted": 0, "renamed": 1, "versioned": 0, "bytes": 0,
            "upsert": None, "delete": item.rel,
            "upserts": [_row_from_entries(new_rel, l_new, r_new, item.action,
                                          item.l_hash, item.r_hash)],
        }

    def _purge_old_versions(self, job, endpoints):
        days = int(job.get("version_keep_days") or 0)
        if days <= 0:
            return 0
        cutoff = time.time() - days * 86400
        removed = 0
        for _pid, (left, right) in endpoints.items():
            for ep in (left, right):
                try:
                    removed += self._purge_endpoint_versions(ep, cutoff)
                except Exception as e:      # noqa: BLE001
                    self._log("清理版本目录失败：%s" % e)
        return removed

    def _purge_endpoint_versions(self, ep, cutoff):
        try:
            _files, dirs = ep.list_dir_strict(config.SYNC_VERSION_DIR)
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
                self._purge_tree(ep, config.SYNC_VERSION_DIR + "/" + name)
                removed += 1
            except Exception as e:          # noqa: BLE001
                self._log("清理版本目录失败 %s：%s" % (name, e))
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
            stopped = False
            try:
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
                        right.move_to_version(rel, stamp)
                        writer.delete(pair_id, rel)
                        result.deleted += 1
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
