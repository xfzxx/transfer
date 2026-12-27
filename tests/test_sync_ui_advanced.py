# -*- coding: utf-8 -*-
"""高级 UI 后端：右键排除、文件动作、缩略图。"""
from PIL import Image

import config
import sync_tab
import ui_dnd


def _fake(tmp_path):
    left = tmp_path / "left"
    left.mkdir()
    job = config._clean_sync_job({
        "id": "j-ui", "name": "ui", "pairs": [{
            "id": "p-1", "left": {"kind": "local", "path": str(left)},
            "right": {"kind": "local", "path": str(tmp_path / "right")}}]})
    obj = sync_tab.SyncTab.__new__(sync_tab.SyncTab)
    obj._doc = {"active": job["id"], "jobs": [job]}
    obj._built = False
    obj._is_busy = lambda: False
    obj._persist_options = lambda: obj._doc["jobs"][0]
    obj._reset_plan_state = lambda msg: None
    return obj, left


def test_exclude_rel_adds_pair_pattern(tmp_path, monkeypatch):
    obj, _left = _fake(tmp_path)
    monkeypatch.setattr(config, "save_sync_jobs", lambda doc: True)
    ok, msg = obj.exclude_rel("p-1", "sub/a.dcm")
    assert ok and msg == ""
    assert "\\sub/a.dcm" in obj._doc["jobs"][0]["pairs"][0]["exclude_patterns"]
    ok, _msg = obj.exclude_rel("p-1", "sub/a.dcm")
    assert ok
    assert obj._doc["jobs"][0]["pairs"][0]["exclude_patterns"].count(
        "\\sub/a.dcm") == 1


def test_file_action_copy_and_thumbnail(tmp_path):
    obj, left = _fake(tmp_path)
    img = left / "a.png"
    Image.new("RGB", (32, 24), (255, 0, 0)).save(img)
    ok, path = obj.file_action("copy", "p-1", "left", "a.png")
    assert ok and path == str(img)
    res = obj.thumbnail("p-1", "left", "a.png")
    assert res is not None and res[0] == "image/png"
    assert res[1].startswith(b"\x89PNG")
    (left / "a.txt").write_text("x", encoding="utf-8")
    assert obj.thumbnail("p-1", "left", "a.txt") is None
    ok, _msg = obj.file_action("copy", "p-1", "left", "missing.dcm")
    assert not ok


def test_tk_drop_data_parser():
    if not ui_dnd.DND_AVAILABLE:
        return
    root = ui_dnd.create_root()
    root.withdraw()
    try:
        assert ui_dnd.parse_drop_data(
            root, r"{D:\AI\foo bar} {C:\x}") == [r"D:\AI\foo bar", r"C:\x"]
        assert ui_dnd.parse_drop_data(
            root, "file:///D:/AI/test%20x") == [r"D:\AI\test x"]
    finally:
        root.destroy()
