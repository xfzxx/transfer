# -*- coding: utf-8 -*-
"""配置包导出 / 导入（ZIP）：FTP/SFTP 配置、界面默认参数、定时任务、同步任务、传输方案。

· 导出默认**不含口令**（password 置空）；显式要求时才写入明文（meta 标明 secrets=true）。
· 导入前把当前配置文件备份到 data/backups/，导入后需重启程序生效。
· 导入配置里口令为空、且本机同名配置有口令时，保留本机口令（避免把本机口令洗空）。
· 状态库、同步基线、版本目录、日志不在包内。
"""
import io
import json
import os
import time
import zipfile

import config
import secure_store
import transfer_presets

PACK_KINDS = (
    ("config", config.CONFIG_FILE, ".ftp_transfer_config.json"),
    ("ux", config.UX_STATE_FILE, ".ftp_transfer_ux.json"),
    ("schedules", config.SCHEDULE_FILE, ".ftp_transfer_schedules.json"),
    ("sync", config.SYNC_JOBS_FILE, ".ftp_transfer_sync_jobs.json"),
    ("presets", transfer_presets.PRESETS_FILE, ".ftp_transfer_presets.json"),
)
_NAME_TO_KIND = {name: kind for kind, _p, name in PACK_KINDS}
_NAME_TO_PATH = {name: path for _k, path, name in PACK_KINDS}
_MAX_ENTRY = 8 * 1024 * 1024
_MAX_TOTAL = 16 * 1024 * 1024


def _strip_passwords(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "password":
                out[k] = ""
            else:
                out[k] = _strip_passwords(v)
        return out
    if isinstance(obj, list):
        return [_strip_passwords(x) for x in obj]
    return obj


def export_pack(include_secrets=False, path=None):
    """生成配置包 → (filename, bytes)。`path` 给出时直接写到该文件（不返回 bytes）。"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    filename = "transfer-config-%s.zip" % stamp
    buf = io.BytesIO()
    included = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        meta = {
            "app": "transfer", "version": config.APP_VERSION,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "secrets": bool(include_secrets), "files": [],
        }
        for kind, fpath, name in PACK_KINDS:
            if not os.path.exists(fpath):
                continue
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    raw = json.load(f)
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            if kind in ("config", "sync"):
                tree = secure_store.decrypt_tree(raw)
                if not include_secrets:
                    tree = _strip_passwords(tree)
            else:
                tree = raw
            z.writestr(name, json.dumps(tree, ensure_ascii=False, indent=2))
            included.append(name)
        meta["files"] = included
        z.writestr("meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    data = buf.getvalue()
    if path:
        with open(path, "wb") as f:
            f.write(data)
    return filename, data


def _existing_password_maps():
    cfg_map = {}
    try:
        profiles, _active = config.load_profiles()
        for p in profiles:
            if isinstance(p, dict) and p.get("name"):
                cfg_map[p["name"]] = p.get("password") or ""
    except Exception:                                  # noqa: BLE001
        pass
    sync_map = {}
    sync_global = {}
    try:
        data = config.load_sync_jobs()
        for job in data.get("jobs") or []:
            jid = job.get("id") or ""
            for p in job.get("profiles") or []:
                if isinstance(p, dict) and p.get("name"):
                    pw = p.get("password") or ""
                    sync_map[(jid, p["name"])] = pw
                    sync_global.setdefault(p["name"], pw)
    except Exception:                                  # noqa: BLE001
        pass
    return cfg_map, sync_map, sync_global


def _fill_local_passwords(kind, tree, cfg_map, sync_map, sync_global):
    if kind == "config" and isinstance(tree, dict):
        profiles = tree.get("profiles")
        if isinstance(profiles, list):
            for p in profiles:
                if isinstance(p, dict) and not p.get("password") and p.get("name") in cfg_map:
                    p["password"] = cfg_map.get(p["name"]) or ""
        elif not tree.get("profiles") and tree.get("host") and not tree.get("password"):
            # 旧扁平格式：用当前激活同名配置的口令兜底
            nm = tree.get("name") or config.DEFAULT_PROFILE_NAME
            if nm in cfg_map:
                tree["password"] = cfg_map.get(nm) or ""
    elif kind == "sync" and isinstance(tree, dict):
        for job in tree.get("jobs") or []:
            if not isinstance(job, dict):
                continue
            jid = job.get("id") or ""
            for p in job.get("profiles") or []:
                if not isinstance(p, dict) or not p.get("name"):
                    continue
                if p.get("password"):
                    continue
                pw = sync_map.get((jid, p["name"]))
                if pw is None:
                    pw = sync_global.get(p["name"])
                if pw:
                    p["password"] = pw


def import_pack(data):
    """导入配置包（bytes）。→ {ok, restored, backup, restart_required} 或 {ok: False, error}。"""
    if not data:
        return {"ok": False, "error": "配置文件为空"}
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return {"ok": False, "error": "不是有效的 ZIP 配置包"}
    total = 0
    restored = {}
    try:
        for info in z.infolist():
            name = info.filename
            if name == "meta.json":
                continue
            if name not in _NAME_TO_KIND:
                continue
            if info.file_size > _MAX_ENTRY:
                return {"ok": False, "error": "配置包里的 %s 过大" % name}
            total += info.file_size
            if total > _MAX_TOTAL:
                return {"ok": False, "error": "配置包总大小超过限制"}
            raw = z.read(info)
            try:
                tree = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                return {"ok": False, "error": "配置包里的 %s 不是合法 JSON" % name}
            expect = {"config": dict, "ux": dict, "schedules": dict,
                      "sync": dict, "presets": dict}[_NAME_TO_KIND[name]]
            if not isinstance(tree, expect):
                return {"ok": False, "error": "配置包里的 %s 结构不对" % name}
            restored[name] = tree
    finally:
        z.close()
    if not restored:
        return {"ok": False, "error": "配置包里没有可识别的配置文件"}

    # 先备份当前配置文件（原始字节，保留原样）
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup_path = ""
    try:
        bdir = os.path.join(config.DATA_DIR, "backups")
        os.makedirs(bdir, exist_ok=True)
        backup_path = os.path.join(bdir, "config-backup-%s.zip" % stamp)
        with zipfile.ZipFile(backup_path, "w", zipfile.ZIP_DEFLATED) as bz:
            for _kind, fpath, name in PACK_KINDS:
                if os.path.exists(fpath):
                    try:
                        bz.write(fpath, name)
                    except OSError:
                        pass
    except Exception as e:                             # noqa: BLE001
        return {"ok": False, "error": "写入备份失败，未导入：%s" % e}

    cfg_map, sync_map, sync_global = _existing_password_maps()
    written = []
    try:
        for name, incoming in restored.items():
            kind = _NAME_TO_KIND[name]
            path = _NAME_TO_PATH[name]
            if kind in ("config", "sync"):
                tree = secure_store.decrypt_tree(incoming)
                _fill_local_passwords(kind, tree, cfg_map, sync_map, sync_global)
                payload = secure_store.encrypt_tree(tree)
            else:
                payload = incoming
            ok = config._write_json_atomic(path, payload, ensure_ascii=False)
            if not ok:
                return {"ok": False, "error": "写入 %s 失败（已备份原配置到 %s）" % (name, backup_path)}
            written.append(name)
    except Exception as e:                             # noqa: BLE001
        return {"ok": False, "error": "导入失败：%s（原配置备份在 %s）" % (e, backup_path)}
    return {"ok": True, "restored": written, "backup": backup_path,
            "restart_required": True}
