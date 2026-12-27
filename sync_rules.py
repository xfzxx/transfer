# -*- coding: utf-8 -*-
r"""同步纯规则（FreeFileSync 式）—— 不碰 IO、不碰 Tk，单测全覆盖。

设计见 docs/sync-design.md §3/§4.2。这里只有：
  * 分类（classify）与动作表（action_for）：输入是两端的 (size, mtime, precision) 或 None，
    以及可选的基线行；输出是分类/动作常量。
  * 容差、版本目录相对路径、保留名、扩展名过滤、冲突副本命名。
IO（扫描/哈希/传输/写基线）全部在 sync_core.py。

【时间的两种依据】
  * 没有基线（首次 / 新文件）：按大小 + mtime（或内容哈希）直接比；
  * 有基线：先看每一端「相对基线变没变」—— 这能绕开 FTP 上传不保留 mtime 的问题。
"""

import os
import fnmatch
import time

import config

# ---------------- 分类 ----------------

CAT_EQUAL = "equal"
CAT_LEFT_ONLY = "left_only"                     # 仅左端（新）
CAT_RIGHT_ONLY = "right_only"                   # 仅右端（新）
CAT_LEFT_AFTER_RIGHT_DELETE = "left_after_right_delete"    # 仅左端（右端曾删除）
CAT_RIGHT_AFTER_LEFT_DELETE = "right_after_left_delete"    # 仅右端（左端曾删除）
CAT_LEFT_NEWER = "left_newer"
CAT_RIGHT_NEWER = "right_newer"
CAT_CONFLICT = "conflict"
CAT_TIME_UNKNOWN = "time_unknown"
CAT_ERROR = "error"

CATEGORIES = (
    CAT_EQUAL, CAT_LEFT_ONLY, CAT_RIGHT_ONLY,
    CAT_LEFT_AFTER_RIGHT_DELETE, CAT_RIGHT_AFTER_LEFT_DELETE,
    CAT_LEFT_NEWER, CAT_RIGHT_NEWER, CAT_CONFLICT, CAT_TIME_UNKNOWN, CAT_ERROR,
)
CATEGORY_LABELS = {
    CAT_EQUAL: "相同",
    CAT_LEFT_ONLY: "仅左端（新）",
    CAT_RIGHT_ONLY: "仅右端（新）",
    CAT_LEFT_AFTER_RIGHT_DELETE: "仅左端（右端曾删除）",
    CAT_RIGHT_AFTER_LEFT_DELETE: "仅右端（左端曾删除）",
    CAT_LEFT_NEWER: "左端较新",
    CAT_RIGHT_NEWER: "右端较新",
    CAT_CONFLICT: "冲突",
    CAT_TIME_UNKNOWN: "时间不可用",
    CAT_ERROR: "错误",
}

# ---------------- 动作 ----------------

ACT_NONE = "none"
ACT_COPY_L2R = "copy_l2r"
ACT_COPY_R2L = "copy_r2l"
ACT_DELETE_L = "delete_l"
ACT_DELETE_R = "delete_r"
ACT_SKIP = "skip"
ACT_MANUAL = "manual"          # 双向冲突：必须人工选
ACT_KEEP_BOTH = "keep_both"    # 双向冲突人工选「保留两份」
ACT_RENAME_R = "rename_r"      # 跟随左端重命名：把右端旧路径改成新路径
ACT_RENAME_L = "rename_l"      # 跟随右端重命名：把左端旧路径改成新路径
ACT_COPY_DATED = "copy_dated_l2r"  # 备份模式右端较新：保留右端，左端内容另存日期副本

ACTION_LABELS = {
    ACT_NONE: "无动作",
    ACT_COPY_L2R: "复制 左→右",
    ACT_COPY_R2L: "复制 右→左",
    ACT_DELETE_L: "删除左端（进版本目录）",
    ACT_DELETE_R: "删除右端（进版本目录）",
    ACT_SKIP: "跳过",
    ACT_MANUAL: "待人工处理",
    ACT_KEEP_BOTH: "保留两份",
    ACT_RENAME_R: "改名（右端跟随）",
    ACT_RENAME_L: "改名（左端跟随）",
    ACT_COPY_DATED: "另存日期副本（左端内容）",
}

# 双向上的人工选择值
CHOICE_L2R = "l2r"
CHOICE_R2L = "r2l"
CHOICE_BOTH = "both"
CHOICE_SKIP = "skip"
TWO_WAY_CHOICES = (CHOICE_L2R, CHOICE_R2L, CHOICE_BOTH, CHOICE_SKIP)
CHOICE_LABELS = {
    CHOICE_L2R: "左→右",
    CHOICE_R2L: "右→左",
    CHOICE_BOTH: "保留两份",
    CHOICE_SKIP: "跳过",
}
CHOICE_ACTIONS = {
    CHOICE_L2R: ACT_COPY_L2R,
    CHOICE_R2L: ACT_COPY_R2L,
    CHOICE_BOTH: ACT_KEEP_BOTH,
    CHOICE_SKIP: ACT_SKIP,
}

# 已实现的模式。
SUPPORTED_VARIANTS = ("backup", "mirror", "update", "two-way", "custom")

# ---------------- 时间容差 ----------------

# 精度下限：'min' 的 LIST 时间被截到分钟，同分钟的两次修改区分不开 → 容差至少 60s。
_PRECISION_FLOOR = {"ns": 0, "s": 1, "min": 60}


def effective_tolerance(tolerance_s, prec_a=None, prec_b=None):
    """用户容差 + 两端时间精度下限，取大者。"""
    if isinstance(tolerance_s, bool) or not isinstance(tolerance_s, (int, float)):
        tol = float(config.SYNC_DEFAULT_TOLERANCE_S)
    else:
        tol = float(max(0, tolerance_s))
    floor = max(_PRECISION_FLOOR.get(prec_a, 0), _PRECISION_FLOOR.get(prec_b, 0))
    return max(tol, float(floor))


def times_equal(mtime_a, mtime_b, prec_a, prec_b, tolerance_s):
    if mtime_a is None or mtime_b is None:
        return False
    return abs(float(mtime_a) - float(mtime_b)) <= effective_tolerance(
        tolerance_s, prec_a, prec_b)


def _side_changed(side, base_size, base_mtime, base_prec, tolerance_s):
    """当前这一端相对基线是否变过。

    side = None（现在没有）或 (size, mtime, precision)。
    * 基线里没有这一端（base_size is None）：现在有 = 变了；
    * 基线有这一端：大小不等 = 变了；大小相等且时间都在 → 按容差比；任一时间缺失 → 只按大小。
    """
    if side is None:
        return base_size is not None
    size, mtime, prec = side
    if base_size is None:
        return True
    if size != base_size:
        return True
    if mtime is None or base_mtime is None:
        return False
    return not times_equal(mtime, base_mtime, prec, base_prec, tolerance_s)


def side_unchanged(side, base_size, base_mtime, base_prec, tolerance_s):
    """对外的「这一端没变」判据（引擎写基线/测试用）。"""
    return not _side_changed(side, base_size, base_mtime, base_prec, tolerance_s)


def _newer_or_conflict(l_mtime, r_mtime, l_prec, r_prec, tolerance_s):
    """mtime 分不出先后 → 冲突；分得出 → 左/右较新。"""
    if l_mtime is None or r_mtime is None:
        return CAT_CONFLICT
    if times_equal(l_mtime, r_mtime, l_prec, r_prec, tolerance_s):
        return CAT_CONFLICT
    return CAT_LEFT_NEWER if l_mtime > r_mtime else CAT_RIGHT_NEWER


def classify(left, right, baseline=None, *, mode=config.SYNC_DEFAULT_COMPARE,
             tolerance=config.SYNC_DEFAULT_TOLERANCE_S, content_equal=None):
    r"""两端当前状态 + 可选基线 → 分类常量。

    left/right: None（不存在）或 (size, mtime, precision[: 'ns'|'s'|'min'|None])。
    baseline:   None 或 dict（至少含 l_size/l_mtime/l_precision/r_size/r_mtime/r_precision，
                与 state_db.sync_state 一行同形）。
    mode:       time_size | content | size。
    content_equal: 调用方已算好的哈希是否相等（True/False）；None = 没算。
                * content 模式下：两端都存在时必须给 True/False；
                * 其它模式：两端都改过但大小相等时，引擎可按需算哈希后传 True 来「去冲突」。
    """
    if left is None and right is None:
        return CAT_EQUAL

    if baseline is not None:
        b_l_size = baseline.get("l_size")
        b_r_size = baseline.get("r_size")
        l_changed = _side_changed(left, b_l_size, baseline.get("l_mtime"),
                                  baseline.get("l_precision"), tolerance)
        r_changed = _side_changed(right, b_r_size, baseline.get("r_mtime"),
                                  baseline.get("r_precision"), tolerance)
        if left is not None and right is not None:
            if not l_changed and not r_changed:
                return CAT_EQUAL
            if l_changed and not r_changed:
                return CAT_LEFT_NEWER
            if r_changed and not l_changed:
                return CAT_RIGHT_NEWER
            # 两端都变过：哈希相等就不是冲突（同一份内容）
            if content_equal is True:
                return CAT_EQUAL
            return CAT_CONFLICT
        if left is not None:                       # 右端现在没有
            if b_r_size is None:
                return CAT_LEFT_ONLY                # 右端从来就没有过 → 新文件
            if l_changed:
                return CAT_CONFLICT                 # 右端删了，左端也改了 → 双向要人工
            return CAT_LEFT_AFTER_RIGHT_DELETE
        if right is not None:                      # 左端现在没有
            if b_l_size is None:
                return CAT_RIGHT_ONLY
            if r_changed:
                return CAT_CONFLICT
            return CAT_RIGHT_AFTER_LEFT_DELETE
        return CAT_EQUAL

    # ---- 没有基线 ----
    if left is None:
        return CAT_RIGHT_ONLY
    if right is None:
        return CAT_LEFT_ONLY
    l_size, l_mtime, l_prec = left
    r_size, r_mtime, r_prec = right

    if mode == "content":
        if content_equal is True:
            return CAT_EQUAL
        if content_equal is None:
            return CAT_CONFLICT          # 调用方没算哈希：保守按冲突
        return _newer_or_conflict(l_mtime, r_mtime, l_prec, r_prec, tolerance)

    if mode == "size":
        if l_size == r_size:
            return CAT_EQUAL
        return _newer_or_conflict(l_mtime, r_mtime, l_prec, r_prec, tolerance)

    # time_size（默认）
    if l_mtime is None or r_mtime is None:
        return CAT_TIME_UNKNOWN
    if times_equal(l_mtime, r_mtime, l_prec, r_prec, tolerance):
        return CAT_EQUAL if l_size == r_size else CAT_CONFLICT
    return CAT_LEFT_NEWER if l_mtime > r_mtime else CAT_RIGHT_NEWER


def needs_hash_check(category, left, right):
    """非 content 模式下，分类为冲突、两端都在且大小相等 → 按需算哈希去冲突。"""
    if category != CAT_CONFLICT or left is None or right is None:
        return False
    return left[0] == right[0]


def hash_equal_refines(category, content_equal):
    """哈希算完后的分类修正：相等 → 相同；否则保持冲突。"""
    if category == CAT_CONFLICT and content_equal is True:
        return CAT_EQUAL
    return category


# ---------------- 动作表 ----------------

_COPY_L2R_CATS = (CAT_LEFT_ONLY, CAT_LEFT_AFTER_RIGHT_DELETE, CAT_LEFT_NEWER,
                  CAT_RIGHT_NEWER, CAT_CONFLICT, CAT_TIME_UNKNOWN)
_RIGHT_ONLY_CATS = (CAT_RIGHT_ONLY, CAT_RIGHT_AFTER_LEFT_DELETE)


def action_for(variant, category, allow_delete=False, custom_rules=None):
    """模式 + 分类 + 删除门控 → 动作常量。纯函数，不判断"是否已实现"。"""
    if category == CAT_EQUAL:
        return ACT_NONE
    if category == CAT_ERROR:
        return ACT_SKIP

    if variant == "backup":
        # 备份不是镜像：右端较新时绝不覆盖它，也不把左端内容丢掉，
        # 而是把左端内容写成带日期的新副本（右端原文件不动）。
        if category == CAT_RIGHT_NEWER:
            return ACT_COPY_DATED
        # 源为准：左边有、右边没有/不同 → 左→右；右边独有 → 保留
        return ACT_COPY_L2R if category in _COPY_L2R_CATS else ACT_NONE

    if variant == "mirror":
        if category in _COPY_L2R_CATS:
            return ACT_COPY_L2R
        if category in _RIGHT_ONLY_CATS:
            return ACT_DELETE_R if allow_delete else ACT_SKIP
        return ACT_SKIP

    if variant == "update":
        if category in (CAT_LEFT_ONLY, CAT_LEFT_NEWER):
            return ACT_COPY_L2R
        if category in _RIGHT_ONLY_CATS:
            return ACT_NONE                 # 永不删；右端曾删除的也不补回
        # 右端较新 / 冲突 / 时间不可用 / 右端删后左端又改 → 一律跳过
        return ACT_SKIP

    if variant == "two-way":
        if category == CAT_LEFT_ONLY:
            return ACT_COPY_L2R
        if category == CAT_RIGHT_ONLY:
            return ACT_COPY_R2L
        if category == CAT_LEFT_NEWER:
            return ACT_COPY_L2R
        if category == CAT_RIGHT_NEWER:
            return ACT_COPY_R2L
        if category == CAT_LEFT_AFTER_RIGHT_DELETE:
            return ACT_DELETE_L if allow_delete else ACT_SKIP
        if category == CAT_RIGHT_AFTER_LEFT_DELETE:
            return ACT_DELETE_R if allow_delete else ACT_SKIP
        if category in (CAT_CONFLICT, CAT_TIME_UNKNOWN):
            return ACT_MANUAL
        return ACT_SKIP

    if variant == "custom":
        bucket = _CUSTOM_BUCKET.get(category)
        if bucket is None:
            return ACT_SKIP
        rules = custom_rules if isinstance(custom_rules, dict) \
            else config.SYNC_DEFAULT_CUSTOM_RULES
        act = rules.get(bucket, ACT_SKIP)
        if act not in config.SYNC_CUSTOM_ACTIONS:
            act = ACT_SKIP
        if act in (ACT_DELETE_L, ACT_DELETE_R) and not allow_delete:
            return ACT_SKIP
        return act

    raise ValueError("未知同步模式：%r" % (variant,))


_CUSTOM_BUCKET = {
    CAT_LEFT_ONLY: "left_only",
    CAT_LEFT_AFTER_RIGHT_DELETE: "left_only",
    CAT_RIGHT_ONLY: "right_only",
    CAT_RIGHT_AFTER_LEFT_DELETE: "right_only",
    CAT_LEFT_NEWER: "left_newer",
    CAT_RIGHT_NEWER: "right_newer",
    CAT_CONFLICT: "conflict",
    CAT_TIME_UNKNOWN: "conflict",
}


def describe_action(variant, category, action):
    """计划表「将执行」一列给人看的字样。"""
    if action == ACT_NONE:
        if category in _RIGHT_ONLY_CATS and variant in ("backup", "update"):
            return "保留"
        return "无动作"
    if action == ACT_SKIP:
        if variant == "mirror" and category in _RIGHT_ONLY_CATS:
            return "保留（删除未开启）"
        if variant == "update" and category == CAT_LEFT_AFTER_RIGHT_DELETE:
            return "跳过（不补回已删除）"
        if variant == "update" and category == CAT_RIGHT_NEWER:
            return "跳过（右端较新）"
        if category in (CAT_CONFLICT, CAT_TIME_UNKNOWN):
            return "跳过（无法判定）"
        return "跳过"
    if action == ACT_MANUAL:
        return "待人工处理"
    if action == ACT_COPY_DATED:
        return "另存日期副本（保留右端）"
    return ACTION_LABELS.get(action, action)


def action_for_choice(choice, l_exists, r_exists, allow_delete=False):
    """双向冲突的人工选择 → 动作（纯函数）。

    左→右 / 右→左 的语义是"让另一端变成所选这一端的样子"：
    所选端缺失时，就是把缺失传播到另一端（删除；受 allow_delete 门控）。
    保留两份只对两端都存在的情况有效。
    """
    if choice == CHOICE_SKIP:
        return ACT_SKIP
    if choice == CHOICE_L2R:
        if l_exists:
            return ACT_COPY_L2R
        return ACT_DELETE_R if allow_delete else ACT_SKIP
    if choice == CHOICE_R2L:
        if r_exists:
            return ACT_COPY_R2L
        return ACT_DELETE_L if allow_delete else ACT_SKIP
    if choice == CHOICE_BOTH:
        return ACT_KEEP_BOTH if (l_exists and r_exists) else ACT_SKIP
    raise ValueError("未知冲突选择：%r" % (choice,))


# ---------------- 路径 / 保留名 / 过滤 ----------------

def normalize_rel(path):
    """相对路径统一成 '/' 分隔、无首尾斜杠。只做这一件事（不做大小写折叠）。"""
    s = str(path).replace("\\", "/").strip()
    while s.startswith("./"):
        s = s[2:]
    return s.strip("/")


def version_rel_path(stamp, rel, n=0, naming="time_folder"):
    """版本目录里的相对路径。

    naming:
      * time_folder（默认/旧版）：`<stamp>/<rel>`；
      * time_file：保留相对目录，文件名后加 ` <stamp>`（扩展名前）；
      * replace：`<rel>`，同路径覆盖旧版本；重复时加 `-1`、`-2`。
    """
    rel = normalize_rel(rel)
    stamp = normalize_rel(stamp)
    if naming == "time_file" and rel:
        head, sep, base = rel.rpartition("/")
        stem, dot, ext = base.rpartition(".")
        if not dot or stem == "":
            name = base + " " + stamp
        else:
            # FFS Time stamp [File] 形状：File.txt -> "File.txt <stamp>.txt"
            name = base + " " + stamp + "." + ext
        if n and n > 0:
            name += "-%d" % n
        return (head + sep if sep else "") + name
    if n and n > 0 and rel:
        head, sep, base = rel.rpartition("/")
        rel = (head + sep if sep else "") + base + "-%d" % n
    if naming == "replace" and rel:
        return rel
    if stamp and rel:
        return stamp + "/" + rel
    return stamp or rel


def is_reserved_rel(rel):
    """扫描时跳过的保留名：.transfer_versions 任意一级 / 临时文件前缀 / *.part。"""
    rel = normalize_rel(rel)
    if not rel:
        return True
    parts = rel.split("/")
    if any(p == config.SYNC_VERSION_DIR for p in parts):
        return True
    base = parts[-1]
    if base.startswith(config.SYNC_TMP_TAG):
        return True
    if base.endswith(config.SYNC_PART_SUFFIX):
        return True
    return False


def is_reserved_name(name, version_dir=None):
    """扫描里已经保证父目录不是保留名的场景：只看当前 entry 名字，不再 normalize/split 整条路径。"""
    return (name == (version_dir or config.SYNC_VERSION_DIR)
            or name.startswith(config.SYNC_TMP_TAG)
            or name.endswith(config.SYNC_PART_SUFFIX))


def parse_extensions(text):
    """'.dcm,.txt' / 'dcm;txt' → frozenset({'.dcm', '.txt'})；空 → None。"""
    if not text:
        return None
    exts = set()
    for part in str(text).replace(";", ",").split(","):
        e = part.strip().lower()
        if not e:
            continue
        if not e.startswith("."):
            e = "." + e
        exts.add(e)
    return frozenset(exts) if exts else None


def matches_filter(rel, extensions):
    """extensions 为 None → 全收；否则按扩展名（不区分大小写）。"""
    if extensions is None:
        return True
    _, ext = os.path.splitext(str(rel))
    return ext.lower() in extensions


def _filter_tokens(text):
    if not text:
        return []
    return [p.strip() for p in
            str(text).replace("|", ",").replace("\n", ",")
            .replace(";", ",").replace("\r", ",").split(",")
            if p.strip()]


def parse_patterns(text):
    """FFS 过滤短语 → 小写通配符列表。

    支持 `|`/换行/逗号/分号分隔、前导路径分隔符、结尾 `:`（仅文件）、结尾 `/`（目录匹配，
    等价于目录下所有文件）；通配符 `*`/`?`/`?*` 交给 fnmatch。
    """
    out = []
    for part in _filter_tokens(text):
        p = part.lower().replace("\\", "/")
        p = p.lstrip("/")
        if p.endswith(":"):
            p = p[:-1]
        if p.endswith("/"):
            p = p + "*"
        if p:
            out.append(p)
    return out


def build_filter(job, pair=None):
    """从同步任务配置造出一次扫描用的过滤条件（now 在扫描开始时取一次）。"""
    exts = parse_extensions(job.get("file_filter"))
    include = parse_patterns(job.get("include_patterns"))
    exclude = parse_patterns(job.get("exclude_patterns"))
    pair_include = parse_patterns((pair or {}).get("include_patterns"))
    pair_exclude = parse_patterns((pair or {}).get("exclude_patterns"))
    include_tokens = (_filter_tokens(job.get("include_patterns"))
                      + _filter_tokens((pair or {}).get("include_patterns")))
    no_empty_dirs = bool(include_tokens) and all(
        t.endswith(":") for t in include_tokens)
    exclude_dirs = []
    for raw in (_filter_tokens(job.get("exclude_patterns"))
                + _filter_tokens((pair or {}).get("exclude_patterns"))):
        if raw.endswith("/") or raw.endswith("\\"):
            p = raw.lower().replace("\\", "/").lstrip("/").rstrip("/")
            if p:
                exclude_dirs.append(p)
    include_dirs = []
    for raw in include_tokens:
        if raw.endswith("/") or raw.endswith("\\"):
            p = raw.lower().replace("\\", "/").lstrip("/").rstrip("/")
            if p:
                include_dirs.append(p)
    min_size = int(job.get("min_size_kb") or 0) * 1024
    max_size = int(job.get("max_size_kb") or 0) * 1024
    min_age = int(job.get("min_age_days") or 0) * 86400
    max_age = int(job.get("max_age_days") or 0) * 86400
    if not (exts or include or exclude or pair_include or pair_exclude
            or min_size or max_size or min_age or max_age):
        return None                    # 没有任何过滤 → 扫描时省掉逐文件调用
    return {
        "exts": exts, "include": include, "exclude": exclude,
        "pair_include": pair_include, "pair_exclude": pair_exclude,
        "no_empty_dirs": no_empty_dirs,
        "exclude_dirs": exclude_dirs,
        "include_dirs": include_dirs,
        "min_size": min_size, "max_size": max_size,
        "min_age": min_age, "max_age": max_age, "now": time.time(),
    }


def passes_filter(rel, size, mtime, flt):
    """扫描时的统一过滤入口。

    flt 可以是 None / 扩展名集合（老接口）/ build_filter() 的 dict。
    顺序：扩展名 → include → exclude → 大小 → 时间年龄。年龄过滤遇到 mtime 缺失时
    保守排除（不能判断年龄的文件不参与，避免误传/误删）。
    """
    if not flt:
        return True
    if not isinstance(flt, dict):
        return matches_filter(rel, flt)
    if not matches_filter(rel, flt.get("exts")):
        return False
    low = str(rel).lower()
    inc = flt.get("include") or []
    if inc and not any(fnmatch.fnmatchcase(low, p) for p in inc):
        return False
    pinc = flt.get("pair_include") or []
    if pinc and not any(fnmatch.fnmatchcase(low, p) for p in pinc):
        return False
    exc = flt.get("exclude") or []
    if exc and any(fnmatch.fnmatchcase(low, p) for p in exc):
        return False
    pexc = flt.get("pair_exclude") or []
    if pexc and any(fnmatch.fnmatchcase(low, p) for p in pexc):
        return False
    try:
        size = int(size or 0)
    except (TypeError, ValueError):
        size = 0
    if flt.get("min_size") and size < flt["min_size"]:
        return False
    if flt.get("max_size") and size > flt["max_size"]:
        return False
    if flt.get("min_age") or flt.get("max_age"):
        if mtime is None:
            return False
        age = flt.get("now", time.time()) - mtime
        if flt.get("min_age") and age < flt["min_age"]:
            return False
        if flt.get("max_age") and age > flt["max_age"]:
            return False
    return True


def dir_excluded(rel_dir, flt):
    """目录是否被 exclude 的“仅目录”模式命中（含其子目录）。"""
    if not flt:
        return False
    patterns = flt.get("exclude_dirs") or []
    if not patterns:
        return False
    parts = str(rel_dir or "").lower().replace("\\", "/").split("/")
    for i in range(1, len(parts) + 1):
        prefix = "/".join(parts[:i])
        if any(fnmatch.fnmatchcase(prefix, p) for p in patterns):
            return True
    return False


def dir_included(rel_dir, flt):
    """有显式 include 目录模式时，只允许其匹配目录及其后代创建空目录。"""
    if not flt:
        return True
    patterns = flt.get("include_dirs") or []
    if not patterns:
        return True
    parts = str(rel_dir or "").lower().replace("\\", "/").split("/")
    for i in range(1, len(parts) + 1):
        prefix = "/".join(parts[:i])
        if any(fnmatch.fnmatchcase(prefix, p) for p in patterns):
            return True
    return False


def conflict_copy_rel(rel, stamp, n=0):
    """「保留两份」时右端内容另存的名字：`<stem>.conflict-<stamp><ext>`。"""
    rel = normalize_rel(rel)
    head, sep, base = rel.rpartition("/")
    idx = ("-%d" % n) if n else ""
    if "." in base and not base.startswith("."):
        stem, _, ext = base.rpartition(".")
        name = "%s.conflict-%s%s.%s" % (stem, stamp, idx, ext)
    else:
        name = "%s.conflict-%s%s" % (base, stamp, idx)
    return (head + sep if sep else "") + name


def dated_copy_rel(rel, day, n=0):
    """备份模式右端较新时，左端内容另存的日期副本名：`原名_YYYYMMDD.扩展名`。

    n=0 无后缀；同一日期已有不同内容的同名副本时 n=1 起加 `_1`、`_2`。
    """
    rel = normalize_rel(rel)
    head, sep, base = rel.rpartition("/")
    suffix = ("_%d" % n) if n else ""
    if "." in base and not base.startswith("."):
        stem, _, ext = base.rpartition(".")
        name = "%s_%s%s.%s" % (stem, day, suffix, ext)
    else:
        name = "%s_%s%s" % (base, day, suffix)
    return (head + sep if sep else "") + name
