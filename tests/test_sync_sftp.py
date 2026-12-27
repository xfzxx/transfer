# -*- coding: utf-8 -*-
"""SFTP 端点判据：用一个「本地目录假装的 SFTP 客户端」跑引擎端到端。

说明：这里不连真实 SSH/SFTP 服务器（CI 里没有），而是把 paramiko 换成假的
SSHClient / SFTP 对象，所有文件操作都落在 tmp_path 里 —— 引擎调用序列、基线、
版本目录、双向保留两份这些逻辑与真实 SFTP 走的是同一套 SftpEndpoint 代码。
真实 SFTP 服务器请上线前现场验一次（见 docs/sync-design.md）。
"""
import os
import shutil
import types

import pytest

import config
import state_db
import sync_core
import sync_rules as R


def write(path, data=b"x", mtime=1700000000):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))
    return path


class _Attr(object):
    def __init__(self, filename, st):
        self.filename = filename
        self.st_size = st.st_size
        self.st_mtime = st.st_mtime
        self.st_mode = st.st_mode


class _FakeSFTP(object):
    def __init__(self, root):
        self.root = str(root)

    def _p(self, remote):
        return os.path.join(self.root, str(remote).lstrip("/"))

    def stat(self, remote):
        st = os.stat(self._p(remote))
        return _Attr(os.path.basename(str(remote)), st)

    def listdir_attr(self, remote):
        d = self._p(remote)
        out = []
        for name in os.listdir(d):
            out.append(_Attr(name, os.stat(os.path.join(d, name))))
        return out

    def open(self, remote, mode="rb"):
        return open(self._p(remote), mode)

    def put(self, local, remote):
        shutil.copyfile(local, self._p(remote))

    def get(self, remote, local):
        shutil.copyfile(self._p(remote), local)

    def mkdir(self, remote):
        os.mkdir(self._p(remote))

    def rename(self, old, new):
        os.rename(self._p(old), self._p(new))

    def remove(self, remote):
        os.remove(self._p(remote))

    def close(self):
        pass


class _FakeSSHClient(object):
    root = None

    def set_missing_host_key_policy(self, policy):
        pass

    def connect(self, **kwargs):
        self.kwargs = kwargs

    def open_sftp(self):
        return _FakeSFTP(self.root)

    def close(self):
        pass


class SftpEnv(object):
    def __init__(self, tmp_path, monkeypatch):
        self.root = tmp_path
        self.sftp_root = tmp_path / "sftp_root"
        (self.sftp_root / "backup").mkdir(parents=True)
        (self.sftp_root / "src").mkdir(parents=True)
        self.local = tmp_path / "local"
        self.local.mkdir()
        _FakeSSHClient.root = str(self.sftp_root)
        fake = types.SimpleNamespace(
            SSHClient=_FakeSSHClient, AutoAddPolicy=lambda: object())
        monkeypatch.setattr(sync_core, "paramiko", fake)
        self.profile = {"name": "t", "host": "fake-host", "port": 22,
                        "user": "u", "password": "p", "remote_dir": "/",
                        "tls_mode": "none", "allow_selfsigned": False}
        self.profiles = [self.profile]
        self.db = state_db.TransferStateDB(str(tmp_path / "sync.db"))
        self.db.ensure_schema()
        self.engine = sync_core.SyncEngine(self.db, ftp_timeout=5)

    def job(self, variant="backup", left="local", right="sftp",
            compare="time_size", allow_delete=False, **kw):
        left_ep = ({"kind": "local", "path": str(self.local)} if left == "local"
                   else {"kind": "sftp", "path": "/src", "profile": "t"})
        right_ep = ({"kind": "sftp", "path": "/backup", "profile": "t"}
                    if right == "sftp"
                    else {"kind": "local", "path": str(self.local)})
        return config._clean_sync_job({
            "id": "j-sftp", "name": "sftp测试", "variant": variant,
            "compare": compare, "allow_delete": allow_delete,
            "pairs": [{"id": "p-1", "left": left_ep, "right": right_ep}],
            **kw})

    def plan(self, job):
        return self.engine.build_plan(job, self.profiles)

    def execute(self, job, plan):
        return self.engine.execute(job, plan, self.profiles)

    def run(self, job):
        plan = self.plan(job)
        return plan, self.execute(job, plan)


@pytest.fixture()
def sftp_env(tmp_path, monkeypatch):
    return SftpEnv(tmp_path, monkeypatch)


def _versions(root, name):
    d = root / config.SYNC_VERSION_DIR
    return [p for p in d.rglob(name)] if d.exists() else []


def test_sftp_upload_backup_semantics(sftp_env):
    env = sftp_env
    write(env.local / "a.dcm", b"AAAA", 1000)
    job = env.job()
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_ONLY
    res = env.execute(job, plan)
    assert res.status == "done" and res.copied == 1
    remote = env.sftp_root / "backup" / "a.dcm"
    assert remote.read_bytes() == b"AAAA"
    st = env.db.load_sync_state("p-1")["a.dcm"]
    assert st["l_size"] == 4 and st["r_size"] == 4

    # 第二次：基线生效（SFTP 上传不保留 mtime 也不会误判）
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_EQUAL

    # 远端被删 → 从源端补回
    remote.unlink()
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_AFTER_RIGHT_DELETE
    res = env.execute(job, plan)
    assert res.copied == 1 and remote.read_bytes() == b"AAAA"

    # 源端修改 → 上传 + 旧版进远端版本目录
    write(env.local / "a.dcm", b"BBBBBB", 2000)
    plan = env.plan(job)
    res = env.execute(job, plan)
    assert res.copied == 1 and remote.read_bytes() == b"BBBBBB"
    vers = _versions(env.sftp_root / "backup", "a.dcm")
    assert len(vers) == 1 and vers[0].read_bytes() == b"AAAA"

    # 源端删除 → 备份保留
    (env.local / "a.dcm").unlink()
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_RIGHT_AFTER_LEFT_DELETE
    assert plan.items[0].action == R.ACT_NONE


def test_sftp_source_download(sftp_env):
    env = sftp_env
    write(env.sftp_root / "src" / "a.dcm", b"REMOTE", 1000)
    job = env.job(left="sftp", right="local")
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_ONLY
    res = env.execute(job, plan)
    assert res.copied == 1 and (env.local / "a.dcm").read_bytes() == b"REMOTE"
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_EQUAL

    # 本地（备份端）被删 → 从 SFTP 源补回
    (env.local / "a.dcm").unlink()
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_AFTER_RIGHT_DELETE
    res = env.execute(job, plan)
    assert res.copied == 1 and (env.local / "a.dcm").read_bytes() == b"REMOTE"


def test_sftp_content_compare_and_mirror_delete(sftp_env):
    env = sftp_env
    write(env.local / "a.dcm", b"hello", 1000)
    write(env.sftp_root / "backup" / "a.dcm", b"hello", 1000)
    job = env.job(compare="content")
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_EQUAL

    write(env.sftp_root / "backup" / "a.dcm", b"world", 2000)
    plan = env.plan(job)
    assert plan.items[0].category in (R.CAT_LEFT_NEWER, R.CAT_RIGHT_NEWER)

    write(env.local / "b.dcm", b"B", 1000)
    write(env.sftp_root / "backup" / "extra.dcm", b"EXTRA", 1000)
    job_m = env.job(variant="mirror", allow_delete=True)
    plan, res = env.run(job_m)
    acts = {i.rel: i.action for i in plan.items}
    assert acts["extra.dcm"] == R.ACT_DELETE_R
    assert res.deleted == 1 and not (env.sftp_root / "backup" / "extra.dcm").exists()
    assert len(_versions(env.sftp_root / "backup", "extra.dcm")) == 1


def test_sftp_two_way_keep_both(sftp_env):
    env = sftp_env
    write(env.local / "a.dcm", b"base", 1000)
    write(env.sftp_root / "backup" / "a.dcm", b"base", 1000)
    env.run(env.job(variant="two-way"))
    write(env.local / "a.dcm", b"LEFT2", 2000)
    write(env.sftp_root / "backup" / "a.dcm", b"RIGHT2", 3000)
    job = env.job(variant="two-way")
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_CONFLICT
    plan.set_choice("p-1", "a.dcm", R.CHOICE_BOTH)
    res = env.execute(job, plan)
    assert res.failed == 0
    assert (env.local / "a.dcm").read_bytes() == b"LEFT2"
    assert (env.sftp_root / "backup" / "a.dcm").read_bytes() == b"LEFT2"
    l_conf = list(env.local.glob("a.conflict-*.dcm"))
    r_conf = list((env.sftp_root / "backup").glob("a.conflict-*.dcm"))
    assert len(l_conf) == 1 and len(r_conf) == 1
    assert l_conf[0].read_bytes() == b"RIGHT2"
    assert r_conf[0].read_bytes() == b"RIGHT2"
    assert len(env.db.load_sync_state("p-1")) == 2


def test_sftp_validation_and_bad_profile(sftp_env):
    env = sftp_env
    job = env.job()
    job["pairs"][0]["right"]["profile"] = "nope"
    with pytest.raises(sync_core.SyncError):
        env.plan(job)
    job2 = env.job()
    job2["pairs"][0]["right"]["path"] = "/does-not-exist"
    with pytest.raises(sync_core.SyncError):
        env.plan(job2)


def test_sftp_missing_paramiko_is_reported(sftp_env, monkeypatch):
    env = sftp_env
    monkeypatch.setattr(sync_core, "paramiko", None)
    job = env.job()
    with pytest.raises(sync_core.SyncError) as ei:
        env.plan(job)
    assert "paramiko" in str(ei.value)


def test_sftp_endpoint_is_constructed(tmp_path):
    ep = sync_core.SftpEndpoint(
        {"kind": "sftp", "path": "/backup", "profile": "t"},
        [{"name": "t", "host": "h", "port": 22, "user": "u", "password": "p"}])
    assert ep.kind == "sftp" and ep.root == "/backup"
    assert ep.describe().startswith("SFTP h/backup")


def test_sftp_compress_option_passed_to_paramiko(sftp_env):
    env = sftp_env
    env.profile["compress"] = True
    ep = sync_core.SftpEndpoint(
        {"kind": "sftp", "path": "/backup", "profile": "t"}, env.profiles)
    try:
        ep._get_conn()
        assert ep._conns
        client, _sftp = ep._conns[0]
        assert client.kwargs["compress"] is True
    finally:
        ep.close()


def test_web_sftp_test_connection(sftp_env):
    from web_app import WebBridge
    r = WebBridge.sftp_test({
        "host": "fake-host", "port": 22, "user": "u", "password": "p",
        "remote_dir": "/", "compress": True})
    assert r["ok"] is True and "SFTP" in r["message"]


def test_sftp_list_remote_dirs(sftp_env):
    env = sftp_env
    r = sync_core.list_remote_dirs("sftp", env.profiles, "t", "/")
    assert r["ok"] is True and {"backup", "src"} <= set(r["dirs"])
    assert r["parent"] == "/"
    r2 = sync_core.list_remote_dirs("sftp", env.profiles, "t", "/backup")
    assert r2["ok"] is True and r2["path"] == "/backup" and r2["parent"] == "/"
