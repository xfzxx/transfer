# -*- coding: utf-8 -*-
"""FreeFileSync .ffs_batch / .ffs_gui XML 导入（只读、导入到本项目 job 模型）。

标签/枚举对照 FreeFileSync/Source/config.cpp（XmlFormat 23）。
只支持本地路径；远程路径、每对独立 Compare/Synchronize 暂不支持。
"""
import base64
import os
import urllib.parse
import xml.etree.ElementTree as ET

import config
import sync_rules as R


def _parse_remote_path(phrase, profile_name):
    """FFS ftp:// / sftp:// 路径短语 → (endpoint, profile) 或 None。"""
    raw = (phrase or "").strip()
    low = raw.lower()
    if low.startswith("ftp://"):
        scheme = "ftp"
    elif low.startswith("sftp://"):
        scheme = "sftp"
    else:
        return None
    base, _sep, opt_str = raw.partition("|")
    opts = [x.strip() for x in opt_str.split("|") if x.strip()]
    try:
        u = urllib.parse.urlsplit(base)
    except ValueError:
        return None
    if not u.hostname:
        return None
    user = urllib.parse.unquote(u.username or "")
    password = urllib.parse.unquote(u.password or "")
    keyfile = ""
    use_agent = False
    timeout = 0
    for opt in opts:
        if opt.startswith("pass64="):
            try:
                password = base64.b64decode(
                    opt.split("=", 1)[1]).decode("utf-8")
            except Exception:
                pass
        elif opt.startswith("keyfile="):
            keyfile = opt.split("=", 1)[1]
        elif opt == "agent":
            use_agent = True
        elif opt.startswith("timeout="):
            try:
                timeout = int(opt.split("=", 1)[1])
            except ValueError:
                timeout = 0
    port = u.port or (21 if scheme == "ftp" else 22)
    tls_mode = "explicit" if (scheme == "ftp" and "ssl" in opts) else "none"
    compress = bool(scheme == "sftp" and "zlib" in opts)
    remote_dir = u.path or "/"
    if not remote_dir.startswith("/"):
        remote_dir = "/" + remote_dir
    profile = {
        "name": profile_name, "host": u.hostname, "port": port,
        "user": user, "password": password, "remote_dir": "/",
        "tls_mode": tls_mode,
        "allow_selfsigned": bool(scheme == "ftp" and "ssl" in opts),
        "compress": compress, "keyfile": keyfile,
        "use_agent": use_agent, "timeout": timeout,
    }
    endpoint = {"kind": scheme, "path": remote_dir,
                "profile": profile_name}
    return endpoint, profile


def _remote_phrase(endpoint, pmap):
    if endpoint.get("kind") == "local":
        return endpoint.get("path") or ""
    kind = endpoint.get("kind")
    if kind not in ("ftp", "sftp"):
        raise ValueError("不支持的端点类型：%s" % kind)
    profile = pmap.get(endpoint.get("profile")) or {}
    if not profile.get("host"):
        raise ValueError("导出远程路径缺少配置：%s" % endpoint.get("profile"))
    scheme = "ftp" if kind == "ftp" else "sftp"
    user = urllib.parse.quote(str(profile.get("user") or ""), safe="")
    pwd = urllib.parse.quote(str(profile.get("password") or ""), safe="")
    cred = ""
    if user:
        cred = user + ((":" + pwd) if pwd else "") + "@"
    host = str(profile.get("host"))
    if ":" in host and not host.startswith("["):
        host = "[" + host + "]"
    port = int(profile.get("port") or (21 if kind == "ftp" else 22))
    default_port = 21 if kind == "ftp" else 22
    hostport = host + ((":" + str(port)) if port != default_port else "")
    path = endpoint.get("path") or "/"
    if not path.startswith("/"):
        path = "/" + path
    opts = []
    if kind == "ftp" and profile.get("tls_mode") == "explicit":
        opts.append("ssl")
    if kind == "sftp" and profile.get("compress"):
        opts.append("zlib")
    if kind == "sftp" and profile.get("keyfile"):
        opts.append("keyfile=" + str(profile.get("keyfile")))
    if kind == "sftp" and profile.get("use_agent"):
        opts.append("agent")
    if profile.get("timeout"):
        opts.append("timeout=%d" % int(profile["timeout"]))
    return "%s://%s%s%s%s" % (
        scheme, cred, hostport, path, ("|" + "|".join(opts)) if opts else "")


def _text(node, tag, default=None):
    if node is None:
        return default
    el = node.find(tag)
    if el is None or el.text is None:
        return default
    return el.text.strip()


def _attr(node, name, default=None):
    if node is None:
        return default
    return node.get(name, default)


def _action_for_dir(bucket, direction):
    if bucket == "left_only":
        return {"right": R.ACT_COPY_L2R, "left": R.ACT_DELETE_L,
                "none": R.ACT_NONE}.get(direction, R.ACT_NONE)
    if bucket == "right_only":
        return {"left": R.ACT_COPY_R2L, "right": R.ACT_DELETE_R,
                "none": R.ACT_NONE}.get(direction, R.ACT_NONE)
    if bucket == "left_newer":
        return {"right": R.ACT_COPY_L2R, "left": R.ACT_COPY_R2L,
                "none": R.ACT_NONE}.get(direction, R.ACT_NONE)
    if bucket == "right_newer":
        return {"left": R.ACT_COPY_R2L, "right": R.ACT_COPY_L2R,
                "none": R.ACT_NONE}.get(direction, R.ACT_NONE)
    return R.ACT_NONE


def _size_kb(node, tag):
    el = node.find(tag) if node is not None else None
    if el is None or not (el.text or "").strip():
        return None
    try:
        val = float(el.text.strip())
    except ValueError:
        return None
    unit = (el.get("Unit") or "KB").strip().lower()
    if unit in ("b", "byte", "bytes"):
        val /= 1024.0
    elif unit in ("kb", "kib"):
        pass
    elif unit in ("mb", "mib"):
        val *= 1024.0
    elif unit in ("gb", "gib"):
        val *= 1024.0 * 1024.0
    return int(round(val))


def _time_days(node, tag):
    el = node.find(tag) if node is not None else None
    if el is None or not (el.text or "").strip():
        return None
    try:
        val = float(el.text.strip())
    except ValueError:
        return None
    unit = (el.get("Type") or "Days").strip().lower()
    if unit in ("hour", "hours"):
        val /= 24.0
    elif unit in ("minute", "minutes"):
        val /= 1440.0
    return int(round(val))


def _filter_fields(node):
    out = {}
    if node is None:
        return out
    inc = node.find("Include")
    exc = node.find("Exclude")
    if inc is not None:
        vals = [x.strip() for x in (inc.itertext()) if x and x.strip()]
        if vals:
            out["include_patterns"] = "\n".join(vals)
    if exc is not None:
        vals = [x.strip() for x in (exc.itertext()) if x and x.strip()]
        if vals:
            out["exclude_patterns"] = "\n".join(vals)
    lo = _size_kb(node, "SizeMin")
    hi = _size_kb(node, "SizeMax")
    if lo is not None:
        out["min_size_kb"] = lo
    if hi is not None:
        out["max_size_kb"] = hi
    age_lo = _time_days(node, "TimeSpan")
    if age_lo is not None:
        out["max_age_days"] = age_lo
    return out


def _parse_sync_fields(sync):
    """解析 Synchronize 节点为本项目 job/pair 覆盖字段（FFS XmlFormat 23）。"""
    if sync is None:
        return {}
    rules = {"left_only": R.ACT_NONE, "right_only": R.ACT_NONE,
             "left_newer": R.ACT_NONE, "right_newer": R.ACT_NONE,
             "conflict": R.ACT_NONE}
    use_changes = False
    diffs = sync.find("Differences")
    if diffs is not None:
        rules["left_only"] = _action_for_dir(
            "left_only", _attr(diffs, "LeftOnly", "none"))
        rules["right_only"] = _action_for_dir(
            "right_only", _attr(diffs, "RightOnly", "none"))
        rules["left_newer"] = _action_for_dir(
            "left_newer", _attr(diffs, "LeftNewer", "none"))
        rules["right_newer"] = _action_for_dir(
            "right_newer", _attr(diffs, "RightNewer", "none"))
    else:
        changes = sync.find("Changes")
        if changes is None:
            raise ValueError("FFS Synchronize 缺少 Differences/Changes")
        use_changes = True
        left = changes.find("Left")
        right = changes.find("Right")
        rules["left_only"] = _action_for_dir(
            "left_only", _attr(left, "Create", "none"))
        rules["right_only"] = _action_for_dir(
            "right_only", _attr(right, "Create", "none"))
        rules["left_newer"] = _action_for_dir(
            "left_newer", _attr(left, "Update", "none"))
        rules["right_newer"] = _action_for_dir(
            "right_newer", _attr(right, "Update", "none"))
    allow_delete = any(v in (R.ACT_DELETE_L, R.ACT_DELETE_R)
                       for v in rules.values())
    policy = (sync.findtext("DeletionPolicy") or "Versioning").strip()
    delete_mode = {"Permanent": "permanent", "RecycleBin": "recycle",
                   "Versioning": "version"}.get(policy, "version")
    ver = sync.find("VersioningFolder")
    vstyle = _attr(ver, "Style", "TimeStamp-Folder")
    naming = {"Replace": "replace", "TimeStamp-Folder": "time_folder",
              "TimeStamp-File": "time_file"}.get(vstyle, "time_folder")
    vdir = (ver.text or "").strip() if ver is not None else ""
    if (not vdir or os.path.isabs(vdir) or vdir.startswith("\\")
            or ":" in vdir):
        vdir = config.SYNC_VERSION_DIR
    def _int_attr(name):
        if ver is None or not _attr(ver, name):
            return 0
        try:
            return int(_attr(ver, name))
        except ValueError:
            return 0
    return {
        "variant": "custom", "custom_rules": rules,
        "custom_use_changes": use_changes, "allow_delete": allow_delete,
        "delete_mode": delete_mode, "version_naming": naming,
        "version_dir": vdir, "version_keep_days": _int_attr("MaxAge"),
        "version_keep_max": _int_attr("MaxCount"),
        "version_keep_min": _int_attr("MinCount"),
    }


def import_ffs_batch(path):
    """读 .ffs_batch/.ffs_gui，返回 _clean_sync_job 后的 job dict。"""
    tree = ET.parse(path)
    root = tree.getroot()
    if root.tag != "FreeFileSync":
        raise ValueError("不是 FreeFileSync XML：根节点=%r" % root.tag)
    compare = root.find("Compare")
    if compare is None:
        raise ValueError("FFS XML 缺少 Compare")
    cmp_map = {"TimeAndSize": "time_size", "Content": "content",
               "Size": "size"}
    compare_mode = cmp_map.get(_attr(compare, "Variant", "TimeAndSize"))
    if compare_mode is None:
        raise ValueError("不支持的 Compare Variant：%s" % _attr(compare, "Variant"))
    sym_map = {"Exclude": "skip", "Direct": "as_link", "Follow": "follow"}
    symlink_mode = sym_map.get(_attr(compare, "Symlinks", "Exclude"), "skip")

    sync = root.find("Synchronize")
    if sync is None:
        raise ValueError("FFS XML 缺少 Synchronize")
    rules = {"left_only": R.ACT_NONE, "right_only": R.ACT_NONE,
             "left_newer": R.ACT_NONE, "right_newer": R.ACT_NONE,
             "conflict": R.ACT_NONE}
    use_changes = False
    diffs = sync.find("Differences")
    if diffs is not None:
        rules["left_only"] = _action_for_dir(
            "left_only", _attr(diffs, "LeftOnly", "none"))
        rules["right_only"] = _action_for_dir(
            "right_only", _attr(diffs, "RightOnly", "none"))
        rules["left_newer"] = _action_for_dir(
            "left_newer", _attr(diffs, "LeftNewer", "none"))
        rules["right_newer"] = _action_for_dir(
            "right_newer", _attr(diffs, "RightNewer", "none"))
    else:
        changes = sync.find("Changes")
        if changes is None:
            raise ValueError("FFS XML 缺少 Differences/Changes")
        use_changes = True
        left = changes.find("Left")
        right = changes.find("Right")
        rules["left_only"] = _action_for_dir(
            "left_only", _attr(left, "Create", "none"))
        rules["right_only"] = _action_for_dir(
            "right_only", _attr(right, "Create", "none"))
        rules["left_newer"] = _action_for_dir(
            "left_newer", _attr(left, "Update", "none"))
        rules["right_newer"] = _action_for_dir(
            "right_newer", _attr(right, "Update", "none"))

    allow_delete = any(v in (R.ACT_DELETE_L, R.ACT_DELETE_R)
                       for v in rules.values())
    policy = (sync.findtext("DeletionPolicy") or "Versioning").strip()
    delete_mode = {"Permanent": "permanent", "RecycleBin": "recycle",
                   "Versioning": "version"}.get(policy, "version")
    ver = sync.find("VersioningFolder")
    vstyle = _attr(ver, "Style", "TimeStamp-Folder")
    naming = {"Replace": "replace", "TimeStamp-Folder": "time_folder",
              "TimeStamp-File": "time_file"}.get(vstyle, "time_folder")
    vdir = (ver.text or "").strip() if ver is not None else ""
    if (not vdir or os.path.isabs(vdir) or vdir.startswith("\\")
            or ":" in vdir):
        vdir = config.SYNC_VERSION_DIR
    keep = None
    if ver is not None and naming != "replace" and _attr(ver, "MaxAge"):
        try:
            keep = int(_attr(ver, "MaxAge"))
        except ValueError:
            keep = None
    keep_max = None
    if ver is not None and naming != "replace" and _attr(ver, "MaxCount"):
        try:
            keep_max = int(_attr(ver, "MaxCount"))
        except ValueError:
            keep_max = None
    keep_min = None
    if ver is not None and naming != "replace" and _attr(ver, "MinCount"):
        try:
            keep_min = int(_attr(ver, "MinCount"))
        except ValueError:
            keep_min = None

    filt = root.find("Filter")
    common = _filter_fields(filt)
    pairs = []
    remote_profiles = []
    fp = root.find("FolderPairs")
    if fp is None:
        raise ValueError("FFS XML 缺少 FolderPairs")
    for i, pair in enumerate(fp.findall("Pair"), 1):
        left_path = (pair.findtext("Left") or "").strip()
        right_path = (pair.findtext("Right") or "").strip()
        if not left_path or not right_path:
            raise ValueError("FFS FolderPair 缺少 Left/Right")
        def _endpoint(text, side, i=i):
            parsed = _parse_remote_path(
                text, "ffs-%d-%s" % (i, side))
            if parsed is not None:
                ep, prof = parsed
                remote_profiles.append(prof)
                return ep
            if text.lower().startswith(("ftp://", "ftps://", "sftp://")):
                raise ValueError("无法解析 FFS 远程路径：%s" % text)
            return {"kind": "local", "path": text}

        left_ep = _endpoint(left_path, "left")
        right_ep = _endpoint(right_path, "right")
        pair_job = {"id": "p-%d" % i,
                    "left": left_ep, "right": right_ep}
        pair_cmp = pair.find("Compare")
        if pair_cmp is not None:
            pv = _attr(pair_cmp, "Variant")
            if pv in cmp_map:
                pair_job["compare"] = cmp_map[pv]
        pair_sync = pair.find("Synchronize")
        if pair_sync is not None:
            pair_job.update(_parse_sync_fields(pair_sync))
        pair_job.update(_filter_fields(pair.find("Filter")))
        pairs.append(pair_job)
    if not pairs:
        raise ValueError("FFS FolderPairs 为空")

    batch = root.find("Batch")
    cancel = (_text(batch, "ErrorDialog", "Show") == "Cancel")
    job = {
        "id": "ffs-" + os.path.basename(path),
        "name": os.path.splitext(os.path.basename(path))[0],
        "variant": "custom",
        "compare": compare_mode,
        "symlink_mode": symlink_mode,
        "allow_delete": allow_delete,
        "custom_rules": rules,
        "custom_use_changes": use_changes,
        "delete_mode": delete_mode,
        "version_naming": naming,
        "version_dir": vdir,
        "version_keep_days": keep,
        "version_keep_max": keep_max or 0,
        "version_keep_min": keep_min or 0,
        "cancel_on_error": cancel,
        "pairs": pairs,
        "profiles": remote_profiles,
    }
    job.update(common)
    return config._clean_sync_job(job)


def _dir_for_action(bucket, action):
    if bucket == "left_only":
        return {R.ACT_COPY_L2R: "right", R.ACT_DELETE_L: "left"}.get(
            action, "none")
    if bucket == "right_only":
        return {R.ACT_COPY_R2L: "left", R.ACT_DELETE_R: "right"}.get(
            action, "none")
    if bucket in ("left_newer", "right_newer"):
        return {R.ACT_COPY_L2R: "right", R.ACT_COPY_R2L: "left"}.get(
            action, "none")
    return "none"


def _write_sync_fields(parent, cfg):
    """写 Synchronize 子节点（Differences/DeletionPolicy/VersioningFolder）。"""
    rules = cfg.get("custom_rules") or {}
    diffs = ET.SubElement(parent, "Differences")
    for attr, bucket, cat in (
            ("LeftOnly", "left_only", R.CAT_LEFT_ONLY),
            ("RightOnly", "right_only", R.CAT_RIGHT_ONLY),
            ("LeftNewer", "left_newer", R.CAT_LEFT_NEWER),
            ("RightNewer", "right_newer", R.CAT_RIGHT_NEWER)):
        act = R.action_for(cfg.get("variant"), cat,
                           allow_delete=bool(cfg.get("allow_delete")),
                           custom_rules=rules)
        diffs.set(attr, _dir_for_action(bucket, act))
    ET.SubElement(parent, "DeletionPolicy").text = {
        "version": "Versioning", "recycle": "RecycleBin",
        "permanent": "Permanent"}.get(cfg.get("delete_mode"), "Versioning")
    ver = ET.SubElement(parent, "VersioningFolder", {
        "Style": {"time_folder": "TimeStamp-Folder",
                  "time_file": "TimeStamp-File",
                  "replace": "Replace"}.get(cfg.get("version_naming"),
                                             "TimeStamp-Folder")})
    if cfg.get("version_keep_days") and cfg.get("version_naming") != "replace":
        ver.set("MaxAge", str(int(cfg["version_keep_days"])))
    if (cfg.get("version_keep_max") and
            cfg.get("version_naming") != "replace"):
        ver.set("MaxCount", str(int(cfg["version_keep_max"])))
    if (cfg.get("version_keep_min") and
            cfg.get("version_naming") != "replace"):
        ver.set("MinCount", str(int(cfg["version_keep_min"])))
    ver.text = cfg.get("version_dir") or config.SYNC_VERSION_DIR


def export_ffs_batch(job, path, profiles=None):
    """把本项目 job 导出为 FreeFileSync BATCH XML（本地或本项目 profile 远程路径）。"""
    job = config._clean_sync_job(job)
    if not job:
        raise ValueError("无效同步任务")
    pmap = {}
    for p in (profiles or ()):
        if isinstance(p, dict) and p.get("name"):
            pmap[p["name"]] = p
    for p in (job.get("profiles") or ()):
        if isinstance(p, dict) and p.get("name"):
            pmap[p["name"]] = p
    root = ET.Element("FreeFileSync", {"XmlType": "BATCH", "XmlFormat": "23"})
    cmp_variant = {"time_size": "TimeAndSize", "content": "Content",
                   "size": "Size"}.get(job.get("compare"), "TimeAndSize")
    sym = {"skip": "Exclude", "as_link": "Direct",
           "follow": "Follow"}.get(job.get("symlink_mode"), "Exclude")
    ET.SubElement(root, "Compare", {"Variant": cmp_variant, "Symlinks": sym})
    sync = ET.SubElement(root, "Synchronize")
    rules = job.get("custom_rules") or {}
    diffs = ET.SubElement(sync, "Differences")
    for attr, bucket, cat in (
            ("LeftOnly", "left_only", R.CAT_LEFT_ONLY),
            ("RightOnly", "right_only", R.CAT_RIGHT_ONLY),
            ("LeftNewer", "left_newer", R.CAT_LEFT_NEWER),
            ("RightNewer", "right_newer", R.CAT_RIGHT_NEWER)):
        act = R.action_for(job.get("variant"), cat,
                           allow_delete=bool(job.get("allow_delete")),
                           custom_rules=rules)
        diffs.set(attr, _dir_for_action(bucket, act))
    ET.SubElement(sync, "DeletionPolicy").text = {
        "version": "Versioning", "recycle": "RecycleBin",
        "permanent": "Permanent"}.get(job.get("delete_mode"), "Versioning")
    ver = ET.SubElement(sync, "VersioningFolder", {
        "Style": {"time_folder": "TimeStamp-Folder",
                  "time_file": "TimeStamp-File",
                  "replace": "Replace"}.get(job.get("version_naming"),
                                             "TimeStamp-Folder")})
    if job.get("version_keep_days") and job.get("version_naming") != "replace":
        ver.set("MaxAge", str(int(job["version_keep_days"])))
    if (job.get("version_keep_max") and
            job.get("version_naming") != "replace"):
        ver.set("MaxCount", str(int(job["version_keep_max"])))
    if (job.get("version_keep_min") and
            job.get("version_naming") != "replace"):
        ver.set("MinCount", str(int(job["version_keep_min"])))
    ver.text = job.get("version_dir") or config.SYNC_VERSION_DIR
    flt = ET.SubElement(root, "Filter")
    ET.SubElement(flt, "Include").text = job.get("include_patterns") or ""
    ET.SubElement(flt, "Exclude").text = job.get("exclude_patterns") or ""
    for tag, key in (("SizeMin", "min_size_kb"), ("SizeMax", "max_size_kb")):
        if job.get(key):
            el = ET.SubElement(flt, tag, {"Unit": "KB"})
            el.text = str(job[key])
    if job.get("max_age_days"):
        el = ET.SubElement(flt, "TimeSpan", {"Type": "Days"})
        el.text = str(job["max_age_days"])
    fps = ET.SubElement(root, "FolderPairs")
    for i, pair in enumerate(job.get("pairs") or (), 1):
        p = ET.SubElement(fps, "Pair")
        ET.SubElement(p, "Left").text = _remote_phrase(
            pair.get("left") or {}, pmap)
        ET.SubElement(p, "Right").text = _remote_phrase(
            pair.get("right") or {}, pmap)
        if pair.get("compare"):
            pv = {"time_size": "TimeAndSize", "content": "Content",
                  "size": "Size"}.get(pair["compare"], "TimeAndSize")
            ET.SubElement(p, "Compare", {"Variant": pv, "Symlinks": sym})
        sync_keys = ("variant", "custom_rules", "custom_use_changes",
                     "allow_delete", "delete_mode", "version_naming",
                     "version_dir", "version_keep_days",
                     "version_keep_max", "version_keep_min")
        if any(k in pair for k in sync_keys):
            merged = dict(job)
            merged.update({k: pair[k] for k in sync_keys if k in pair})
            _write_sync_fields(ET.SubElement(p, "Synchronize"), merged)
        if (pair.get("include_patterns") or pair.get("exclude_patterns")):
            pf = ET.SubElement(p, "Filter")
            ET.SubElement(pf, "Include").text = \
                pair.get("include_patterns") or ""
            ET.SubElement(pf, "Exclude").text = \
                pair.get("exclude_patterns") or ""
    batch = ET.SubElement(root, "Batch")
    ET.SubElement(batch, "ErrorDialog").text = (
        "Cancel" if job.get("cancel_on_error") else "Show")
    ET.SubElement(batch, "PostSyncAction").text = "None"
    tree = ET.ElementTree(root)
    try:
        ET.indent(tree, space="  ")
    except Exception:
        pass
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return path
