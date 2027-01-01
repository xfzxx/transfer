# -*- coding: utf-8 -*-
"""2.9.0 传输增强：稳定检测 / 限速 / 时间窗 / 预检 / 历史 / 方案 / 配置包 / DPAPI。"""
import io
import json
import os
import time
import zipfile

import config
import config_pack
import run_history
import secure_store
import transfer_policy
import transfer_preflight
import transfer_presets


# ---------------- 纯策略函数 ----------------
def test_parse_and_stable_helpers():
    assert transfer_policy.parse_min_age_minutes("15") == 15
    assert transfer_policy.parse_min_age_minutes(-3) == 0
    assert transfer_policy.parse_min_age_minutes(True) == 0
    assert transfer_policy.parse_min_age_minutes("999999") == transfer_policy.MIN_AGE_RANGE[1]
    assert transfer_policy.parse_speed_limit_kbps("512") == 512
    now = time.time()
    assert transfer_policy.is_file_stable(now - 3600, now, 60) is True
    assert transfer_policy.is_file_stable(now - 10, now, 60) is False
    assert transfer_policy.is_file_stable(now - 10, now, 0) is True
    assert transfer_policy.is_file_stable(None, now, 60) is True


def test_window_parsing_and_overnight():
    assert transfer_policy.parse_hhmm("02:30") == 150
    assert transfer_policy.parse_hhmm("2:05") == 125
    assert transfer_policy.parse_hhmm("24:00") is None
    assert transfer_policy.parse_window("", "") is None
    w = transfer_policy.parse_window("22:00", "06:00")
    assert w == (22 * 60, 6 * 60)
    for text in (("", "06:00"), ("bad", "06:00"), ("22:00", "")):
        try:
            transfer_policy.parse_window(*text)
            raise AssertionError("应当抛 ValueError: %r" % (text,))
        except ValueError:
            pass
    # 跨午夜窗口
    def ts(h, m):
        return time.mktime((2026, 12, 1, h, m, 0, 0, 0, -1))
    assert transfer_policy.in_window(ts(23, 0), w) is True
    assert transfer_policy.in_window(ts(2, 0), w) is True
    assert transfer_policy.in_window(ts(12, 0), w) is False
    day = transfer_policy.parse_window("09:00", "18:00")
    assert transfer_policy.in_window(ts(9, 0), day) is True
    assert transfer_policy.in_window(ts(18, 0), day) is False
    assert transfer_policy.in_window(ts(3, 0), day) is False
    assert transfer_policy.in_window(ts(3, 0), None) is True
    # 起止相同 = 全天
    same = transfer_policy.parse_window("00:00", "00:00")
    assert transfer_policy.in_window(ts(3, 0), same) is True


def test_backoff_parse_and_classify():
    assert transfer_policy.parse_backoff("1,3,9") == (1, 3, 9)
    assert transfer_policy.parse_backoff("2 4，6") == (2, 4, 6)
    for bad in ("", "a,b", "1,,x", "1,2,3,4,5,6,7,8,9", "99999"):
        try:
            transfer_policy.parse_backoff(bad)
            raise AssertionError("应当抛 ValueError: %r" % bad)
        except ValueError:
            pass
    assert transfer_policy.coerce_backoff("bad") == tuple(config.RETRY_BACKOFF_S)
    assert transfer_policy.backoff_delay((1, 3, 9), 5) == 9
    cases = {
        "530 Login incorrect": "auth",
        "[WinError 112] 磁盘空间不足": "disk_full",
        "[WinError 32] 另一个程序正在使用此文件": "locked",
        "[WinError 5] 拒绝访问": "permission",
        "Connection timed out": "network",
        "No such file or directory": "source_missing",
        "550 Failed to change directory": "protocol",
        "something weird": "other",
    }
    for err, key in cases.items():
        assert transfer_policy.classify_error(err)["key"] == key, (err, key)


def test_bandwidth_limiter():
    off = transfer_policy.BandwidthLimiter(0)
    assert off.enabled is False
    t0 = time.monotonic()
    off.consume(1024 * 1024)
    assert time.monotonic() - t0 < 0.05

    lim = transfer_policy.BandwidthLimiter(100)       # 约 102.4 KB/s
    assert lim.enabled is True
    t0 = time.monotonic()
    lim.consume(10240)                                 # 第一块立即走
    assert time.monotonic() - t0 < 0.03
    lim.consume(10240)                                 # 第二块要等 ~0.1s
    elapsed = time.monotonic() - t0
    assert elapsed >= 0.05, elapsed
    assert elapsed < 1.0, elapsed


# ---------------- DPAPI ----------------
def test_dpapi_roundtrip_and_tree():
    enc = secure_store.protect("p@ss-密码")
    assert enc.startswith(secure_store.PREFIX)
    assert secure_store.protect(enc) == enc            # 幂等
    assert secure_store.unprotect(enc) == "p@ss-密码"
    assert secure_store.unprotect("plain") == "plain"
    assert secure_store.unprotect(secure_store.PREFIX + "notbase64!!!") == ""
    tree = {"profiles": [{"name": "a", "password": "secret", "host": "h"}],  # noqa: S105
            "nested": {"password": ""}}
    enc_tree = secure_store.encrypt_tree(tree)
    assert enc_tree["profiles"][0]["password"].startswith(secure_store.PREFIX)
    assert enc_tree["profiles"][0]["host"] == "h"
    assert tree["profiles"][0]["password"] == "secret"   # 不改原对象  # noqa: S105
    assert secure_store.has_plaintext_password(enc_tree) is False
    dec = secure_store.decrypt_tree(enc_tree)
    assert dec["profiles"][0]["password"] == "secret"  # noqa: S105


# ---------------- 运行历史 ----------------
def test_run_history_append_filter_csv(tmp_path, monkeypatch):
    p = tmp_path / "hist.jsonl"
    monkeypatch.setattr(run_history, "HISTORY_FILE", str(p))
    assert run_history.load_records() == []
    assert run_history.append_record({"kind": "transfer", "status": "ok", "copied": 2, "skipped": 1, "failed": 0, "source": "a", "dest": "b"})
    assert run_history.append_record({"kind": "sync", "status": "partial", "copied": 1, "failed": 1, "ts": time.strftime("%Y-%m-%d %H:%M:%S")})
    rows = run_history.load_records()
    assert len(rows) == 2 and rows[0]["kind"] == "sync"     # 最新在前
    assert len(run_history.load_records(kind="transfer")) == 1
    assert len(run_history.load_records(status="ok")) == 1
    csv_text = run_history.to_csv(rows)
    assert "时间" in csv_text and "部分失败" in csv_text
    assert run_history.clear_records() is True
    assert run_history.load_records() == []


# ---------------- 传输方案 ----------------
def test_presets_crud(tmp_path, monkeypatch):
    path = tmp_path / "presets.json"
    monkeypatch.setattr(transfer_presets, "PRESETS_FILE", str(path))
    assert transfer_presets.load_presets() == []
    ok, err = transfer_presets.save_preset("坏/名字", {"source_path": "x"})
    assert not ok and err
    ok, _ = transfer_presets.save_preset("夜间备份", {
        "source_path": r"D:\in", "dest_path": r"E:\out", "thread_count": 2,
        "unknown_key": 123})
    assert ok
    items = transfer_presets.load_presets()
    assert len(items) == 1 and items[0]["name"] == "夜间备份"
    assert items[0]["params"]["source_path"] == r"D:\in"
    assert "unknown_key" not in items[0]["params"]
    assert transfer_presets.save_preset("夜间备份", {"dest_path": r"F:\out"})[0]
    items = transfer_presets.load_presets()
    assert len(items) == 1 and items[0]["params"]["dest_path"] == r"F:\out"
    assert transfer_presets.delete_preset("夜间备份") is True
    assert transfer_presets.load_presets() == []


# ---------------- 预检 ----------------
class _FakeDB(object):
    def __init__(self, states):
        self._states = states

    def load_skip_states(self, _root):
        return dict(self._states)


def test_preflight_counts_and_stable(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    old = src / "old.txt"
    old.write_bytes(b"old")
    ts = time.time() - 3600
    os.utime(str(old), (ts, ts))
    fresh = src / "fresh.txt"
    fresh.write_bytes(b"fresh")
    (dst / "old.txt").write_bytes(b"x")
    res = transfer_preflight.run_preflight({
        "source_path": str(src), "source_type": "local",
        "dest_path": str(dst), "dest_type": "local",
        "flatten": False, "transfer_mode": "copy",
        "file_filter": "", "min_file_age_min": 1,
    })
    assert res["ok"] is True, res
    assert res["scanned_files"] == 2
    assert res["unstable_files"] == 1
    assert res["transfer_files"] == 1
    assert res["overwrite_files"] == 1
    assert (dst / "old.txt").read_bytes() == b"x"       # 预检不写目标

    # 状态库命中「已传过且目标一致」→ 计入可跳过
    precision, size, mtime_ns = config._stat_for_state(str(old))
    target = str(dst / "old.txt")
    (dst / "old.txt").write_bytes(b"old")
    state = ("done", size, precision, mtime_ns, target, 0)  # 顺序=config.SKIP_STATE_FIELDS
    res2 = transfer_preflight.run_preflight({
        "source_path": str(src), "source_type": "local",
        "dest_path": str(dst), "dest_type": "local",
        "flatten": False, "transfer_mode": "copy",
        "min_file_age_min": 1,
    }, db=_FakeDB({str(old): state}))
    assert res2["ok"] and res2["skip_files"] == 1 and res2["transfer_files"] == 0, res2

    # FTP 源明确提示不支持预检
    bad = transfer_preflight.run_preflight({
        "source_path": "ftp://host/dir", "source_type": "ftp",
        "dest_path": str(dst), "dest_type": "local"})
    assert bad["ok"] is False and "FTP" in bad["error"]


# ---------------- 配置包 ----------------
def test_config_pack_export_and_import(tmp_path, monkeypatch):
    cfg_file = tmp_path / ".cfg.json"
    sync_file = tmp_path / ".sync.json"
    ux_file = tmp_path / ".ux.json"
    sched_file = tmp_path / ".sched.json"
    presets_file = tmp_path / ".presets.json"
    monkeypatch.setattr(config, "CONFIG_FILE", str(cfg_file))
    monkeypatch.setattr(config, "SYNC_JOBS_FILE", str(sync_file))
    monkeypatch.setattr(config, "UX_STATE_FILE", str(ux_file))
    monkeypatch.setattr(config, "SCHEDULE_FILE", str(sched_file))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(transfer_presets, "PRESETS_FILE", str(presets_file))
    monkeypatch.setattr(config_pack, "PACK_KINDS", (
        ("config", str(cfg_file), ".ftp_transfer_config.json"),
        ("ux", str(ux_file), ".ftp_transfer_ux.json"),
        ("schedules", str(sched_file), ".ftp_transfer_schedules.json"),
        ("sync", str(sync_file), ".ftp_transfer_sync_jobs.json"),
        ("presets", str(presets_file), ".ftp_transfer_presets.json"),
    ))
    monkeypatch.setattr(config_pack, "_NAME_TO_KIND", {n: k for k, _p, n in config_pack.PACK_KINDS})
    monkeypatch.setattr(config_pack, "_NAME_TO_PATH", {n: p for _k, p, n in config_pack.PACK_KINDS})

    prof = {"name": "p1", "host": "h", "port": 21, "user": "u", "password": "s3cret",
            "remote_dir": "/", "tls_mode": "none", "allow_selfsigned": False,
            "compress": False, "use_agent": False, "timeout": 0}
    assert config.save_profiles([prof], "p1")
    raw = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert raw["profiles"][0]["password"].startswith(secure_store.PREFIX)
    ux_file.write_text(json.dumps({"thread_count": 4}), encoding="utf-8")

    # 默认导出：不含口令
    name, blob = config_pack.export_pack(include_secrets=False)
    assert name.endswith(".zip")
    z = zipfile.ZipFile(io.BytesIO(blob))
    meta = json.loads(z.read("meta.json").decode("utf-8"))
    assert meta["secrets"] is False
    exported_cfg = json.loads(z.read(".ftp_transfer_config.json").decode("utf-8"))
    assert exported_cfg["profiles"][0]["password"] == ""
    assert z.read(".ftp_transfer_ux.json").decode("utf-8")

    # 含口令导出：明文在包内
    _n2, blob2 = config_pack.export_pack(include_secrets=True)
    z2 = zipfile.ZipFile(io.BytesIO(blob2))
    assert json.loads(z2.read(".ftp_transfer_config.json").decode("utf-8"))["profiles"][0]["password"] == "s3cret"  # noqa: S105

    # 导入不含口令包：同名配置保留本机口令
    res = config_pack.import_pack(blob)
    assert res["ok"] is True and res["restart_required"] is True
    assert os.path.exists(res["backup"])
    profiles, _active = config.load_profiles()
    assert profiles[0]["password"] == "s3cret"  # noqa: S105
    raw_after = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert raw_after["profiles"][0]["password"].startswith(secure_store.PREFIX)
    assert config_pack.import_pack(b"not a zip")["ok"] is False
