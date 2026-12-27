# -*- coding: utf-8 -*-
"""CopyFilePermissions：本地复制后目标 DACL 与源一致（Windows）。"""
import os
import subprocess

import pytest

import config
import state_db
import sync_core


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows ACL")


def test_copy_permissions_copies_dacl(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    src = left / "a.dcm"
    src.write_bytes(b"ACL-DATA")
    icacls = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32", "icacls.exe")
    r = subprocess.run([icacls, str(src), "/grant", "Everyone:R"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("icacls 不可用：%s" % r.stderr)
    db = state_db.TransferStateDB(str(tmp_path / "state.db"))
    db.ensure_schema()
    eng = sync_core.SyncEngine(db, ftp_timeout=10)
    job = config._clean_sync_job({
        "id": "j-acl", "name": "acl", "variant": "backup",
        "compare": "time_size", "copy_permissions": True,
        "pairs": [{"id": "p-1",
                   "left": {"kind": "local", "path": str(left)},
                   "right": {"kind": "local", "path": str(right)}}]})
    plan = eng.build_plan(job)
    res = eng.execute(job, plan)
    assert res.status == "done" and res.copied == 1 and res.failed == 0
    out = subprocess.run([icacls, str(right / "a.dcm")],
                         capture_output=True, text=True).stdout
    assert "Everyone" in out and "(R)" in out
