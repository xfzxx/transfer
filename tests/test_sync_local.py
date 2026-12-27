# -*- coding: utf-8 -*-
"""同步引擎本地端到端判据：计划、备份/镜像/更新、版本目录、基线、清理、锁。"""
import threading
import time
import subprocess
import os

import pytest

import config
import state_db
import sync_core
import sync_rules as R


def write(path, data=b"x", mtime=1700000000):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    import os
    os.utime(path, (mtime, mtime))
    return path


def _make_junction(link, target):
    return subprocess.run(
        [os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
         "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True).returncode == 0


class Env(object):
    def __init__(self, tmp_path):
        self.root = tmp_path
        self.left = tmp_path / "left"
        self.right = tmp_path / "right"
        self.left.mkdir()
        self.right.mkdir()
        self.db = state_db.TransferStateDB(str(tmp_path / "sync.db"))
        self.db.ensure_schema()
        self.engine = sync_core.SyncEngine(self.db)

    def job(self, variant="backup", compare="time_size", allow_delete=False, **kw):
        return config._clean_sync_job({
            "id": "j-test", "name": "测试", "variant": variant,
            "compare": compare, "allow_delete": allow_delete,
            "pairs": [{"id": "p-1",
                       "left": {"kind": "local", "path": str(self.left)},
                       "right": {"kind": "local", "path": str(self.right)}}],
            **kw})

    def plan(self, job, stop_event=None):
        return self.engine.build_plan(job, [], stop_event=stop_event)

    def run(self, job, stop_event=None):
        plan = self.plan(job, stop_event)
        res = self.engine.execute(job, plan, [], stop_event=stop_event)
        return plan, res

    def execute(self, job, plan):
        return self.engine.execute(job, plan, [])

    def versions(self):
        d = self.right / config.SYNC_VERSION_DIR
        return [p for p in d.rglob("*") if p.is_file()] if d.exists() else []

    def left_versions(self):
        d = self.left / config.SYNC_VERSION_DIR
        return [p for p in d.rglob("*") if p.is_file()] if d.exists() else []


# ===================== 计划 =====================

def test_plan_backup_basic(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    write(env.left / "b.dcm", b"BBBB", 1000)
    write(env.right / "a.dcm", b"AAAA", 1000)
    write(env.right / "c.dcm", b"CCCC", 1000)
    job = env.job()
    plan = env.plan(job)
    cats = {it.rel: it.category for it in plan.items}
    acts = {it.rel: it.action for it in plan.items}
    assert cats == {"a.dcm": R.CAT_EQUAL, "b.dcm": R.CAT_LEFT_ONLY,
                    "c.dcm": R.CAT_RIGHT_ONLY}
    assert acts == {"a.dcm": R.ACT_NONE, "b.dcm": R.ACT_COPY_L2R,
                    "c.dcm": R.ACT_NONE}
    assert plan.job_token == sync_core.job_token(job)
    assert plan.counts[R.CAT_EQUAL] == 1
    assert plan.summary()["total"] == 3


def test_plan_mirror_delete_gate(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    write(env.right / "a.dcm", b"A", 1000)
    write(env.right / "extra.dcm", b"E", 1000)
    p_off = env.plan(env.job(variant="mirror", allow_delete=False))
    it = {i.rel: i for i in p_off.items}["extra.dcm"]
    assert it.category == R.CAT_RIGHT_ONLY and it.action == R.ACT_SKIP
    p_on = env.plan(env.job(variant="mirror", allow_delete=True))
    it = {i.rel: i for i in p_on.items}["extra.dcm"]
    assert it.action == R.ACT_DELETE_R


def test_plan_update_does_not_restore_deleted_backup(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    job = env.job(variant="update")
    env.run(job)
    assert (env.right / "a.dcm").exists()
    (env.right / "a.dcm").unlink()
    plan = env.plan(job)
    it = {i.rel: i for i in plan.items}["a.dcm"]
    assert it.category == R.CAT_LEFT_AFTER_RIGHT_DELETE
    assert it.action == R.ACT_SKIP


def test_plan_content_mode(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"hello", 1000)
    write(env.right / "a.dcm", b"hello", 5000)
    job = env.job(compare="content")
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_EQUAL
    write(env.right / "a.dcm", b"world", 5000)
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_RIGHT_NEWER


def test_plan_baseline_ignores_ftp_like_mtime_noise(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    write(env.right / "a.dcm", b"AAAA", 5000)
    # 没有基线：按 mtime 判成右端较新（1000 < 5000）
    plan = env.plan(env.job())
    assert plan.items[0].category == R.CAT_RIGHT_NEWER
    # 有基线（两端都没变）：相同
    env.db.apply_sync_state_ops("p-1", upserts=[{
        "rel_path": "a.dcm", "l_size": 4, "l_mtime": 1000, "l_precision": "s",
        "r_size": 4, "r_mtime": 5000, "r_precision": "s",
        "last_action": "copy_l2r"}])
    plan = env.plan(env.job())
    assert plan.items[0].category == R.CAT_EQUAL


def test_plan_case_collision_marks_error(tmp_path):
    env = Env(tmp_path)
    write(env.left / "A.dcm", b"x", 1000)
    write(env.right / "a.dcm", b"x", 1000)
    plan = env.plan(env.job())
    assert len(plan.items) == 2
    assert all(it.category == R.CAT_ERROR and it.action == R.ACT_SKIP
               for it in plan.items)
    assert all("大小写" in it.reason for it in plan.items)


def test_plan_filters_reserved_and_empty_dirs(tmp_path):
    env = Env(tmp_path)
    write(env.left / "x.dcm", b"1", 1000)
    write(env.left / "y.txt", b"1", 1000)
    write(env.left / "sub" / "z.dcm", b"1", 1000)
    write(env.left / config.SYNC_VERSION_DIR / "old.dcm", b"1", 1000)
    write(env.left / "t.part", b"1", 1000)
    (env.left / "empty").mkdir()
    (env.left / "d1" / "d2").mkdir(parents=True)
    job = env.job(file_filter=".dcm")
    plan = env.plan(job)
    assert {i.rel for i in plan.items} == {"x.dcm", "sub/z.dcm"}
    assert set(plan.dirs_to_create["p-1"]) == {"empty", "d1", "d1/d2"}


def test_plan_baseline_gone(tmp_path):
    env = Env(tmp_path)
    env.db.apply_sync_state_ops("p-1", upserts=[{
        "rel_path": "gone.dcm", "l_size": 1, "l_mtime": 1, "l_precision": "s",
        "r_size": 1, "r_mtime": 1, "r_precision": "s", "last_action": "copy_l2r"}])
    plan = env.plan(env.job())
    assert plan.items == []
    assert plan.baseline_gone["p-1"] == ["gone.dcm"]


def test_plan_validation(tmp_path):
    env = Env(tmp_path)
    j = env.job()
    j["pairs"] = []
    with pytest.raises(sync_core.SyncError):
        env.plan(j)
    bad = env.job()
    bad["pairs"][0]["left"]["path"] = str(tmp_path / "nope")
    with pytest.raises(sync_core.SyncError):
        env.plan(bad)


def test_job_token_tracks_settings():
    base = config._clean_sync_job({"id": "j", "name": "n"})
    same = config._clean_sync_job({"id": "j", "name": "n"})
    assert sync_core.job_token(base) == sync_core.job_token(same)
    other = config._clean_sync_job({"id": "j", "name": "n", "variant": "mirror"})
    assert sync_core.job_token(base) != sync_core.job_token(other)


def test_plan_page():
    plan = sync_core.SyncPlan(
        "t", {"variant": "backup"},
        [sync_core.PlanItem("p", "a", R.CAT_EQUAL, R.ACT_NONE),
         sync_core.PlanItem("p", "b", R.CAT_LEFT_ONLY, R.ACT_COPY_L2R)],
        [], {}, {}, "now")
    page = plan.page(offset=0, limit=1)
    assert page["total"] == 2 and len(page["rows"]) == 1
    assert page["rows"][0]["action_label"] == "无动作"
    only = plan.page(category=R.CAT_LEFT_ONLY)
    assert only["total"] == 1 and only["rows"][0]["rel"] == "b"
    assert only["rows"][0]["action_label"] == "复制 左→右"


# ===================== 执行 =====================

def test_backup_full_semantics(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    job = env.job()
    _, res = env.run(job)
    assert res.status == "done" and res.copied == 1
    assert (env.right / "a.dcm").read_bytes() == b"AAAA"
    st = env.db.load_sync_state("p-1")["a.dcm"]
    assert st["l_size"] == 4 and st["r_size"] == 4 and st["last_action"] == "copy_l2r"

    # 没变 → 无动作
    plan, res = env.run(job)
    assert plan.counts == {R.CAT_EQUAL: 1} and res.copied == 0

    # 源端修改 → 覆盖，旧版进版本目录
    write(env.left / "a.dcm", b"BBBBBB", 2000)
    plan, res = env.run(job)
    assert plan.items[0].category == R.CAT_LEFT_NEWER and res.copied == 1
    assert (env.right / "a.dcm").read_bytes() == b"BBBBBB"
    vers = [p for p in env.versions() if p.name == "a.dcm"]
    assert len(vers) == 1 and vers[0].read_bytes() == b"AAAA"

    # 备份端删除 → 从源端补回
    (env.right / "a.dcm").unlink()
    plan, res = env.run(job)
    assert plan.items[0].category == R.CAT_LEFT_AFTER_RIGHT_DELETE
    assert res.copied == 1 and (env.right / "a.dcm").read_bytes() == b"BBBBBB"

    # 备份端修改（右端较新）→ 不覆盖右端，左端内容另存为日期副本
    write(env.right / "a.dcm", b"ZZZZ", 3000)
    plan, res = env.run(job)
    it = {i.rel: i for i in plan.items}["a.dcm"]
    assert it.category == R.CAT_RIGHT_NEWER and it.action == R.ACT_COPY_DATED
    assert res.copied == 1
    assert (env.right / "a.dcm").read_bytes() == b"ZZZZ"
    dated = list(env.right.glob("a_*.dcm"))
    assert len(dated) == 1 and dated[0].read_bytes() == b"BBBBBB"
    assert len([p for p in env.versions() if p.name == "a.dcm"]) == 1
    # 同一天再次对比：同一日期副本已存在且内容一致 → 不重复生成
    plan2, res2 = env.run(job)
    assert res2.copied == 0 and res2.skipped >= 1
    assert len(list(env.right.glob("a_*.dcm"))) == 1

    # 源端删除 → 备份保留
    (env.left / "a.dcm").unlink()
    plan, res = env.run(job)
    it = {i.rel: i for i in plan.items}["a.dcm"]
    assert it.category in (R.CAT_RIGHT_AFTER_LEFT_DELETE, R.CAT_CONFLICT)
    assert it.action == R.ACT_NONE
    assert (env.right / "a.dcm").read_bytes() == b"ZZZZ"


def test_mirror_deletes_with_version_and_gate(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    write(env.right / "a.dcm", b"A", 1000)
    write(env.right / "extra.dcm", b"EXTRA", 1000)
    job_off = env.job(variant="mirror", allow_delete=False)
    _, res = env.run(job_off)
    assert res.deleted == 0 and (env.right / "extra.dcm").exists()

    job_on = env.job(variant="mirror", allow_delete=True)
    plan, res = env.run(job_on)
    it = {i.rel: i for i in plan.items}["extra.dcm"]
    assert it.action == R.ACT_DELETE_R
    assert res.deleted == 1 and not (env.right / "extra.dcm").exists()
    vers = [p for p in env.versions() if p.name == "extra.dcm"]
    assert len(vers) == 1 and vers[0].read_bytes() == b"EXTRA"
    assert "extra.dcm" not in env.db.load_sync_state("p-1")


def test_update_full_semantics(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A1", 1000)
    write(env.left / "b.dcm", b"B1", 1000)
    write(env.left / "c.dcm", b"C1", 1000)
    write(env.right / "c.dcm", b"C2xx", 3000)      # 右端较新 → 不覆盖
    job = env.job(variant="update")
    plan, res = env.run(job)
    assert {i.rel: i.action for i in plan.items}["c.dcm"] == R.ACT_SKIP
    assert res.copied == 2
    assert (env.right / "a.dcm").read_bytes() == b"A1"
    assert (env.right / "c.dcm").read_bytes() == b"C2xx"

    # 备份端删了 b → 更新模式不补回
    (env.right / "b.dcm").unlink()
    plan, res = env.run(job)
    it = {i.rel: i for i in plan.items}["b.dcm"]
    assert it.category == R.CAT_LEFT_AFTER_RIGHT_DELETE and it.action == R.ACT_SKIP
    assert not (env.right / "b.dcm").exists()

    # 源端删了 a → 备份保留
    (env.left / "a.dcm").unlink()
    plan, res = env.run(job)
    it = {i.rel: i for i in plan.items}["a.dcm"]
    assert it.category == R.CAT_RIGHT_AFTER_LEFT_DELETE and it.action == R.ACT_NONE
    assert (env.right / "a.dcm").read_bytes() == b"A1"

    # 源端新增 d → 复制
    write(env.left / "d.dcm", b"D1", 1000)
    plan, res = env.run(job)
    assert (env.right / "d.dcm").read_bytes() == b"D1"

    # 备份端独有 → 保留
    write(env.right / "extra.dcm", b"E", 1000)
    plan, res = env.run(job)
    it = {i.rel: i for i in plan.items}["extra.dcm"]
    assert it.category == R.CAT_RIGHT_ONLY and it.action == R.ACT_NONE
    assert (env.right / "extra.dcm").exists()


def test_cleanup_backup_only(tmp_path):
    env = Env(tmp_path)
    write(env.right / "old1.dcm", b"O1", 1000)
    write(env.right / "old2.dcm", b"O2", 1000)
    job = env.job()
    plan = env.plan(job)
    assert all(i.action == R.ACT_NONE for i in plan.items)

    res = env.engine.cleanup_backup_only(job, [("p-1", "old1.dcm")], [])
    assert res.status == "done" and res.deleted == 1
    assert not (env.right / "old1.dcm").exists()
    assert (env.right / "old2.dcm").exists()
    assert len([p for p in env.versions() if p.name == "old1.dcm"]) == 1

    # 源端现在有 old2 → 拒绝清理
    write(env.left / "old2.dcm", b"NEW", 2000)
    res = env.engine.cleanup_backup_only(job, [("p-1", "old2.dcm")], [])
    assert res.failed == 1 and res.deleted == 0
    assert (env.right / "old2.dcm").read_bytes() == b"O2"


def test_execute_stale_plan_fails_item_without_touching_target(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    job = env.job()
    plan = env.plan(job)
    write(env.left / "a.dcm", b"CHANGED", 2000)
    res = env.engine.execute(job, plan, [])
    assert res.failed == 1 and res.copied == 0
    assert "对比后" in res.errors[0]["error"]
    assert not (env.right / "a.dcm").exists()


def test_execute_rejects_changed_settings(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    job = env.job()
    plan = env.plan(job)
    other = dict(job, variant="mirror")
    with pytest.raises(sync_core.SyncError):
        env.engine.execute(other, plan, [])


def test_task_lock_blocks_compare(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    tid = env.db.claim_task("local", "x", "local", "y", "copy", set(), 0)
    try:
        with pytest.raises(state_db.TaskLockedError):
            env.plan(env.job())
    finally:
        env.db.finish_task_short(tid, "finished", 0, 0, 0, 0, "")
    plan = env.plan(env.job())
    assert plan is not None


def test_stop_before_execute(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    job = env.job()
    plan = env.plan(job)
    ev = threading.Event()
    ev.set()
    res = env.engine.execute(job, plan, [], stop_event=ev)
    assert res.status == "stopped" and res.copied == 0
    assert not (env.right / "a.dcm").exists()


def test_empty_dirs_created(tmp_path):
    env = Env(tmp_path)
    (env.left / "empty").mkdir()
    (env.left / "d1" / "d2").mkdir(parents=True)
    plan, res = env.run(env.job())
    assert res.dirs_created == 3 and res.dirs_failed == 0
    assert (env.right / "empty").is_dir()
    assert (env.right / "d1" / "d2").is_dir()


def test_version_dir_not_scanned(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    job = env.job()
    env.run(job)
    write(env.left / "a.dcm", b"BBBB", 2000)
    env.run(job)                    # 产生版本目录
    plan = env.plan(job)
    assert all(config.SYNC_VERSION_DIR not in i.rel for i in plan.items)
    assert {i.rel for i in plan.items} == {"a.dcm"}


def test_local_copy_with_multiple_threads(tmp_path):
    env = Env(tmp_path)
    for i in range(8):
        write(env.left / ("f%02d.dcm" % i), b"data-%d" % i, 1000 + i)
    write(env.left / "sub" / "g.dcm", b"data-sub", 2000)
    job = env.job(threads=3)
    plan, res = env.run(job)
    assert res.status == "done" and res.copied == 9 and res.failed == 0
    assert sorted(p.name for p in env.right.iterdir() if p.is_file()) == [
        "f%02d.dcm" % i for i in range(8)]
    assert (env.right / "sub" / "g.dcm").read_bytes() == b"data-sub"
    assert len(env.db.load_sync_state("p-1")) == 9


# ===================== 双向（二期） =====================

def test_two_way_first_sync_and_both_directions(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"L1", 1000)
    write(env.right / "b.dcm", b"R1", 1000)
    job = env.job(variant="two-way")
    plan, res = env.run(job)
    acts = {i.rel: i.action for i in plan.items}
    assert acts == {"a.dcm": R.ACT_COPY_L2R, "b.dcm": R.ACT_COPY_R2L}
    assert res.copied == 2 and res.failed == 0
    assert (env.right / "a.dcm").read_bytes() == b"L1"
    assert (env.left / "b.dcm").read_bytes() == b"R1"
    plan, res = env.run(job)
    assert plan.counts == {R.CAT_EQUAL: 2} and res.copied == 0

    # 左端改 a → 传到右；右端改 b → 传到左
    write(env.left / "a.dcm", b"L2", 2000)
    write(env.right / "b.dcm", b"R2", 2000)
    plan, res = env.run(job)
    acts = {i.rel: i.action for i in plan.items}
    assert acts["a.dcm"] == R.ACT_COPY_L2R and acts["b.dcm"] == R.ACT_COPY_R2L
    assert (env.right / "a.dcm").read_bytes() == b"L2"
    assert (env.left / "b.dcm").read_bytes() == b"R2"


def test_two_way_delete_propagation_is_gated(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    write(env.left / "b.dcm", b"B", 1000)
    env.run(env.job(variant="two-way"))
    (env.left / "a.dcm").unlink()
    (env.right / "b.dcm").unlink()

    job_off = env.job(variant="two-way", allow_delete=False)
    plan, res = env.run(job_off)
    acts = {i.rel: i.action for i in plan.items}
    assert acts["a.dcm"] == R.ACT_SKIP and acts["b.dcm"] == R.ACT_SKIP
    assert (env.right / "a.dcm").exists() and (env.left / "b.dcm").exists()

    job_on = env.job(variant="two-way", allow_delete=True)
    plan, res = env.run(job_on)
    acts = {i.rel: i.action for i in plan.items}
    assert acts["a.dcm"] == R.ACT_DELETE_R
    assert acts["b.dcm"] == R.ACT_DELETE_L
    assert res.deleted == 2
    assert not (env.right / "a.dcm").exists()
    assert not (env.left / "b.dcm").exists()
    assert len([p for p in env.versions() if p.name == "a.dcm"]) == 1
    assert len([p for p in env.left_versions() if p.name == "b.dcm"]) == 1
    assert "a.dcm" not in env.db.load_sync_state("p-1")


def test_two_way_both_changed_is_conflict_and_unresolved_is_skipped(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"base", 1000)
    env.run(env.job(variant="two-way"))
    write(env.left / "a.dcm", b"LEFT2", 2000)
    write(env.right / "a.dcm", b"RIGHT2", 3000)
    job = env.job(variant="two-way")
    plan = env.plan(job)
    it = plan.items[0]
    assert it.category == R.CAT_CONFLICT and it.action == R.ACT_MANUAL
    res = env.execute(job, plan)
    assert res.copied == 0 and res.skipped == 1
    assert (env.left / "a.dcm").read_bytes() == b"LEFT2"
    assert (env.right / "a.dcm").read_bytes() == b"RIGHT2"


def test_two_way_conflict_choose_left_wins(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"base", 1000)
    env.run(env.job(variant="two-way"))
    write(env.left / "a.dcm", b"LEFT2", 2000)
    write(env.right / "a.dcm", b"RIGHT2", 3000)
    job = env.job(variant="two-way")
    plan = env.plan(job)
    plan.set_choice("p-1", "a.dcm", R.CHOICE_L2R)
    assert plan.items[0].action == R.ACT_COPY_L2R
    res = env.execute(job, plan)
    assert res.copied == 1 and (env.right / "a.dcm").read_bytes() == b"LEFT2"
    assert any(p.read_bytes() == b"RIGHT2" for p in env.versions())


def test_two_way_conflict_choose_right_wins(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"base", 1000)
    env.run(env.job(variant="two-way"))
    write(env.left / "a.dcm", b"LEFT2", 2000)
    write(env.right / "a.dcm", b"RIGHT2", 3000)
    job = env.job(variant="two-way")
    plan = env.plan(job)
    plan.set_choice("p-1", "a.dcm", R.CHOICE_R2L)
    res = env.execute(job, plan)
    assert res.copied == 1 and (env.left / "a.dcm").read_bytes() == b"RIGHT2"
    assert any(p.read_bytes() == b"LEFT2" for p in env.left_versions())


def test_two_way_conflict_keep_both(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"base", 1000)
    env.run(env.job(variant="two-way"))
    write(env.left / "a.dcm", b"LEFT2", 2000)
    write(env.right / "a.dcm", b"RIGHT2", 3000)
    job = env.job(variant="two-way")
    plan = env.plan(job)
    plan.set_choice("p-1", "a.dcm", R.CHOICE_BOTH)
    assert plan.items[0].action == R.ACT_KEEP_BOTH
    res = env.execute(job, plan)
    assert res.failed == 0 and res.copied == 1
    assert (env.left / "a.dcm").read_bytes() == b"LEFT2"
    assert (env.right / "a.dcm").read_bytes() == b"LEFT2"
    l_conf = list(env.left.glob("a.conflict-*.dcm"))
    r_conf = list(env.right.glob("a.conflict-*.dcm"))
    assert len(l_conf) == 1 and len(r_conf) == 1
    assert l_conf[0].read_bytes() == b"RIGHT2"
    assert r_conf[0].read_bytes() == b"RIGHT2"
    assert any(p.read_bytes() == b"RIGHT2" for p in env.versions())
    st = env.db.load_sync_state("p-1")
    assert "a.dcm" in st and l_conf[0].name in st
    # 下一次对比：两端相同、无动作
    plan2 = env.plan(job)
    assert plan2.counts == {R.CAT_EQUAL: 2}


def test_two_way_conflict_skip_keeps_both(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"base", 1000)
    env.run(env.job(variant="two-way"))
    write(env.left / "a.dcm", b"LEFT2", 2000)
    write(env.right / "a.dcm", b"RIGHT2", 3000)
    job = env.job(variant="two-way")
    plan = env.plan(job)
    plan.set_choice("p-1", "a.dcm", R.CHOICE_SKIP)
    assert plan.items[0].action == R.ACT_SKIP
    res = env.execute(job, plan)
    assert res.copied == 0 and res.deleted == 0
    assert (env.left / "a.dcm").read_bytes() == b"LEFT2"
    assert (env.right / "a.dcm").read_bytes() == b"RIGHT2"


def test_two_way_deleted_vs_changed_conflict_choices(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"base", 1000)
    env.run(env.job(variant="two-way"))
    (env.right / "a.dcm").unlink()
    write(env.left / "a.dcm", b"CHANGED", 2000)
    job = env.job(variant="two-way", allow_delete=False)
    plan = env.plan(job)
    it = plan.items[0]
    assert it.category == R.CAT_CONFLICT and it.action == R.ACT_MANUAL
    # 右端→左端：右端缺失代表"删除"胜出；但 allow_delete=False → 只能跳过
    plan.set_choice("p-1", "a.dcm", R.CHOICE_R2L)
    assert plan.items[0].action == R.ACT_SKIP
    # 左端→右端：把左端内容复制过去（恢复右端）
    plan.set_choice("p-1", "a.dcm", R.CHOICE_L2R)
    assert plan.items[0].action == R.ACT_COPY_L2R
    res = env.execute(job, plan)
    assert res.copied == 1 and (env.right / "a.dcm").read_bytes() == b"CHANGED"

    # 再来一次：右端删掉、左端改；允许删除时选右端→左端 = 删左端（进版本目录）
    (env.right / "a.dcm").unlink()
    write(env.left / "a.dcm", b"CHANGED2", 3000)
    job_on = env.job(variant="two-way", allow_delete=True)
    plan = env.plan(job_on)
    plan.set_choice("p-1", "a.dcm", R.CHOICE_R2L)
    assert plan.items[0].action == R.ACT_DELETE_L
    res = env.execute(job_on, plan)
    assert res.deleted == 1 and not (env.left / "a.dcm").exists()
    assert len([p for p in env.left_versions() if p.name == "a.dcm"]) >= 1


def test_set_choice_validation(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    write(env.right / "a.dcm", b"A", 1000)
    job = env.job(variant="two-way")
    plan = env.plan(job)
    with pytest.raises(sync_core.SyncError):
        plan.set_choice("p-1", "a.dcm", R.CHOICE_L2R)     # 相同项不是冲突
    with pytest.raises(sync_core.SyncError):
        plan.set_choice("p-1", "nope", R.CHOICE_L2R)
    with pytest.raises(sync_core.SyncError):
        plan.set_choice("p-1", "a.dcm", "bogus")


# ===================== 自定义规则（二期） =====================

def test_custom_rules_execute(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"L1", 1000)
    write(env.left / "c.dcm", b"C1", 1000)
    write(env.right / "c.dcm", b"C2xx", 2000)       # 右端较新 → 规则 none
    write(env.right / "d.dcm", b"D1", 1000)         # 右端独有 → 规则 delete_r
    rules = {"left_only": "copy_l2r", "right_only": "delete_r",
             "left_newer": "copy_l2r", "right_newer": "none",
             "conflict": "skip"}
    job = env.job(variant="custom", allow_delete=True, custom_rules=rules)
    plan, res = env.run(job)
    acts = {i.rel: i.action for i in plan.items}
    assert acts["a.dcm"] == R.ACT_COPY_L2R
    assert acts["c.dcm"] == R.ACT_NONE
    assert acts["d.dcm"] == R.ACT_DELETE_R
    assert res.copied == 1 and res.deleted == 1
    assert (env.right / "a.dcm").read_bytes() == b"L1"
    assert (env.right / "c.dcm").read_bytes() == b"C2xx"
    assert not (env.right / "d.dcm").exists()
    assert len([p for p in env.versions() if p.name == "d.dcm"]) == 1

    # 不允许删除时，规则里的删除动作被降级为跳过
    write(env.right / "e.dcm", b"E1", 1000)
    job2 = env.job(variant="custom", allow_delete=False, custom_rules=rules)
    plan = env.plan(job2)
    it = {i.rel: i for i in plan.items}["e.dcm"]
    assert it.action == R.ACT_SKIP
    assert (env.right / "e.dcm").exists()


def test_custom_use_changes_detects_updated_side(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    write(env.right / "a.dcm", b"AAAA", 1000)
    rules = {"left_only": "copy_l2r", "right_only": "copy_r2l",
             "left_newer": "copy_l2r", "right_newer": "copy_r2l",
             "conflict": "skip"}
    job = env.job(variant="custom", custom_use_changes=True,
                  custom_rules=rules)
    env.run(job)                         # 建立基线
    write(env.right / "a.dcm", b"BBBB", 500)   # 右端改了但 mtime 更旧
    plan = env.plan(job)
    it = plan.items[0]
    # 按时间分类会是 left_newer；按数据库变化应识别为右端 updated → right_newer 桶
    assert it.action == R.ACT_COPY_R2L
    assert "change" in (it.reason or "").lower() or "变化" in it.reason
    res = env.execute(job, plan)
    assert res.failed == 0 and (env.left / "a.dcm").read_bytes() == b"BBBB"


# ===================== 高级过滤（二期） =====================

def test_plan_advanced_filters(tmp_path):
    env = Env(tmp_path)
    write(env.left / "keep.dcm", b"k" * 2048, 1000)
    write(env.left / "cache" / "x.dcm", b"c" * 2048, 1000)
    write(env.left / "big.dcm", b"b" * 4096, 1000)
    write(env.left / "small.dcm", b"s" * 100, 1000)
    job = env.job(file_filter=".dcm", exclude_patterns="cache/*",
                  min_size_kb=1, max_size_kb=2)
    plan = env.plan(job)
    assert {i.rel for i in plan.items} == {"keep.dcm"}

    # 年龄过滤：只留 5 天以前的
    now = time.time()
    write(env.left / "old.dcm", b"o" * 2048, now - 10 * 86400)
    write(env.left / "new.dcm", b"n" * 2048, now - 3600)
    job2 = env.job(file_filter=".dcm", include_patterns="old.dcm, new.dcm",
                   min_age_days=5)
    plan = env.plan(job2)
    assert {i.rel for i in plan.items} == {"old.dcm"}


def test_plan_pair_local_filter_combines_with_global(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"a", 1000)
    write(env.left / "b.dcm", b"b", 1000)
    write(env.left / "c.txt", b"c", 1000)
    job = config._clean_sync_job({
        "id": "j-test", "name": "测试", "include_patterns": "*.dcm",
        "pairs": [{"id": "p-1",
                   "left": {"kind": "local", "path": str(env.left)},
                   "right": {"kind": "local", "path": str(env.right)},
                   "include_patterns": "a*"}]})
    plan, res = env.run(job)
    assert res.copied == 1 and res.failed == 0
    assert (env.right / "a.dcm").exists()
    assert not (env.right / "b.dcm").exists()
    assert not (env.right / "c.txt").exists()


def test_plan_ffs_filter_hints_native(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"a", 1000)
    write(env.left / "cache" / "b.dcm", b"b", 1000)
    write(env.left / "x.tmp", b"x", 1000)
    (env.left / "empty").mkdir()
    job = env.job(include_patterns="*:", exclude_patterns=r"\cache\ | *.tmp:")
    plan, res = env.run(job)
    assert res.copied == 1 and res.failed == 0
    assert (env.right / "a.dcm").exists()
    assert not (env.right / "cache" / "b.dcm").exists()
    assert not (env.right / "cache").exists()
    assert not (env.right / "x.tmp").exists()
    assert not (env.right / "empty").exists()


def test_include_folder_pattern_limits_empty_dirs(tmp_path):
    env = Env(tmp_path)
    (env.left / "included" / "empty").mkdir(parents=True)
    (env.left / "other").mkdir()
    job = env.job(include_patterns=r"\included\\")
    plan, res = env.run(job)
    assert res.failed == 0
    assert (env.right / "included").is_dir()
    assert (env.right / "included" / "empty").is_dir()
    assert not (env.right / "other").exists()


# ===================== 重命名检测（二期） =====================

def test_rename_detection_backup_left_rename(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    job = env.job()
    env.run(job)
    assert (env.right / "a.dcm").read_bytes() == b"AAAA"

    (env.left / "a.dcm").rename(env.left / "b.dcm")
    plan = env.plan(job)
    assert len(plan.items) == 1
    it = plan.items[0]
    assert it.rel == "a.dcm" and it.action == R.ACT_RENAME_R
    assert it.new_rel == "b.dcm"
    res = env.execute(job, plan)
    assert res.renamed == 1 and res.copied == 0 and res.failed == 0
    assert (env.right / "b.dcm").read_bytes() == b"AAAA"
    assert not (env.right / "a.dcm").exists()
    st = env.db.load_sync_state("p-1")
    assert "b.dcm" in st and "a.dcm" not in st
    plan2 = env.plan(job)
    assert plan2.counts == {R.CAT_EQUAL: 1}


def test_rename_detection_two_way_right_rename(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"R1", 1000)
    write(env.right / "a.dcm", b"R1", 1000)
    job = env.job(variant="two-way")
    env.run(job)                     # 两端相同，首次会写基线
    (env.right / "a.dcm").rename(env.right / "b.dcm")
    plan = env.plan(job)
    assert len(plan.items) == 1
    it = plan.items[0]
    assert it.rel == "a.dcm" and it.action == R.ACT_RENAME_L
    assert it.new_rel == "b.dcm"
    res = env.execute(job, plan)
    assert res.renamed == 1 and res.copied == 0
    assert (env.left / "b.dcm").read_bytes() == b"R1"
    assert not (env.left / "a.dcm").exists()
    assert set(env.db.load_sync_state("p-1")) == {"b.dcm"}


def test_rename_detection_skipped_for_update(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    job = env.job(variant="update")
    env.run(job)
    (env.left / "a.dcm").rename(env.left / "b.dcm")
    plan = env.plan(job)
    acts = {i.rel: i.action for i in plan.items}
    assert acts == {"a.dcm": R.ACT_NONE, "b.dcm": R.ACT_COPY_L2R}
    res = env.execute(job, plan)
    assert res.renamed == 0 and res.copied == 1
    assert (env.right / "a.dcm").exists() and (env.right / "b.dcm").exists()


def test_rename_detection_file_id_handles_content_change(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    job = env.job()
    env.run(job)
    row = env.db.load_sync_state("p-1")["a.dcm"]
    if not row.get("l_file_id"):
        pytest.skip("这个文件系统拿不到稳定 file id")
    # FFS 的 Detect Moved Files：file ID 不变就是同一文件被移动，即使内容也改了
    (env.left / "a.dcm").rename(env.left / "b.dcm")
    write(env.left / "b.dcm", b"BBBB", 1000)
    plan = env.plan(job)
    acts = {i.rel: i.action for i in plan.items}
    assert acts.get("a.dcm") == R.ACT_RENAME_R
    assert "b.dcm" not in acts
    res = env.execute(job, plan)
    assert res.renamed == 1 and res.copied == 1 and res.failed == 0
    assert (env.right / "b.dcm").read_bytes() == b"BBBB"
    assert not (env.right / "a.dcm").exists()
    assert any(p.read_bytes() == b"AAAA" for p in env.versions())
    assert env.plan(job).counts == {R.CAT_EQUAL: 1}


def test_rename_detection_uses_file_id_when_mtime_changed(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    job = env.job()
    env.run(job)
    row = env.db.load_sync_state("p-1")["a.dcm"]
    if not row.get("l_file_id"):
        pytest.skip("这个文件系统拿不到稳定 file id")
    (env.left / "a.dcm").rename(env.left / "b.dcm")
    # 改名后把 mtime 改掉（file id 不变、内容不变）—— 内容哈希 + file id 仍能认出改名
    write(env.left / "b.dcm", b"AAAA", 5000)
    plan = env.plan(job)
    it = plan.items[0]
    assert it.action == R.ACT_RENAME_R and it.new_rel == "b.dcm"
    res = env.execute(job, plan)
    assert res.renamed == 1 and not (env.right / "a.dcm").exists()
    assert (env.right / "b.dcm").read_bytes() == b"AAAA"


def test_detect_moves_stores_ids_then_renames_with_content_change(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    write(env.right / "a.dcm", b"AAAA", 1000)
    job = env.job(detect_moves=True)
    env.run(job)                       # 首次同步把相同行的 file ID 补进基线
    row = env.db.load_sync_state("p-1")["a.dcm"]
    if not row.get("l_file_id") or not row.get("r_file_id"):
        pytest.skip("这个文件系统拿不到稳定 file id")
    (env.left / "a.dcm").rename(env.left / "b.dcm")
    write(env.left / "b.dcm", b"BBBB", 5000)
    plan = env.plan(job)
    it = plan.items[0]
    assert it.action == R.ACT_RENAME_R and it.new_rel == "b.dcm"
    res = env.execute(job, plan)
    assert res.renamed == 1 and res.copied == 1 and res.failed == 0
    assert (env.right / "b.dcm").read_bytes() == b"BBBB"
    assert not (env.right / "a.dcm").exists()


def test_symlink_follow_junction_and_cycle(tmp_path):
    import os
    if os.name != "nt":
        pytest.skip("junction 只存在于 Windows")
    env = Env(tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    write(target / "a.dcm", b"JUNCTION", 1000)
    link = env.left / "link"
    if not _make_junction(link, target):
        pytest.skip("当前环境不能创建 junction")
    # 回指源根，跟随模式必须用已访问目录集合截断，不能无限递归
    _make_junction(target / "back", env.left)
    plan, res = env.run(env.job(symlink_mode="follow"))
    assert res.copied == 1 and res.failed == 0
    assert (env.right / "link" / "a.dcm").read_bytes() == b"JUNCTION"
    assert not (env.right / "link" / "back").exists()


def test_symlink_skip_is_still_default(tmp_path):
    import os
    if os.name != "nt":
        pytest.skip("junction 只存在于 Windows")
    env = Env(tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    write(target / "a.dcm", b"SKIP", 1000)
    link = env.left / "link"
    if not _make_junction(link, target):
        pytest.skip("当前环境不能创建 junction")
    plan, res = env.run(env.job())
    assert res.copied == 0
    assert not (env.right / "link").exists()


def test_symlink_as_link_copies_junction_object(tmp_path):
    import os
    if os.name != "nt":
        pytest.skip("junction 只存在于 Windows")
    env = Env(tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    write(target / "a.dcm", b"AS-LINK", 1000)
    link = env.left / "link"
    if not _make_junction(link, target):
        pytest.skip("当前环境不能创建 junction")
    plan, res = env.run(env.job(symlink_mode="as_link"))
    assert res.copied == 1 and res.failed == 0
    assert sync_core._is_junction(env.right / "link")
    assert (env.right / "link" / "a.dcm").read_bytes() == b"AS-LINK"
    assert env.plan(env.job(symlink_mode="as_link")).counts == {R.CAT_EQUAL: 1}


def test_symlink_as_link_overwrite_and_delete(tmp_path):
    import os
    if os.name != "nt":
        pytest.skip("junction 只存在于 Windows")
    env = Env(tmp_path)
    target_a = tmp_path / "ta"
    target_b = tmp_path / "target-long-b"
    for d, name in ((target_a, "A.dcm"), (target_b, "B.dcm")):
        d.mkdir()
        write(d / name, name.encode(), 1000)
    if not _make_junction(env.left / "link", target_a):
        pytest.skip("当前环境不能创建 junction")
    if not _make_junction(env.right / "link", target_b):
        pytest.skip("当前环境不能创建 junction")
    plan, res = env.run(env.job(symlink_mode="as_link"))
    assert res.copied == 1 and res.failed == 0
    assert (env.right / "link" / "A.dcm").exists()
    assert not (env.right / "link" / "B.dcm").exists()
    # 镜像删除另一个 junction
    extra = env.right / "extra"
    if not _make_junction(extra, target_b):
        pytest.skip("当前环境不能创建 junction")
    plan, res = env.run(env.job(variant="mirror", allow_delete=True,
                                symlink_mode="as_link"))
    assert res.deleted == 1 and res.failed == 0 and not extra.exists()


def test_symlink_as_link_keep_both(tmp_path):
    import os
    if os.name != "nt":
        pytest.skip("junction 只存在于 Windows")
    env = Env(tmp_path)
    target_a = tmp_path / "ta"
    target_b = tmp_path / "target-long-b"
    for d, name in ((target_a, "A.dcm"), (target_b, "B.dcm")):
        d.mkdir()
        write(d / name, name.encode(), 1000)
    if not _make_junction(env.left / "link", target_a):
        pytest.skip("当前环境不能创建 junction")
    if not _make_junction(env.right / "link", target_b):
        pytest.skip("当前环境不能创建 junction")
    job = env.job(variant="two-way", symlink_mode="as_link")
    plan = env.plan(job)
    assert plan.items[0].action == R.ACT_MANUAL
    plan.set_choice("p-1", "link", R.CHOICE_BOTH)
    res = env.execute(job, plan)
    assert res.failed == 0
    assert sync_core._is_junction(env.right / "link")
    assert (env.right / "link" / "A.dcm").exists()
    copies = [p for p in env.right.iterdir() if p.name.startswith("link.conflict-")]
    assert copies and sync_core._is_junction(copies[0])
    assert (copies[0] / "B.dcm").exists()


def test_lock_directories_blocks_second_holder(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows msvcrt 文件锁")
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"LOCK", 1000)
    eps = {"p-1": (sync_core.LocalEndpoint(
        {"kind": "local", "path": str(env.left)}),
        sync_core.LocalEndpoint({"kind": "local", "path": str(env.right)}))}
    handles = sync_core._acquire_local_locks(eps)
    try:
        with pytest.raises(sync_core.SyncError):
            sync_core._acquire_local_locks(eps)
    finally:
        sync_core._release_local_locks(handles)
    plan, res = env.run(env.job(lock_directories=True))
    assert res.copied == 1 and res.failed == 0
    assert (env.left / (config.SYNC_TMP_TAG + "lock")).exists()
    # 解锁后可以再次运行
    plan, res = env.run(env.job(lock_directories=True))
    assert res.failed == 0


def test_background_priority_set_and_restore():
    if os.name != "nt":
        pytest.skip("Windows 优先级 API")
    import ctypes
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.GetPriorityClass.argtypes = [ctypes.c_void_p]
    k.GetPriorityClass.restype = ctypes.c_uint
    h = k.GetCurrentProcess()
    prev = sync_core._set_process_priority(0x4000)
    try:
        assert int(k.GetPriorityClass(h)) == 0x4000
    finally:
        sync_core._set_process_priority(prev)


def test_background_priority_wraps_plan_and_execute(tmp_path, monkeypatch):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"BG", 1000)
    calls = []
    monkeypatch.setattr(sync_core, "_set_process_priority",
                        lambda v: calls.append(v) or 0x20)
    plan, res = env.run(env.job(background_priority=True))
    assert res.copied == 1
    assert calls.count(0x4000) >= 2 and 0x20 in calls


def test_cancel_on_error_stops_serial_python_path(tmp_path, monkeypatch):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    write(env.left / "b.dcm", b"B", 1000)
    monkeypatch.setattr(env.engine, "_tune_copy_workers",
                        lambda *a, **k: 1)
    monkeypatch.setattr(sync_core.sync_native, "copy_local_batch",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("force python")))
    orig = env.engine._copy_payload

    def fake(job, src, dst, item, src_now, tol):
        if item.rel == "a.dcm":
            raise sync_core.SyncError("boom")
        return orig(job, src, dst, item, src_now, tol)

    monkeypatch.setattr(env.engine, "_copy_payload", fake)
    plan, res = env.run(env.job(cancel_on_error=True, threads=1))
    assert res.status == "stopped" and res.failed == 1
    assert not (env.right / "b.dcm").exists()


def test_file_id_reuse_skips_stat_for_unchanged(tmp_path, monkeypatch):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    job = env.job()
    env.run(job)
    calls = []
    orig = sync_core.LocalEndpoint.fill_file_id

    def counting(self, entry):
        calls.append(entry.rel)
        return orig(self, entry)

    monkeypatch.setattr(sync_core.LocalEndpoint, "fill_file_id", counting)
    plan = env.plan(job)
    assert plan.counts == {R.CAT_EQUAL: 1}
    assert calls == [], "未改动文件不应再 os.stat 取 file id"
    write(env.left / "b.dcm", b"B", 1000)
    plan = env.plan(job)
    assert calls == [], "无基线差异项没有重命名候选，不应逐文件 os.stat 取 file id"


# ===================== 空目录删除（二期尾巴） =====================

def test_mirror_deletes_extra_empty_dirs(tmp_path):
    env = Env(tmp_path)
    write(env.left / "keep" / "a.dcm", b"A", 1000)
    (env.right / "keep").mkdir()
    (env.right / "old" / "old2").mkdir(parents=True)
    job_off = env.job(variant="mirror", allow_delete=False)
    plan, res = env.run(job_off)
    assert plan.dirs_to_delete == {}
    assert (env.right / "old" / "old2").is_dir()

    job_on = env.job(variant="mirror", allow_delete=True)
    plan, res = env.run(job_on)
    assert set(plan.dirs_to_delete["p-1"]) == {"old", "old/old2"}
    assert res.dirs_deleted >= 2
    assert not (env.right / "old").exists()
    assert (env.right / "keep" / "a.dcm").read_bytes() == b"A"


def test_two_way_deletes_extra_empty_dirs_on_right(tmp_path):
    env = Env(tmp_path)
    write(env.left / "keep" / "a.dcm", b"A", 1000)
    (env.right / "keep").mkdir()
    (env.right / "extra").mkdir()
    job = env.job(variant="two-way", allow_delete=True)
    plan = env.plan(job)
    assert "extra" in plan.dirs_to_delete.get("p-1", [])
    env.execute(job, plan)
    assert not (env.right / "extra").exists()


# ===================== 版本目录自动清理 =====================

def test_version_retention_cleans_only_old_stamps(tmp_path):
    import datetime
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    now = datetime.datetime.now()
    old = now - datetime.timedelta(days=60)
    old_name = old.strftime("%Y%m%d-%H%M%S") + "-1"
    new_name = now.strftime("%Y%m%d-%H%M%S") + "-2"
    vdir = env.right / config.SYNC_VERSION_DIR
    write(vdir / old_name / "old.dcm", b"OLD", 1000)
    write(vdir / new_name / "new.dcm", b"NEW", 1000)

    # 0 = 不清理
    job0 = env.job(version_keep_days=0)
    env.run(job0)
    assert (vdir / old_name).is_dir()

    job = env.job(version_keep_days=30)
    plan, res = env.run(job)
    assert res.versions_purged >= 1
    assert not (vdir / old_name).exists()
    assert (vdir / new_name).is_dir()


# ===================== 网络盘（UNC/映射盘）扫描 =====================

def test_is_network_path_detection(tmp_path):
    assert sync_core._is_network_path(r"\\server\share\dir") is True
    assert sync_core._is_network_path("//server/share") is True
    assert sync_core._is_network_path(str(tmp_path)) is False


def test_local_scan_parallel_for_remote_fs(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a" / "f1.dcm", b"1", 1000)
    write(env.left / "b" / "f2.dcm", b"22", 1001)
    ep = sync_core.LocalEndpoint({"kind": "local", "path": str(env.left)})
    ep.fs_remote = True
    res = ep.scan(workers=3)
    assert set(res.files) == {"a/f1.dcm", "b/f2.dcm"}
    assert res.files["b/f2.dcm"].size == 2
    assert {"a", "b"} <= res.dirs


def test_remote_fs_side_skips_file_id_stat(tmp_path, monkeypatch):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    ep = sync_core.LocalEndpoint({"kind": "local", "path": str(env.left)})
    ep.fs_remote = True
    calls = []
    monkeypatch.setattr(ep, "fill_file_id", lambda e: calls.append(e.rel))
    res = ep.scan()
    sync_core.SyncEngine._fill_side_file_ids(ep, res, {}, "l")
    assert calls == []
    assert res.files["a.dcm"].file_id is None


def test_lazy_equal_page_does_not_materialize_all(tmp_path):
    env = Env(tmp_path)
    for i in range(50):
        write(env.left / ("f%02d.dcm" % i), b"x", 1000)
    job = env.job()
    env.run(job)                       # 建基线
    plan = env.plan(job)
    assert plan.counts == {R.CAT_EQUAL: 50}
    assert len(plan._equal_rows) == 50
    assert plan._items_cache is None
    p1 = plan.page(0, 10, category="equal")
    assert p1["total"] == 50 and len(p1["rows"]) == 10
    assert plan._items_cache is None
    p2 = plan.page(0, 10, hide_equal=False)
    assert p2["total"] == 50 and len(p2["rows"]) == 10
    assert plan._items_cache is None
    p3 = plan.page(0, 10, hide_equal=True)
    assert p3["total"] == 0 and p3["rows"] == []


def test_equal_rows_spill_to_sqlite_and_page(tmp_path):
    env = Env(tmp_path)
    for i in range(20):
        write(env.left / ("s%02d.dcm" % i), b"x", 1000)
    job = env.job()
    env.run(job)
    plan = env.plan(job)
    rows = list(plan._equal_rows)
    store = sync_core._EqualRows(threshold=3)
    for row in rows:
        store.append(row)
    assert len(store) == 20 and store._store is not None
    assert list(store)[0][1] == rows[0][1]
    assert len(store[2:5]) == 3
    plan._equal_rows = store
    plan._items_cache = None
    p = plan.page(0, 10, hide_equal=False)
    assert p["total"] == 20 and len(p["rows"]) == 10
    pe = plan.page(5, 5, category="equal")
    assert pe["total"] == 20 and len(pe["rows"]) == 5
    assert plan._items_cache is None
    plan.close()


def test_large_plan_streaming_path(tmp_path):
    """统一原生流式路径：扫描→外部排序→合并分类→执行。"""
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    write(env.left / "sub" / "b.dcm", b"BB", 2000)
    job = env.job()
    plan, res = env.run(job)
    assert res.status == "done" and res.copied == 2
    assert plan.counts == {R.CAT_LEFT_ONLY: 2}
    assert (env.right / "a.dcm").read_bytes() == b"AAAA"
    assert (env.right / "sub" / "b.dcm").read_bytes() == b"BB"
    # 再对比 → 相等项走流式 equal sink
    plan2 = env.plan(job)
    assert plan2.counts == {R.CAT_EQUAL: 2}
    assert plan2.total() == 2
    # 左改一个 → 大路径差异项 + 覆盖
    write(env.left / "a.dcm", b"AAAAAA", 3000)
    plan3, res3 = env.run(job)
    assert res3.copied == 1
    assert env.right.joinpath("a.dcm").read_bytes() == b"AAAAAA"


def test_equal_baseline_bulk_path(tmp_path, monkeypatch):
    """强制走 upsert_sync_equal_rows：首次同步全是 equal，也要把基线写进去。"""
    monkeypatch.setattr(sync_core, "_EQUAL_BASELINE_BULK", 0)
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    write(env.right / "a.dcm", b"AAAA", 1000)
    write(env.left / "b.dcm", b"BB", 2000)
    write(env.right / "b.dcm", b"BB", 2000)
    job = env.job()
    plan, res = env.run(job)
    assert res.copied == 0 and res.status == "done"
    st = env.db.load_sync_state("p-1")
    assert set(st) == {"a.dcm", "b.dcm"}
    assert st["a.dcm"]["last_action"] == "equal"
    # 基线确实可用于后续分类（删左端文件 → 右端 after-left-delete，而不是普通 right_only）
    (env.left / "a.dcm").unlink()
    plan2, res2 = env.run(job)
    assert plan2.counts.get(R.CAT_RIGHT_AFTER_LEFT_DELETE, 0) == 1
    assert res2.copied == 0


def test_stream_plan_reports_sort_and_classify_progress(tmp_path):
    env = Env(tmp_path)
    for i in range(20):
        write(env.left / ("f%02d.dcm" % i), b"x", 1000)
        write(env.right / ("f%02d.dcm" % i), b"x", 1000)
    events = []
    env.engine.build_plan(env.job(), [], progress=events.append)
    phases = {e.get("phase") for e in events}
    assert "scan" in phases
    assert "sort" in phases
    assert "classify" in phases
    assert any(e.get("phase") == "classify" and int(e.get("total", 0)) >= 20
               for e in events)


def test_execute_reports_baseline_progress(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    write(env.right / "a.dcm", b"A", 1000)
    job = env.job()
    plan = env.plan(job)
    events = []
    res = env.engine.execute(job, plan, [], progress=events.append)
    assert res.status == "done" and res.copied == 0
    assert any(e.get("phase") == "baseline" for e in events)


def test_stop_before_compare(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"A", 1000)
    ev = threading.Event()
    ev.set()
    with pytest.raises(sync_core.SyncCancelled):
        env.engine.build_plan(env.job(), [], stop_event=ev)


def test_backup_dated_copy_collision_adds_suffix(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"L1", 1000)
    write(env.right / "a.dcm", b"RR", 3000)
    job = env.job()
    _, res = env.run(job)
    assert res.copied == 1 and (env.right / "a.dcm").read_bytes() == b"RR"
    dated1 = list(env.right.glob("a_*.dcm"))
    assert len(dated1) == 1 and dated1[0].read_bytes() == b"L1"
    write(env.left / "a.dcm", b"L2!", 2000)
    _, res2 = env.run(job)
    assert res2.copied == 1
    assert (env.right / "a.dcm").read_bytes() == b"RR"
    dated2 = sorted(p for p in env.right.glob("a_*.dcm") if p != dated1[0])
    assert len(dated2) == 1 and dated2[0].read_bytes() == b"L2!"


def test_resume_skips_completed_items(tmp_path):
    env = Env(tmp_path)
    for i in range(10):
        write(env.left / ("f%02d.dcm" % i), b"x", 1000)
    job = env.job()
    plan = env.plan(job)
    # 模拟“已经复制完成但中途停止”的前 3 项
    for it in plan.real_items[:3]:
        write(env.right / it.rel, b"x", 1000)
        it.status = "done"
    res = env.execute(job, plan)
    assert res.status == "done" and res.copied == 7 and res.failed == 0
    assert len(list(env.right.glob("*.dcm"))) == 10


def test_run_log_written_and_old_logs_pruned(tmp_path, monkeypatch):
    import os
    logs = tmp_path / "logs"
    logs.mkdir()
    old = logs / "sync-old.log"
    old.write_text("old", encoding="utf-8")
    old_time = time.time() - 20 * 86400
    os.utime(old, (old_time, old_time))
    monkeypatch.setattr(config, "SCHEDULE_LOG_DIR", str(logs))
    rl = sync_core.SyncRunLog(
        "测试任务", "compare",
        {"variant": "backup", "compare": "time_size", "mtime_tolerance_s": 2,
         "threads": 2, "allow_delete": False, "pairs": []})
    rl.log("detail-line")
    rl.progress({"phase": "scan", "side": "left", "files": 10, "bytes": 1024})
    text = open(rl.path, encoding="utf-8").read()
    assert "detail-line" in text
    assert "进度 scan" in text
    assert not old.exists()


def test_version_naming_time_file_and_replace(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"NEW", 2000)
    write(env.right / "a.dcm", b"OLD", 1000)
    plan, res = env.run(env.job(version_naming="time_file"))
    assert res.status == "done" and res.copied == 1 and res.versioned == 1
    assert (env.right / "a.dcm").read_bytes() == b"NEW"
    vers = env.versions()
    assert len(vers) == 1 and vers[0].read_bytes() == b"OLD"
    assert vers[0].name.startswith("a.dcm ")
    assert vers[0].suffix == ".dcm"

    write(env.left / "b.dcm", b"NEW2", 3000)
    write(env.right / "b.dcm", b"OLD2", 2500)
    plan, res = env.run(env.job(version_naming="replace"))
    assert res.status == "done" and res.copied == 1
    rep = [p for p in env.versions() if p.name == "b.dcm"]
    assert len(rep) == 1 and rep[0].read_bytes() == b"OLD2"


def test_version_naming_applies_to_mirror_delete(tmp_path):
    env = Env(tmp_path)
    write(env.right / "extra.dcm", b"EXTRA", 1000)
    plan, res = env.run(env.job(variant="mirror", allow_delete=True,
                                version_naming="time_file"))
    assert res.deleted == 1 and not (env.right / "extra.dcm").exists()
    vers = env.versions()
    assert len(vers) == 1 and vers[0].read_bytes() == b"EXTRA"
    assert vers[0].name.startswith("extra.dcm ") and vers[0].suffix == ".dcm"


def test_custom_version_dir(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"NEW", 2000)
    write(env.right / "a.dcm", b"OLD", 1000)
    plan, res = env.run(env.job(version_dir=".my_versions"))
    assert res.copied == 1 and res.failed == 0
    assert (env.right / "a.dcm").read_bytes() == b"NEW"
    custom = [p for p in (env.right / ".my_versions").rglob("*") if p.is_file()]
    assert len(custom) == 1 and custom[0].read_bytes() == b"OLD"
    assert env.versions() == []


def test_version_dir_date_macro(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"NEW", 2000)
    write(env.right / "a.dcm", b"OLD", 1000)
    plan, res = env.run(env.job(version_dir="Rev_%Year%"))
    assert res.copied == 1 and res.failed == 0
    dirs = [p for p in env.right.iterdir()
            if p.is_dir() and p.name.startswith("Rev_")]
    assert len(dirs) == 1
    files = [p for p in dirs[0].rglob("*") if p.is_file()]
    assert len(files) == 1 and files[0].read_bytes() == b"OLD"


def test_version_dir_nested_relative(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"NEW", 2000)
    write(env.right / "a.dcm", b"OLD", 1000)
    job = env.job(version_dir="Revisions/2026")
    plan, res = env.run(job)
    assert res.copied == 1 and res.failed == 0
    files = [p for p in (env.right / "Revisions" / "2026").rglob("*")
             if p.is_file()]
    assert len(files) == 1 and files[0].read_bytes() == b"OLD"
    # 顶层 Revisions 必须被扫描跳过，再次对比应全部相同
    assert env.plan(job).counts == {R.CAT_EQUAL: 1}


def test_time_file_old_versions_purged(tmp_path):
    env = Env(tmp_path)
    vdir = env.right / config.SYNC_VERSION_DIR
    vdir.mkdir()
    old = vdir / "a.dcm 20200101-000000.dcm"
    new = vdir / "a.dcm 20991231-235959.dcm"
    old.write_bytes(b"OLD-VERSION")
    new.write_bytes(b"NEW-VERSION")
    write(env.left / "a.dcm", b"CURRENT", 1000)
    job = env.job(version_naming="time_file", version_keep_days=1)
    plan, res = env.run(job)
    assert res.failed == 0
    assert not old.exists()
    assert new.exists()


def test_time_file_max_count_purged(tmp_path):
    env = Env(tmp_path)
    vdir = env.right / config.SYNC_VERSION_DIR
    vdir.mkdir()
    for day in range(1, 6):
        (vdir / ("a.dcm 2020010%d-000000.dcm" % day)).write_bytes(
            ("V%d" % day).encode())
    write(env.left / "a.dcm", b"CURRENT", 1000)
    job = env.job(version_naming="time_file", version_keep_days=0,
                  version_keep_max=2)
    plan, res = env.run(job)
    assert res.failed == 0
    remaining = sorted(p.name for p in vdir.glob("a.dcm *"))
    assert remaining == ["a.dcm 20200104-000000.dcm",
                         "a.dcm 20200105-000000.dcm"]


def test_time_file_min_count_kept_when_old(tmp_path):
    env = Env(tmp_path)
    vdir = env.right / config.SYNC_VERSION_DIR
    vdir.mkdir()
    for day in range(1, 6):
        (vdir / ("a.dcm 2020010%d-000000.dcm" % day)).write_bytes(
            ("V%d" % day).encode())
    write(env.left / "a.dcm", b"CURRENT", 1000)
    job = env.job(version_naming="time_file", version_keep_days=1,
                  version_keep_min=3)
    plan, res = env.run(job)
    assert res.failed == 0
    remaining = sorted(p.name for p in vdir.glob("a.dcm *"))
    assert remaining == ["a.dcm 20200103-000000.dcm",
                         "a.dcm 20200104-000000.dcm",
                         "a.dcm 20200105-000000.dcm"]


def test_local_endpoint_enable_long_path(tmp_path):
    ep = sync_core.LocalEndpoint({"kind": "local", "path": str(tmp_path)})
    ep.enable_long_path()
    assert ep.root.startswith("\\\\?\\")


def test_pair_compare_override(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    write(env.right / "a.dcm", b"BBBB", 1000)
    job = env.job(compare="time_size")
    assert [i for i in env.plan(job).items
            if i.action != R.ACT_NONE] == []
    job["pairs"][0]["compare"] = "content"
    plan = env.plan(job)
    assert len(plan.items) == 1
    assert plan.items[0].action == R.ACT_COPY_L2R


def test_pair_synchronize_override_executes(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"AAAA", 1000)
    write(env.right / "b.dcm", b"BBBB", 1000)
    job = env.job(variant="backup")
    job["pairs"][0].update({
        "variant": "custom",
        "custom_rules": {"left_only": "copy_l2r", "right_only": "delete_r",
                         "left_newer": "copy_l2r", "right_newer": "copy_l2r",
                         "conflict": "skip"},
        "allow_delete": True, "delete_mode": "version",
        "version_naming": "time_folder", "version_dir": "pv"})
    plan, res = env.run(job)
    assert res.copied == 1 and res.deleted == 1 and res.failed == 0
    assert (env.right / "a.dcm").read_bytes() == b"AAAA"
    assert not (env.right / "b.dcm").exists()
    assert any(p.name == "b.dcm" for p in (env.right / "pv").rglob("b.dcm"))


def test_delete_mode_permanent_skips_version_dir(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"NEW", 2000)
    write(env.right / "a.dcm", b"OLD", 1000)
    plan, res = env.run(env.job(delete_mode="permanent"))
    assert res.copied == 1 and res.failed == 0 and res.versioned == 0
    assert (env.right / "a.dcm").read_bytes() == b"NEW"
    assert env.versions() == []


def test_delete_mode_permanent_mirror_delete(tmp_path):
    env = Env(tmp_path)
    write(env.right / "extra.dcm", b"EXTRA", 1000)
    plan, res = env.run(env.job(variant="mirror", allow_delete=True,
                                delete_mode="permanent"))
    assert res.deleted == 1 and res.failed == 0
    assert not (env.right / "extra.dcm").exists()
    assert env.versions() == []


def test_delete_mode_recycle_local(tmp_path):
    env = Env(tmp_path)
    probe = tmp_path / "probe-recycle.txt"
    probe.write_bytes(b"x")
    if not sync_core._recycle_local_path(str(probe)):
        pytest.skip("这个环境不支持回收站")
    assert not probe.exists()
    write(env.left / "a.dcm", b"NEW", 2000)
    write(env.right / "a.dcm", b"OLD", 1000)
    plan, res = env.run(env.job(delete_mode="recycle"))
    assert res.copied == 1 and res.failed == 0 and res.versioned == 0
    assert (env.right / "a.dcm").read_bytes() == b"NEW"
    assert env.versions() == []


def test_verify_copied_files_success(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"VERIFY-OK", 1000)
    plan, res = env.run(env.job(verify_copied_files=True))
    assert res.copied == 1 and res.failed == 0
    assert (env.right / "a.dcm").read_bytes() == b"VERIFY-OK"


def test_verify_copied_files_reports_mismatch(tmp_path, monkeypatch):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"VERIFY-BAD", 1000)
    orig = sync_core.LocalEndpoint.hash_file

    def fake(self, entry):
        if self.root.endswith("right") and entry.rel == "a.dcm":
            return "not-the-same-hash"
        return orig(self, entry)

    monkeypatch.setattr(sync_core.LocalEndpoint, "hash_file", fake)
    plan, res = env.run(env.job(verify_copied_files=True))
    assert res.copied == 0 and res.failed == 1


def test_verify_copied_files_dated_copy(tmp_path):
    env = Env(tmp_path)
    write(env.left / "a.dcm", b"LEFT", 1000)
    write(env.right / "a.dcm", b"RIGHT", 2000)
    plan, res = env.run(env.job(verify_copied_files=True))
    assert res.copied == 1 and res.failed == 0
    assert (env.right / "a.dcm").read_bytes() == b"RIGHT"
    dated = [p for p in env.right.iterdir()
             if p.is_file() and p.name.startswith("a_")]
    assert dated and dated[0].read_bytes() == b"LEFT"
