# -*- coding: utf-8 -*-
"""同步引擎本地端到端判据：计划、备份/镜像/更新、版本目录、基线、清理、锁。"""
import threading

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

    def versions(self):
        d = self.right / config.SYNC_VERSION_DIR
        return list(d.rglob("*")) if d.exists() else []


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
    with pytest.raises(sync_core.SyncError):
        env.plan(env.job(variant="two-way"))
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

    # 备份端修改 → 被源端覆盖（旧版进版本）
    write(env.right / "a.dcm", b"ZZZZ", 3000)
    plan, res = env.run(job)
    assert plan.items[0].category == R.CAT_RIGHT_NEWER and res.copied == 1
    assert (env.right / "a.dcm").read_bytes() == b"BBBBBB"
    assert len([p for p in env.versions() if p.name == "a.dcm"]) == 2

    # 源端删除 → 备份保留
    (env.left / "a.dcm").unlink()
    plan, res = env.run(job)
    assert plan.items[0].category == R.CAT_RIGHT_AFTER_LEFT_DELETE
    assert plan.items[0].action == R.ACT_NONE
    assert (env.right / "a.dcm").read_bytes() == b"BBBBBB"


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
