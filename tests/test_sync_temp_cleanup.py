# -*- coding: utf-8 -*-
"""同步临时文件孤儿清理（sync_tmp）回归。"""
import os
import time

import config
import sync_core
import sync_tmp

DEAD_PID = 2147483647   # 不存在的 PID


def _touch(path, content=b"x"):
    with open(path, "wb") as f:
        f.write(content)
    return path


def test_pid_prefix_marks_owner():
    assert sync_tmp.pid_prefix("equal") == ".sync_equal_p%d_" % os.getpid()
    assert sync_tmp._OWNED_RE.match(sync_tmp.pid_prefix("equal") + "abcd1234.bin")
    assert not sync_tmp._OWNED_RE.match(".sync_scan_legacy01.bin")


def test_cleanup_removes_dead_owner_keeps_live(tmp_path):
    d = str(tmp_path)
    dead_bin = _touch(os.path.join(d, ".sync_equal_p%d_abcd1234.bin" % DEAD_PID), b"a" * 10)
    dead_idx = _touch(os.path.join(d, ".sync_equal_p%d_abcd1234.idx" % DEAD_PID), b"b")
    live = _touch(os.path.join(d, sync_tmp.pid_prefix("scan") + "xy12.bin"))
    keep_db = _touch(os.path.join(d, ".ftp_transfer_state.db"))
    keep_fresh_legacy = _touch(os.path.join(d, ".sync_scan_oldstyle.bin"))
    keep_other = _touch(os.path.join(d, "readme.txt"))

    removed, freed = sync_tmp.cleanup_orphan_temp(d)

    assert (removed, freed) == (2, 11)
    assert not os.path.exists(dead_bin) and not os.path.exists(dead_idx)
    assert os.path.exists(live)
    assert os.path.exists(keep_db)
    assert os.path.exists(keep_fresh_legacy)
    assert os.path.exists(keep_other)


def test_cleanup_legacy_file_only_when_old(tmp_path):
    d = str(tmp_path)
    old = _touch(os.path.join(d, ".sync_scan_old00001.bin"))
    stamp = time.time() - 2 * 86400
    os.utime(old, (stamp, stamp))
    fresh = _touch(os.path.join(d, ".sync_scan_fresh001.bin"))

    removed, _ = sync_tmp.cleanup_orphan_temp(d)

    assert removed == 1
    assert not os.path.exists(old)
    assert os.path.exists(fresh)


def test_cleanup_skips_dirs_and_missing_dir(tmp_path):
    (tmp_path / ".sync_dir_p1_xx").mkdir()
    assert sync_tmp.cleanup_orphan_temp(str(tmp_path)) == (0, 0)
    assert sync_tmp.cleanup_orphan_temp(str(tmp_path / "nope")) == (0, 0)


def test_mk_temp_carries_pid_and_cleanup_finds_it(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    p = sync_core.SyncEngine._mk_temp(".sync_lsort_", ".bin")
    assert os.path.basename(p).startswith(sync_tmp.pid_prefix("lsort"))
    assert not os.path.exists(p)            # _mk_temp 只借名字，占位文件已删
    _touch(p)                                # 模拟原生写出后未清理
    # 当前进程还活着 ⇒ 不能删
    assert sync_tmp.cleanup_orphan_temp(str(tmp_path)) == (0, 0)
    assert os.path.exists(p)
