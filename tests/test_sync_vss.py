# -*- coding: utf-8 -*-
"""VSS：管理员会话下用影子副本读取独占锁住的本地源文件。"""
import ctypes
import os

import pytest

import config
import state_db
import sync_core


def _is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _is_admin(), reason="VSS 需要管理员权限")


def test_vss_copies_exclusively_locked_source(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "a.dcm").write_bytes(b"VSS-CONTENT")
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(str(left / "a.dcm"), 0x80000000, 0, None, 3, 0x80, None)
    assert h not in (None, ctypes.c_void_p(-1).value)
    try:
        db = state_db.TransferStateDB(str(tmp_path / "state.db"))
        db.ensure_schema()
        eng = sync_core.SyncEngine(db, ftp_timeout=10)
        job = config._clean_sync_job({
            "id": "j-vss", "name": "vss", "variant": "backup",
            "compare": "time_size", "vss": True,
            "pairs": [{"id": "p-1",
                       "left": {"kind": "local", "path": str(left)},
                       "right": {"kind": "local", "path": str(right)}}]})
        plan = eng.build_plan(job)
        res = eng.execute(job, plan)
        assert res.status == "done" and res.copied == 1 and res.failed == 0
        assert (right / "a.dcm").read_bytes() == b"VSS-CONTENT"
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def test_vss_content_compare_reads_locked_source(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "a.dcm").write_bytes(b"VSS-CONTENT")
    (right / "a.dcm").write_bytes(b"RIGHT-SIDE!")
    for p in (left / "a.dcm", right / "a.dcm"):
        os.utime(p, (1000, 1000))
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(str(left / "a.dcm"), 0x80000000, 0, None, 3, 0x80, None)
    assert h not in (None, ctypes.c_void_p(-1).value)
    try:
        db = state_db.TransferStateDB(str(tmp_path / "state.db"))
        db.ensure_schema()
        eng = sync_core.SyncEngine(db, ftp_timeout=10)
        job = config._clean_sync_job({
            "id": "j-vss-c", "name": "vss-c", "variant": "backup",
            "compare": "content", "vss": True,
            "pairs": [{"id": "p-1",
                       "left": {"kind": "local", "path": str(left)},
                       "right": {"kind": "local", "path": str(right)}}]})
        plan = eng.build_plan(job)
        assert plan.items[0].action == sync_core.R.ACT_COPY_L2R
        res = eng.execute(job, plan)
        assert res.status == "done" and res.copied == 1 and res.failed == 0
        assert (right / "a.dcm").read_bytes() == b"VSS-CONTENT"
    finally:
        k.CloseHandle(ctypes.c_void_p(h))
