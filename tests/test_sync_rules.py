# -*- coding: utf-8 -*-
"""同步纯规则判据：分类、动作表、容差、版本路径、过滤。"""
import pytest

import sync_rules as R


def bl(ls, lm, lp, rs, rm, rp):
    return {"l_size": ls, "l_mtime": lm, "l_precision": lp,
            "r_size": rs, "r_mtime": rm, "r_precision": rp}


# ---------------- 容差 ----------------

def test_effective_tolerance_and_precision_floor():
    assert R.effective_tolerance(2, "ns", "ns") == 2
    assert R.effective_tolerance(2, "s", "ns") == 2
    assert R.effective_tolerance(2, "min", "ns") == 60
    assert R.effective_tolerance(0, "s", "s") == 1
    assert R.effective_tolerance(120, "min", "min") == 120
    assert R.effective_tolerance("x", "ns", "ns") == 2
    assert R.times_equal(100, 159, "min", "min", 2) is True
    assert R.times_equal(100, 161, "min", "min", 2) is False
    assert R.times_equal(None, 100, "s", "s", 2) is False


# ---------------- 无基线分类 ----------------

def test_classify_time_size_no_baseline():
    L = (100, 1000, "s")
    assert R.classify(L, (100, 1001, "s")) == R.CAT_EQUAL          # 容差内 + 大小同
    assert R.classify(L, (100, 1005, "s")) == R.CAT_RIGHT_NEWER
    assert R.classify(L, (100, 995, "s")) == R.CAT_LEFT_NEWER
    assert R.classify(L, (101, 1000, "s")) == R.CAT_CONFLICT       # 时间同、大小不同
    assert R.classify(L, (101, 1005, "s")) == R.CAT_RIGHT_NEWER    # 大小不同、时间分得出
    assert R.classify((100, None, None), (100, 1000, "s")) == R.CAT_TIME_UNKNOWN
    assert R.classify(None, L) == R.CAT_RIGHT_ONLY
    assert R.classify(L, None) == R.CAT_LEFT_ONLY
    assert R.classify(None, None) == R.CAT_EQUAL


def test_classify_size_and_content_no_baseline():
    L = (100, 1000, "s")
    assert R.classify(L, (100, 9999, "s"), mode="size") == R.CAT_EQUAL
    assert R.classify(L, (101, 9999, "s"), mode="size") == R.CAT_RIGHT_NEWER
    assert R.classify((100, None, None), (101, None, None), mode="size") == R.CAT_CONFLICT

    assert R.classify(L, (100, 9999, "s"), mode="content", content_equal=True) == R.CAT_EQUAL
    assert R.classify(L, (100, 9999, "s"), mode="content", content_equal=False) == R.CAT_RIGHT_NEWER
    assert R.classify(L, (100, 1000, "s"), mode="content", content_equal=False) == R.CAT_CONFLICT
    assert R.classify(L, (100, 1000, "s"), mode="content", content_equal=None) == R.CAT_CONFLICT


# ---------------- 有基线分类 ----------------

def test_classify_with_baseline_unchanged_and_one_side_changed():
    B = bl(100, 1000, "s", 100, 1000, "s")
    L, R_ = (100, 1000, "s"), (100, 1000, "s")
    assert R.classify(L, R_, B) == R.CAT_EQUAL
    # 两端 mtime 本来就不一样（FTP 上传不保留 mtime）→ 相对基线都没变 ⇒ 仍然相同
    B2 = bl(100, 1000, "s", 100, 5000, "s")
    assert R.classify(L, (100, 5000, "s"), B2) == R.CAT_EQUAL
    assert R.classify((200, 1000, "s"), R_, B) == R.CAT_LEFT_NEWER
    assert R.classify(L, (200, 1000, "s"), B) == R.CAT_RIGHT_NEWER
    assert R.classify((100, 1001, "s"), R_, B) == R.CAT_EQUAL      # 容差内 = 没变


def test_classify_with_baseline_both_changed():
    B = bl(100, 1000, "s", 100, 1000, "s")
    L, R_ = (100, 2000, "s"), (100, 3000, "s")
    assert R.classify(L, R_, B) == R.CAT_CONFLICT
    assert R.classify(L, R_, B, content_equal=True) == R.CAT_EQUAL
    assert R.classify(L, R_, B, content_equal=False) == R.CAT_CONFLICT
    # 大小不同 → 即便没算哈希也是冲突
    assert R.classify((101, 2000, "s"), (100, 3000, "s"), B) == R.CAT_CONFLICT


def test_classify_with_baseline_deletions():
    B = bl(100, 1000, "s", 100, 1000, "s")
    # 右端删了，左端没变
    assert R.classify((100, 1000, "s"), None, B) == R.CAT_LEFT_AFTER_RIGHT_DELETE
    # 右端删了，左端也改了 → 双向冲突
    assert R.classify((100, 2000, "s"), None, B) == R.CAT_CONFLICT
    # 右端从来就没有过（基线只有左端）→ 新文件
    B_l = bl(100, 1000, "s", None, None, None)
    assert R.classify((100, 1000, "s"), None, B_l) == R.CAT_LEFT_ONLY
    # 对称
    assert R.classify(None, (100, 1000, "s"), B) == R.CAT_RIGHT_AFTER_LEFT_DELETE
    assert R.classify(None, (100, 2000, "s"), B) == R.CAT_CONFLICT
    B_r = bl(None, None, None, 100, 1000, "s")
    assert R.classify(None, (100, 1000, "s"), B_r) == R.CAT_RIGHT_ONLY
    # 两边都没了
    assert R.classify(None, None, B) == R.CAT_EQUAL


def test_classify_with_baseline_ignores_time_when_missing():
    # 基线里没有 mtime（FTP 不给时间）→ 只按大小判没变
    B = bl(100, None, None, 100, None, None)
    assert R.classify((100, None, None), (100, 123456, "s"), B) == R.CAT_EQUAL
    assert R.classify((101, None, None), (100, 123456, "s"), B) == R.CAT_LEFT_NEWER


def test_side_unchanged_helper():
    assert R.side_unchanged((100, 1000, "s"), 100, 1000, "s", 2) is True
    assert R.side_unchanged((100, 1005, "s"), 100, 1000, "s", 2) is False
    assert R.side_unchanged(None, None, None, None, 2) is True
    assert R.side_unchanged(None, 100, 1000, "s", 2) is False
    assert R.side_unchanged((100, 1000, "s"), None, None, None, 2) is False


def test_needs_hash_check():
    L, R_ = (100, 1000, "s"), (100, 2000, "s")
    assert R.needs_hash_check(R.CAT_CONFLICT, L, R_) is True
    assert R.needs_hash_check(R.CAT_CONFLICT, (101, 1000, "s"), R_) is False
    assert R.needs_hash_check(R.CAT_LEFT_NEWER, L, R_) is False
    assert R.needs_hash_check(R.CAT_CONFLICT, L, None) is False
    assert R.hash_equal_refines(R.CAT_CONFLICT, True) == R.CAT_EQUAL
    assert R.hash_equal_refines(R.CAT_CONFLICT, False) == R.CAT_CONFLICT
    assert R.hash_equal_refines(R.CAT_LEFT_NEWER, True) == R.CAT_LEFT_NEWER


# ---------------- 动作表 ----------------

def test_actions_backup():
    assert R.action_for("backup", R.CAT_LEFT_ONLY) == R.ACT_COPY_L2R
    assert R.action_for("backup", R.CAT_RIGHT_ONLY) == R.ACT_NONE
    assert R.action_for("backup", R.CAT_LEFT_AFTER_RIGHT_DELETE) == R.ACT_COPY_L2R
    assert R.action_for("backup", R.CAT_RIGHT_AFTER_LEFT_DELETE) == R.ACT_NONE
    for c in (R.CAT_LEFT_NEWER, R.CAT_CONFLICT, R.CAT_TIME_UNKNOWN):
        assert R.action_for("backup", c) == R.ACT_COPY_L2R
    assert R.action_for("backup", R.CAT_RIGHT_NEWER) == R.ACT_COPY_DATED
    assert R.action_for("backup", R.CAT_EQUAL) == R.ACT_NONE
    assert R.action_for("backup", R.CAT_ERROR) == R.ACT_SKIP


def test_actions_mirror_respects_delete_gate():
    assert R.action_for("mirror", R.CAT_RIGHT_ONLY) == R.ACT_SKIP
    assert R.action_for("mirror", R.CAT_RIGHT_AFTER_LEFT_DELETE) == R.ACT_SKIP
    assert R.action_for("mirror", R.CAT_RIGHT_ONLY, allow_delete=True) == R.ACT_DELETE_R
    assert R.action_for("mirror", R.CAT_RIGHT_AFTER_LEFT_DELETE, allow_delete=True) == R.ACT_DELETE_R
    assert R.action_for("mirror", R.CAT_LEFT_ONLY, allow_delete=True) == R.ACT_COPY_L2R
    assert R.action_for("mirror", R.CAT_LEFT_AFTER_RIGHT_DELETE) == R.ACT_COPY_L2R
    assert R.action_for("mirror", R.CAT_RIGHT_NEWER) == R.ACT_COPY_L2R
    assert R.action_for("mirror", R.CAT_CONFLICT) == R.ACT_COPY_L2R


def test_actions_update():
    assert R.action_for("update", R.CAT_LEFT_ONLY) == R.ACT_COPY_L2R
    assert R.action_for("update", R.CAT_LEFT_NEWER) == R.ACT_COPY_L2R
    assert R.action_for("update", R.CAT_LEFT_AFTER_RIGHT_DELETE) == R.ACT_SKIP
    assert R.action_for("update", R.CAT_RIGHT_ONLY) == R.ACT_NONE
    assert R.action_for("update", R.CAT_RIGHT_AFTER_LEFT_DELETE) == R.ACT_NONE
    assert R.action_for("update", R.CAT_RIGHT_NEWER) == R.ACT_SKIP
    assert R.action_for("update", R.CAT_CONFLICT) == R.ACT_SKIP
    assert R.action_for("update", R.CAT_TIME_UNKNOWN) == R.ACT_SKIP


def test_actions_two_way():
    assert R.action_for("two-way", R.CAT_LEFT_ONLY) == R.ACT_COPY_L2R
    assert R.action_for("two-way", R.CAT_RIGHT_ONLY) == R.ACT_COPY_R2L
    assert R.action_for("two-way", R.CAT_LEFT_NEWER) == R.ACT_COPY_L2R
    assert R.action_for("two-way", R.CAT_RIGHT_NEWER) == R.ACT_COPY_R2L
    assert R.action_for("two-way", R.CAT_LEFT_AFTER_RIGHT_DELETE) == R.ACT_SKIP
    assert R.action_for("two-way", R.CAT_LEFT_AFTER_RIGHT_DELETE,
                        allow_delete=True) == R.ACT_DELETE_L
    assert R.action_for("two-way", R.CAT_RIGHT_AFTER_LEFT_DELETE,
                        allow_delete=True) == R.ACT_DELETE_R
    assert R.action_for("two-way", R.CAT_CONFLICT) == R.ACT_MANUAL
    assert R.action_for("two-way", R.CAT_TIME_UNKNOWN) == R.ACT_MANUAL
    assert R.action_for("two-way", R.CAT_EQUAL) == R.ACT_NONE


def test_actions_custom_and_unknown():
    assert R.action_for("custom", R.CAT_LEFT_ONLY) == R.ACT_COPY_L2R
    assert R.action_for("custom", R.CAT_RIGHT_ONLY) == R.ACT_NONE
    with pytest.raises(ValueError):
        R.action_for("nope", R.CAT_LEFT_ONLY)
    assert R.SUPPORTED_VARIANTS == ("backup", "mirror", "update", "two-way", "custom")


def test_custom_rules_buckets_and_delete_gate():
    rules = {"left_only": "copy_r2l", "right_only": "delete_r",
             "left_newer": "none", "right_newer": "copy_l2r",
             "conflict": "skip"}
    # 「曾删除」两种并回左/右独有桶
    assert R.action_for("custom", R.CAT_LEFT_ONLY, custom_rules=rules) == R.ACT_COPY_R2L
    assert R.action_for("custom", R.CAT_LEFT_AFTER_RIGHT_DELETE,
                        custom_rules=rules) == R.ACT_COPY_R2L
    assert R.action_for("custom", R.CAT_RIGHT_ONLY, custom_rules=rules) == R.ACT_SKIP
    assert R.action_for("custom", R.CAT_RIGHT_ONLY, allow_delete=True,
                        custom_rules=rules) == R.ACT_DELETE_R
    assert R.action_for("custom", R.CAT_RIGHT_AFTER_LEFT_DELETE, allow_delete=True,
                        custom_rules=rules) == R.ACT_DELETE_R
    assert R.action_for("custom", R.CAT_LEFT_NEWER, custom_rules=rules) == R.ACT_NONE
    assert R.action_for("custom", R.CAT_RIGHT_NEWER, custom_rules=rules) == R.ACT_COPY_L2R
    assert R.action_for("custom", R.CAT_TIME_UNKNOWN,
                        custom_rules={"conflict": "copy_l2r"}) == R.ACT_COPY_L2R
    # 规则里给了不认识的动作用 → 保守跳过
    assert R.action_for("custom", R.CAT_LEFT_ONLY,
                        custom_rules={"left_only": "bogus"}) == R.ACT_SKIP


def test_describe_action():
    assert R.describe_action("backup", R.CAT_RIGHT_ONLY, R.ACT_NONE) == "保留"
    assert R.describe_action("mirror", R.CAT_RIGHT_ONLY, R.ACT_SKIP) == "保留（删除未开启）"
    assert R.describe_action("update", R.CAT_LEFT_AFTER_RIGHT_DELETE,
                             R.ACT_SKIP) == "跳过（不补回已删除）"
    assert R.describe_action("update", R.CAT_RIGHT_NEWER, R.ACT_SKIP) == "跳过（右端较新）"
    assert R.describe_action("backup", R.CAT_LEFT_ONLY, R.ACT_COPY_L2R) == "复制 左→右"
    assert R.describe_action("two-way", R.CAT_CONFLICT, R.ACT_MANUAL) == "待人工处理"
    assert R.describe_action("backup", R.CAT_EQUAL, R.ACT_NONE) == "无动作"


# ---------------- 路径 / 保留名 / 过滤 ----------------

def test_version_rel_path():
    assert R.version_rel_path("20261225-104500-1", "a\\b.txt") == "20261225-104500-1/a/b.txt"
    assert R.version_rel_path("20261225-104500-1", "a/b.txt", 2) == "20261225-104500-1/a/b.txt-2"
    assert R.version_rel_path("s", "/x.dcm/") == "s/x.dcm"


def test_is_reserved_rel():
    assert R.is_reserved_rel(".transfer_versions/2026/x.dcm") is True
    assert R.is_reserved_rel("a/.transfer_versions/x.dcm") is True
    assert R.is_reserved_rel("a/.__transfer_tmp__.123.x.dcm") is True
    assert R.is_reserved_rel("a/x.dcm.part") is True
    assert R.is_reserved_rel("a/x.dcm") is False
    assert R.is_reserved_rel("a/.transfer_versions.txt") is False
    assert R.is_reserved_rel("") is True


def test_parse_extensions_and_filter():
    assert R.parse_extensions("") is None
    assert R.parse_extensions(" , ; ") is None
    assert R.parse_extensions(".dcm,.TXT") == frozenset({".dcm", ".txt"})
    assert R.parse_extensions("dcm; txt") == frozenset({".dcm", ".txt"})
    exts = R.parse_extensions(".dcm")
    assert R.matches_filter("a/b.DCM", exts) is True
    assert R.matches_filter("a/b.txt", exts) is False
    assert R.matches_filter("a/b.txt", None) is True


def test_conflict_copy_rel():
    assert R.conflict_copy_rel("a/b.dcm", "20261225-104500") \
        == "a/b.conflict-20261225-104500.dcm"
    assert R.conflict_copy_rel("README", "stamp") == "README.conflict-stamp"
    assert R.conflict_copy_rel(".gitignore", "stamp") == ".gitignore.conflict-stamp"


def test_dated_copy_rel():
    assert R.dated_copy_rel("a/b.dcm", "20261226") == "a/b_20261226.dcm"
    assert R.dated_copy_rel("a/b.dcm", "20261226", 1) == "a/b_20261226_1.dcm"
    assert R.dated_copy_rel("README", "20261226") == "README_20261226"
    assert R.dated_copy_rel(".gitignore", "20261226") == ".gitignore_20261226"


def test_version_naming_paths():
    assert R.version_rel_path("stamp", "a/b.dcm", 0) == "stamp/a/b.dcm"
    assert R.version_rel_path("stamp", "a/b.dcm", 0, "time_file") \
        == "a/b.dcm stamp.dcm"
    assert R.version_rel_path("stamp", "a/b.dcm", 1, "time_file") \
        == "a/b.dcm stamp.dcm-1"
    assert R.version_rel_path("stamp", "README", 0, "time_file") \
        == "README stamp"
    assert R.version_rel_path("stamp", "a/b.dcm", 0, "replace") == "a/b.dcm"
    assert R.version_rel_path("stamp", "a/b.dcm", 1, "replace") == "a/b.dcm-1"


def test_pair_local_filters_combine_with_global():
    job = {"include_patterns": "*.dcm", "exclude_patterns": "cache/*"}
    pair = {"include_patterns": "a*", "exclude_patterns": "*.tmp"}
    flt = R.build_filter(job, pair)
    assert R.passes_filter("a.dcm", 1, 1000, flt)
    assert not R.passes_filter("b.dcm", 1, 1000, flt)       # 全局包含过了，本对包含没过
    assert not R.passes_filter("a.tmp", 1, 1000, flt)       # 本对排除
    assert not R.passes_filter("cache/a.dcm", 1, 1000, flt) # 全局排除仍生效


def test_ffs_filter_syntax_hints_and_pipe():
    assert R.parse_patterns(r"\SubFolder\ | *.tmp: | *temp* | \file.txt") == [
        "subfolder/*", "*.tmp", "*temp*", "file.txt"]
    flt = R.build_filter({
        "include_patterns": "*:",
        "exclude_patterns": r"\cache\ | *.tmp:"})
    assert R.passes_filter("a.dcm", 1, 1000, flt)
    assert R.passes_filter("sub/a.dcm", 1, 1000, flt)
    assert not R.passes_filter("cache/a.dcm", 1, 1000, flt)
    assert not R.passes_filter("x/a.tmp", 1, 1000, flt)
    flt2 = R.build_filter({"include_patterns": r"\SubFolder\*.txt"})
    assert R.passes_filter("SubFolder/a.txt", 1, 1000, flt2)
    assert not R.passes_filter("SubFolder/a.dcm", 1, 1000, flt2)


def test_advanced_filter_rules():
    job = {"file_filter": ".dcm", "include_patterns": "*.dcm, sub/*",
           "exclude_patterns": "*cache*", "min_size_kb": 1, "max_size_kb": 10,
           "min_age_days": 1, "max_age_days": 10}
    flt = R.build_filter(job)
    now = 1_000_000_000
    flt["now"] = now
    five_days_ago = now - 5 * 86400
    assert R.passes_filter("sub/a.dcm", 2048, five_days_ago, flt) is True
    assert R.passes_filter("a.dcm", 2048, five_days_ago, flt) is True
    assert R.passes_filter("a.txt", 2048, five_days_ago, flt) is False
    assert R.passes_filter("cache/a.dcm", 2048, five_days_ago, flt) is False
    assert R.passes_filter("a.dcm", 100, five_days_ago, flt) is False
    assert R.passes_filter("a.dcm", 20000, five_days_ago, flt) is False
    assert R.passes_filter("a.dcm", 2048, now - 3600, flt) is False       # 太新
    assert R.passes_filter("a.dcm", 2048, now - 20 * 86400, flt) is False  # 太旧
    assert R.passes_filter("a.dcm", 2048, None, flt) is False             # 时间缺失 → 排除
    # 无过滤条件 → 全放
    assert R.passes_filter("any.bin", 1, None, R.build_filter({})) is True
    # 老接口（扩展名集合）仍可用
    assert R.passes_filter("a.dcm", 1, None, frozenset({".dcm"})) is True
    assert R.passes_filter("a.txt", 1, None, frozenset({".dcm"})) is False


def test_parse_patterns():
    assert R.parse_patterns("*.tmp, Cache\\*; sub/*\n*.bak") == [
        "*.tmp", "cache/*", "sub/*", "*.bak"]
    assert R.parse_patterns("") == []
