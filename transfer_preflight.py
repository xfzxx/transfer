# -*- coding: utf-8 -*-
"""传输预检（试运行）：只扫描、不传任何字节，先把结果给用户看。

支持本地 / 共享（UNC）源；FTP 源请直接开始传输（边扫边传，不提供预检）。
读取状态库判重记录判定「已传过可跳过」；目标为本地时额外核对目标文件存在/大小、
统计将覆盖、目标剩余空间。不改状态库、不抢任务锁、不写 UX 状态。
"""
import os
import shutil
import time

import config
import transfer_policy

_SKIP_IDX = getattr(config, "SKIP_STATE_IDX", {})


def _parse_extensions(raw_filter):
    raw = (raw_filter or "").strip()
    if not raw:
        return None
    exts = set()
    for ext in raw.split(","):
        ext = ext.strip().lower()
        if not ext:
            continue
        if not ext.startswith("."):
            ext = "." + ext
        exts.add(ext)
    return exts or None


def _skip_by_state(states, src_path, dst_path, size, precision, mtime, mode):
    if not states:
        return False
    st = states.get(src_path)
    if st is None:
        return False
    try:
        def g(name):
            i = _SKIP_IDX[name]
            return st[i]
        if g("status") != "done":
            return False
        if g("src_size") != size:
            return False
        if g("mtime_precision") != precision or g("src_mtime") != mtime:
            return False
        if g("dst_path") != dst_path:
            return False
        if mode == "move" and not g("src_deleted") and os.path.exists(src_path):
            return False
        try:
            if os.path.getsize(dst_path) != size:
                return False
        except OSError:
            return False
        return True
    except Exception:                                  # noqa: BLE001
        return False


def run_preflight(params, db=None, progress=None, cancel=None):
    """执行预检。params 为 dict（与传输页变量对应）。返回结果 dict。"""
    started = time.time()
    params = params or {}
    src_type = str(params.get("source_type") or "local")
    src = str(params.get("source_path") or "").strip()
    dst_type = str(params.get("dest_type") or "local")
    dst = str(params.get("dest_path") or "").strip()
    flatten = bool(params.get("flatten"))
    mode = str(params.get("transfer_mode") or "copy")
    raw_filter = str(params.get("file_filter") or "")
    min_age = transfer_policy.parse_min_age_minutes(params.get("min_file_age_min"))
    note = ""

    def fail(msg):
        return {"ok": False, "error": msg, "elapsed_s": round(time.time() - started, 2)}

    if src_type not in ("local", "share"):
        return fail("FTP 源暂不支持预检：FTP 是边扫边传，请直接点「开始传输」。")
    if not src:
        return fail("请先填写源文件/文件夹")
    if not os.path.exists(src):
        return fail("源不存在：%s" % src)
    if dst_type == "local":
        if not dst:
            return fail("请先填写目标文件夹")
        if not os.path.isdir(dst):
            return fail("目标文件夹不存在：%s" % dst)
    if (params.get("date_template") or "").strip():
        note = "预检按全量扫描（不套用日期分层同步点）；实际传输会按日期模板剪枝。"

    extensions = _parse_extensions(raw_filter)
    states = None
    if db is not None and config._STATE_DB_ENABLED and src_type in ("local", "share"):
        try:
            states = db.load_skip_states(src)
        except Exception:                              # noqa: BLE001
            states = None

    total_files = total_bytes = 0
    skip_files = skip_bytes = 0
    unstable_files = unstable_bytes = 0
    overwrite_files = 0
    error_files = 0
    error_samples = []
    transfer_files = transfer_bytes = 0
    scanned_dirs = 0
    canceled = False

    def _iter_files():
        if os.path.isfile(src):
            yield src, "", os.path.basename(src)
            return
        for dirpath, dirs, filenames in os.walk(src):
            if cancel is not None and cancel.is_set():
                break
            rel_dir = os.path.relpath(dirpath, src)
            if rel_dir == ".":
                rel_dir = ""
            for fname in filenames:
                yield os.path.join(dirpath, fname), rel_dir, fname

    now = time.time()
    for idx, (full, rel_dir, fname) in enumerate(_iter_files(), 1):
        if cancel is not None and cancel.is_set():
            canceled = True
            break
        if not config._match_filter(full, extensions):
            continue
        try:
            precision, size, mtime = config._stat_for_state(full)
        except Exception:                              # noqa: BLE001
            precision, size, mtime = None, None, None
        if precision is None:
            error_files += 1
            if len(error_samples) < 5:
                error_samples.append(full)
            total_files += 1
            continue
        total_files += 1
        total_bytes += int(size or 0)
        mtime_s = (mtime / 1000000000.0) if (precision == "ns" and mtime is not None) else mtime
        if not transfer_policy.is_file_stable(mtime_s, now, min_age):
            unstable_files += 1
            unstable_bytes += int(size or 0)
            continue
        target = ""
        if dst_type == "local":
            try:
                if flatten or os.path.isfile(src):
                    target = os.path.join(dst, fname)
                elif rel_dir:
                    target = os.path.join(dst, rel_dir, fname)
                else:
                    target = os.path.join(dst, fname)
            except Exception:                          # noqa: BLE001
                target = os.path.join(dst, fname)
            if _skip_by_state(states, full, target, size, precision, mtime, mode):
                skip_files += 1
                skip_bytes += int(size or 0)
                continue
            if os.path.exists(target):
                overwrite_files += 1
        transfer_files += 1
        transfer_bytes += int(size or 0)
        if progress is not None and (idx % 200 == 0 or time.time() - started < 0.2):
            try:
                progress({"files": total_files, "bytes": total_bytes})
            except Exception:                          # noqa: BLE001
                pass
        if scanned_dirs >= 0 and idx % 500 == 0 and cancel is not None and cancel.is_set():
            canceled = True
            break

    free_bytes = None
    insufficient = False
    if dst_type == "local":
        try:
            free_bytes = int(shutil.disk_usage(dst).free)
            insufficient = transfer_bytes > free_bytes
        except Exception:                              # noqa: BLE001
            free_bytes = None
    else:
        note = (note + " " if note else "") + "目标为 FTP：不核对远端已存在文件，预检按全部待传统计。"

    return {
        "ok": True,
        "canceled": bool(canceled),
        "source": src, "dest": dst, "source_type": src_type, "dest_type": dst_type,
        "scanned_files": total_files, "scanned_bytes": total_bytes,
        "transfer_files": transfer_files, "transfer_bytes": transfer_bytes,
        "skip_files": skip_files, "skip_bytes": skip_bytes,
        "unstable_files": unstable_files, "unstable_bytes": unstable_bytes,
        "overwrite_files": overwrite_files,
        "error_files": error_files, "error_samples": error_samples,
        "min_age_min": min_age,
        "free_bytes": free_bytes, "insufficient_space": bool(insufficient),
        "note": note.strip(),
        "elapsed_s": round(time.time() - started, 2),
    }
