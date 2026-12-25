# -*- coding: utf-8 -*-
"""原生分类与纯 Python 规则的等价性判据（逐组合比对）。"""
from types import SimpleNamespace

import pytest

import sync_core
import sync_rules as R


def _e(size, mtime, prec="s"):
    return SimpleNamespace(size=size, mtime=mtime, precision=prec,
                           file_id=None,
                           side=lambda: (size, mtime, prec))


def _check(variant, mode, allow_delete, ls, rs, base):
    job = {"compare": mode, "variant": variant, "mtime_tolerance_s": 2,
           "allow_delete": allow_delete, "custom_rules": {}}
    lres = SimpleNamespace(files={"x": _e(*ls)} if ls else {})
    rres = SimpleNamespace(files={"x": _e(*rs)} if rs else {})
    baseline = {"x": base} if base is not None else {}
    nat = sync_core.SyncEngine._native_classify(job, ["x"], lres, rres, baseline)
    assert nat is not None, "native module not loaded"
    cat_id, act_id, dirty, needs_hash = nat[0]
    left = ls if ls else None
    right = rs if rs else None
    cat = R.classify(left, right, base, mode=mode, tolerance=2)
    action = R.action_for(variant, cat, allow_delete=allow_delete, custom_rules={})
    bdirty = sync_core._baseline_dirty(base, left, right, 2)
    assert sync_core._NATIVE_CATS[cat_id] == cat, (variant, mode, ls, rs, base)
    assert sync_core._NATIVE_ACTS[act_id] == action, (variant, mode, ls, rs, base)
    assert dirty == bdirty
    assert needs_hash == (cat == R.CAT_CONFLICT and left is not None
                          and right is not None and left[0] == right[0])


@pytest.mark.skipif(sync_core.sync_native is None, reason="native extension not built")
def test_native_matches_python_rules():
    base = {"l_size": 10, "l_mtime": 1000, "l_precision": "s",
            "r_size": 10, "r_mtime": 1000, "r_precision": "s"}
    cases = [
        ((10, 1000, "s"), (10, 1000, "s"), base),
        (None, (10, 1000, "s"), base),
        ((10, 1000, "s"), None, base),
        ((10, 2000, "s"), (10, 1000, "s"), base),
        ((10, 1000, "s"), (10, 2000, "s"), base),
        ((11, 2000, "s"), (12, 2000, "s"), base),
        ((10, 1000, "s"), (10, 1000, "s"), None),
        ((10, 2000, "s"), (10, 3000, "s"), None),
        ((10, 1000, "s"), (10, 1000, "s"), {"l_size": None, "r_size": None}),
        (None, (10, 1000, "s"), None),
        ((10, None, "s"), (10, None, "s"), None),
        ((10, 1000, "min"), (10, 1005, "s"), None),
        ((10, 1000, "min"), (10, 1070, "s"), None),
    ]
    for ls, rs, b in cases:
        for variant in ("backup", "mirror", "update", "two-way"):
            for mode in ("time_size", "size"):
                for allow in (False, True):
                    _check(variant, mode, allow, ls, rs, b)
