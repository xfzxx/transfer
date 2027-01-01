# -*- coding: utf-8 -*-
"""传输方案模板：把当前传输页设置命名保存，一键套用。

文件 `.ftp_transfer_presets.json`：{"version": 1, "presets": [{"name","params"}]}。
params 只保存与传输页/任务参数白名单一致的键（与 `_collect_task_params` 同源）。
"""
import os

import config

PRESETS_FILE = os.path.join(config.DATA_DIR, ".ftp_transfer_presets.json")
PRESETS_VERSION = 1

PRESET_PARAM_KEYS = (
    "source_path", "source_type", "source_list", "dest_path", "dest_type",
    "multi_dest", "dest_path2", "transfer_mode", "file_filter", "thread_count",
    "flatten", "ftp_timeout", "retry_count", "reconnect_count", "db_keep_days",
    "log_level", "log_export_dir", "date_template",
    "min_file_age_min", "speed_limit_kbps", "window_start", "window_end",
    "retry_backoff",
)

_BAD_NAME_CHARS = '\\/:*?"<>|'


def clean_name(name):
    if not isinstance(name, str):
        return ""
    name = name.strip()
    if not name or len(name) > 60:
        return ""
    if any(c in _BAD_NAME_CHARS for c in name) or any(ord(c) < 32 for c in name):
        return ""
    return name


def _clean_params(params):
    if not isinstance(params, dict):
        return {}
    return {k: params[k] for k in PRESET_PARAM_KEYS if k in params}


def load_presets():
    """返回 [{"name": str, "params": dict}]，坏数据静默丢弃。"""
    if not os.path.exists(PRESETS_FILE):
        return []
    try:
        import json
        with open(PRESETS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    raw = d.get("presets") if isinstance(d, dict) else None
    if not isinstance(raw, list):
        return []
    out, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = clean_name(item.get("name"))
        if not name or name in seen:
            continue
        params = _clean_params(item.get("params"))
        if not params:
            continue
        seen.add(name)
        out.append({"name": name, "params": params})
    return out


def save_preset(name, params):
    """新增或覆盖一个方案。→ (ok, error)。"""
    nm = clean_name(name)
    if not nm:
        return False, "方案名不能为空、不能含 \\ / : * ? \" < > | 这些字符，不超过 60 字"
    clean = _clean_params(params)
    if not clean:
        return False, "当前没有可保存的传输设置"
    presets = load_presets()
    for p in presets:
        if p["name"] == nm:
            p["params"] = clean
            break
    else:
        presets.append({"name": nm, "params": clean})
    ok = config._write_json_atomic(
        PRESETS_FILE,
        {"version": PRESETS_VERSION, "presets": presets},
        ensure_ascii=False)
    return (True, "") if ok else (False, "写入方案文件失败")


def delete_preset(name):
    nm = clean_name(name)
    presets = load_presets()
    left = [p for p in presets if p["name"] != nm]
    if len(left) == len(presets):
        return True
    ok = config._write_json_atomic(
        PRESETS_FILE,
        {"version": PRESETS_VERSION, "presets": left},
        ensure_ascii=False)
    return bool(ok)


def get_preset(name):
    nm = clean_name(name)
    for p in load_presets():
        if p["name"] == nm:
            return p
    return None
