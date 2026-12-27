# -*- coding: utf-8 -*-
"""同步任务配置 + sync_state 表 + v3→v4 迁移的判据。"""
import json
import re
import sqlite3

import config
import state_db


# ---------------- 配置清洗 ----------------

def test_expand_local_path_macros(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSFER_MACRO_TEST", str(tmp_path))
    got = config.expand_local_path("%TRANSFER_MACRO_TEST%\\sub")
    assert got == str(tmp_path) + "\\sub"
    out = config.expand_local_path("%Date%\\%TimeStamp%")
    assert re.search(r"\d{4}-\d{2}-\d{2}", out)
    assert re.search(r"\d{4}-\d{2}-\d{2} \d{6}", out)
    # 未知宏保持原样，避免把用户路径悄悄改成别处
    assert config.expand_local_path("%NOT_A_REAL_MACRO%") == "%NOT_A_REAL_MACRO%"


def test_sftp_compress_profile_field():
    p = config._clean_profile({"name": "s", "host": "h"})
    assert p["compress"] is False
    p = config._clean_profile(
        {"name": "s", "host": "h", "compress": True})
    assert p["compress"] is True
    assert p["timeout"] == 0
    p2 = config._clean_profile(
        {"name": "t", "host": "h", "timeout": 30, "keyfile": "k",
         "use_agent": True})
    assert p2["timeout"] == 30 and p2["keyfile"] == "k"
    assert p2["use_agent"] is True


def test_expand_version_dir_only_date_macros():
    import datetime
    year = str(datetime.datetime.now().year)
    assert config.expand_version_dir("Rev_%Year%") == "Rev_" + year
    # 环境变量/路径不在版本目录名里展开
    assert config.expand_version_dir("%TEMP%") == "%TEMP%"


def test_local_endpoint_expands_env_macro(tmp_path, monkeypatch):
    import sync_core
    target = tmp_path / "left"
    target.mkdir()
    monkeypatch.setenv("TRANSFER_ENDPOINT_TEST", str(tmp_path))
    ep = sync_core.LocalEndpoint(
        {"kind": "local", "path": "%TRANSFER_ENDPOINT_TEST%\\left"})
    assert ep.root == str(target)

def test_clean_sync_endpoint():
    assert config._clean_sync_endpoint({"kind": "local", "path": " D:\\a ", "profile": "x"}) \
        == {"kind": "local", "path": "D:\\a", "profile": ""}
    assert config._clean_sync_endpoint({"kind": "ftp", "path": "/b", "profile": " 默认 "}) \
        == {"kind": "ftp", "path": "/b", "profile": "默认"}
    assert config._clean_sync_endpoint({"kind": "smb", "path": "x"}) is None
    assert config._clean_sync_endpoint({"kind": "local", "path": 3}) is None
    assert config._clean_sync_endpoint("x") is None


def test_clean_sync_pair_rules():
    # 两端都是 FTP → 拒绝
    assert config._clean_sync_pair({
        "left": {"kind": "ftp", "path": "/a", "profile": "p"},
        "right": {"kind": "ftp", "path": "/b", "profile": "p"}}) is None
    # 两端是同一个本地目录（大小写/斜杠不同也算同一个）→ 拒绝
    assert config._clean_sync_pair({
        "left": {"kind": "local", "path": "D:\\Data"},
        "right": {"kind": "local", "path": "d:/data/"}}) is None
    # path 不能空
    assert config._clean_sync_pair({
        "left": {"kind": "local", "path": ""},
        "right": {"kind": "ftp", "path": "/b", "profile": "p"}}) is None
    p = config._clean_sync_pair({
        "left": {"kind": "local", "path": "D:\\a"},
        "right": {"kind": "ftp", "path": "/b", "profile": "p"}})
    assert p and p["left"]["kind"] == "local" and p["right"]["kind"] == "ftp"
    assert p["id"].startswith("p-")
    pf = config._clean_sync_pair({
        "left": {"kind": "local", "path": "D:\\a"},
        "right": {"kind": "ftp", "path": "/b", "profile": "p"},
        "include_patterns": " *.dcm ", "exclude_patterns": " *.tmp "})
    assert pf["include_patterns"] == "*.dcm" and pf["exclude_patterns"] == "*.tmp"
    # 带 id 的原样保留
    assert config._clean_sync_pair({
        "id": "keep-me",
        "left": {"kind": "local", "path": "D:\\a"},
        "right": {"kind": "local", "path": "D:\\b"}})["id"] == "keep-me"


def test_clean_sync_job_defaults_and_sanitizing():
    j = config._clean_sync_job({})
    assert j["variant"] == "backup" and j["compare"] == "time_size"
    assert j["mtime_tolerance_s"] == 2 and j["threads"] == 2
    assert j["allow_delete"] is False and j["sync_empty_dirs"] is True
    assert j["version_naming"] == "time_folder"
    assert j["delete_mode"] == "version"
    assert j["verify_copied_files"] is False
    assert j["detect_moves"] is False
    assert j["background_priority"] is False
    assert j["version_dir"] == config.SYNC_VERSION_DIR
    assert j["cancel_on_error"] is False
    assert j["lock_directories"] is False
    assert j["custom_use_changes"] is False
    assert j["vss"] is False
    assert j["copy_permissions"] is False
    assert j["long_paths"] is False
    assert j["version_keep_max"] == 0
    assert j["version_keep_min"] == 0
    assert j["pairs"] == [] and j["file_filter"] == ""
    assert j["id"].startswith("j-") and j["name"] == "默认同步"

    bad = config._clean_sync_job({
        "name": "a/b", "variant": "nope", "compare": "nope",
        "mtime_tolerance_s": 99999, "threads": True,
        "allow_delete": "yes", "sync_empty_dirs": 0,
        "file_filter": " .dcm ", "extra": 1})
    assert bad["name"] == "默认同步"
    assert bad["variant"] == "backup" and bad["compare"] == "time_size"
    assert bad["mtime_tolerance_s"] == 2 and bad["threads"] == 2
    assert bad["allow_delete"] is False and bad["sync_empty_dirs"] is True
    assert bad["file_filter"] == ".dcm"
    assert bad["version_naming"] == "time_folder"
    assert bad["delete_mode"] == "version"
    assert bad["verify_copied_files"] is False
    assert bad["detect_moves"] is False
    assert bad["background_priority"] is False
    assert bad["version_dir"] == config.SYNC_VERSION_DIR
    assert bad["cancel_on_error"] is False
    assert bad["lock_directories"] is False
    assert bad["custom_use_changes"] is False
    assert bad["vss"] is False
    assert bad["copy_permissions"] is False
    assert bad["long_paths"] is False
    assert bad["version_keep_max"] == 0
    assert bad["version_keep_min"] == 0
    assert "extra" not in bad
    assert config._clean_sync_job({"version_naming": "replace"})["version_naming"] \
        == "replace"
    assert config._clean_sync_job({"version_naming": "bogus"})["version_naming"] \
        == "time_folder"
    assert config._clean_sync_job({"delete_mode": "recycle"})["delete_mode"] \
        == "recycle"
    assert config._clean_sync_job({"delete_mode": "bogus"})["delete_mode"] \
        == "version"
    assert config._clean_sync_job({"verify_copied_files": True}) \
        ["verify_copied_files"] is True
    assert config._clean_sync_job({"detect_moves": True})["detect_moves"] is True
    assert config._clean_sync_job({"background_priority": True}) \
        ["background_priority"] is True
    assert config._clean_sync_job({"version_dir": ".my_versions"}) \
        ["version_dir"] == ".my_versions"
    assert config._clean_sync_job({"version_dir": "../bad"}) \
        ["version_dir"] == config.SYNC_VERSION_DIR
    assert config._clean_sync_job({"version_dir": "Revisions\\2026"}) \
        ["version_dir"] == "Revisions/2026"
    assert config._clean_sync_job({"cancel_on_error": True}) \
        ["cancel_on_error"] is True
    assert config._clean_sync_job({"lock_directories": True}) \
        ["lock_directories"] is True
    assert config._clean_sync_job({"custom_use_changes": True}) \
        ["custom_use_changes"] is True
    assert config._clean_sync_job({"vss": True})["vss"] is True
    assert config._clean_sync_job({"copy_permissions": True}) \
        ["copy_permissions"] is True
    assert config._clean_sync_job({"long_paths": True})["long_paths"] is True
    assert config._clean_sync_job({"version_keep_max": 5}) \
        ["version_keep_max"] == 5
    assert config._clean_sync_job({"version_keep_min": 3}) \
        ["version_keep_min"] == 3


def test_clean_sync_job_dedupes_pairs():
    pair = {"left": {"kind": "local", "path": "D:\\a"},
            "right": {"kind": "ftp", "path": "/b", "profile": "p"}}
    j = config._clean_sync_job({"pairs": [dict(pair, id="p-1"), dict(pair, id="p-2")]})
    assert len(j["pairs"]) == 1 and j["pairs"][0]["id"] == "p-1"


def test_clean_sync_job_custom_rules():
    j = config._clean_sync_job({})
    assert j["custom_rules"] == config.SYNC_DEFAULT_CUSTOM_RULES
    j = config._clean_sync_job({"custom_rules": {
        "left_only": "copy_r2l", "right_only": "delete_r",
        "left_newer": "bogus", "conflict": 3, "unknown": "copy_l2r"}})
    assert j["custom_rules"]["left_only"] == "copy_r2l"
    assert j["custom_rules"]["right_only"] == "delete_r"
    assert j["custom_rules"]["left_newer"] == "copy_l2r"     # 非法 → 默认
    assert j["custom_rules"]["conflict"] == "skip"
    assert "unknown" not in j["custom_rules"]


# ---------------- 读写 ----------------

def test_load_missing_returns_default(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SYNC_JOBS_FILE", str(tmp_path / "none.json"))
    d = config.load_sync_jobs()
    assert d["version"] == 1 and len(d["jobs"]) == 1
    assert d["jobs"][0]["name"] == "默认同步" and d["active"] == d["jobs"][0]["id"]


def test_save_and_load_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SYNC_JOBS_FILE", str(tmp_path / "sync.json"))
    job = config._clean_sync_job({
        "name": "病历备份", "variant": "mirror", "compare": "content",
        "mtime_tolerance_s": 5, "allow_delete": True, "sync_empty_dirs": False,
        "threads": 3, "file_filter": ".dcm,.txt",
        "pairs": [{"id": "p-abc",
                   "left": {"kind": "local", "path": "D:\\src"},
                   "right": {"kind": "ftp", "path": "/backup", "profile": "默认"}}]})
    assert config.save_sync_jobs({"active": job["id"], "jobs": [job]}) is True
    d = config.load_sync_jobs()
    assert d["active"] == job["id"]
    got = d["jobs"][0]
    assert got == job
    # 磁盘上确实是 JSON 且带 version
    raw = json.loads((tmp_path / "sync.json").read_text(encoding="utf-8"))
    assert raw["version"] == 1


def test_load_bad_file_returns_default(tmp_path, monkeypatch):
    p = tmp_path / "sync.json"
    monkeypatch.setattr(config, "SYNC_JOBS_FILE", str(p))
    p.write_text("{not json", encoding="utf-8")
    assert config.load_sync_jobs()["jobs"][0]["name"] == "默认同步"
    p.write_text("[]", encoding="utf-8")
    assert config.load_sync_jobs()["jobs"][0]["name"] == "默认同步"


def test_load_drops_bad_jobs_and_duplicates(tmp_path, monkeypatch):
    p = tmp_path / "sync.json"
    monkeypatch.setattr(config, "SYNC_JOBS_FILE", str(p))
    p.write_text(json.dumps({"version": 1, "active": "gone", "jobs": [
        {"id": "j-1", "name": "good"},
        "bad",
        {"id": "j-1", "name": "dup"},
        {"id": "j-2", "name": "also-good"},
    ]}), encoding="utf-8")
    d = config.load_sync_jobs()
    assert [j["id"] for j in d["jobs"]] == ["j-1", "j-2"]
    assert d["active"] == "j-1"        # active 指向不存在的 → 回退到第一条


def test_save_empty_jobs_writes_default(tmp_path, monkeypatch):
    p = tmp_path / "sync.json"
    monkeypatch.setattr(config, "SYNC_JOBS_FILE", str(p))
    assert config.save_sync_jobs({"jobs": []}) is True
    d = config.load_sync_jobs()
    assert len(d["jobs"]) == 1 and d["jobs"][0]["name"] == "默认同步"


# ---------------- 状态库 ----------------

def test_sync_state_table_and_index_exist(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "probe.db"))
    try:
        conn.executescript(config._SCHEMA_DDL)
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        assert "sync_state" in tables
        idx = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='sync_state'")}
        assert "idx_sync_state_pair" in idx
    finally:
        conn.close()


def test_migrate_v3_to_v5(tmp_path):
    db_path = str(tmp_path / "v3.db")
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(config._SCHEMA_DDL)
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version','3')")
        conn.commit()
    finally:
        conn.close()
    db = state_db.TransferStateDB(db_path)
    db.ensure_schema()
    with sqlite3.connect(db_path) as c:
        ver = c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0]
    assert ver == "5"
    db.apply_sync_state_ops("p-1", upserts=[{"rel_path": "a/b.bin", "l_size": 1,
                                             "r_size": 1, "l_mtime": 10, "r_mtime": 10}])
    assert "a/b.bin" in db.load_sync_state("p-1")


def test_migrate_v4_to_v5_adds_file_id_columns(tmp_path):
    db_path = str(tmp_path / "v4.db")
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(config._SCHEMA_DDL)
        conn.execute("ALTER TABLE sync_state DROP COLUMN l_file_id")
        conn.execute("ALTER TABLE sync_state DROP COLUMN r_file_id")
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version','4')")
        conn.commit()
    finally:
        conn.close()
    db = state_db.TransferStateDB(db_path)
    db.ensure_schema()
    with sqlite3.connect(db_path) as c:
        ver = c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0]
        cols = {r[1] for r in c.execute("PRAGMA table_info(sync_state)")}
    assert ver == "5" and {"l_file_id", "r_file_id"} <= cols


def test_sync_state_ops_roundtrip(tmp_path):
    db = state_db.TransferStateDB(str(tmp_path / "s.db"))
    db.ensure_schema()
    assert db.load_sync_state("p-1") == {}
    base = {"rel_path": "x/y.dcm", "l_size": 100, "l_mtime": 111, "l_precision": "ns",
            "r_size": 100, "r_mtime": 112, "r_precision": "s",
            "l_hash": None, "r_hash": None, "last_action": "copy_l2r"}
    assert db.apply_sync_state_ops("p-1", upserts=[base]) == 1
    assert db.apply_sync_state_ops("p-1", upserts=[dict(base, rel_path="z.dcm")]) == 1
    got = db.load_sync_state("p-1")
    assert set(got) == {"x/y.dcm", "z.dcm"}
    assert got["x/y.dcm"]["l_size"] == 100 and got["x/y.dcm"]["last_action"] == "copy_l2r"
    assert got["x/y.dcm"]["updated_at"]
    # 覆盖更新
    db.apply_sync_state_ops("p-1", upserts=[dict(base, l_size=200, last_action="copy_l2r")])
    assert db.load_sync_state("p-1")["x/y.dcm"]["l_size"] == 200
    # 另一个 pair 不受影响
    db.apply_sync_state_ops("p-2", upserts=[base])
    db.apply_sync_state_ops("p-1", deletes=["z.dcm"])
    assert set(db.load_sync_state("p-1")) == {"x/y.dcm"}
    assert set(db.load_sync_state("p-2")) == {"x/y.dcm"}
    # 按 pair 清 / 全清
    assert db.clear_sync_state(["p-1"]) == 1
    assert db.load_sync_state("p-1") == {} and db.load_sync_state("p-2") != {}
    assert db.clear_sync_state() >= 1
    assert db.load_sync_state("p-2") == {}
