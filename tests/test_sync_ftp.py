# -*- coding: utf-8 -*-
"""同步引擎的 FTP/FTPS 端到端判据：用 pyftpdlib 在本机起一个真 FTP 服务器。"""
import logging
import ftplib
import os
import socket
import threading
import time

import pytest

try:
    from pyftpdlib.authorizers import DummyAuthorizer
    from pyftpdlib.handlers import FTPHandler
    from pyftpdlib.servers import FTPServer
except ImportError:            # 开发环境没装测试依赖时跳过（CI 的 requirements-dev 里有）
    DummyAuthorizer = FTPHandler = FTPServer = None

import config
import ftp_client
import state_db
import sync_core
import sync_rules as R
import sync_ffs


def write(path, data=b"x", mtime=1700000000):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))
    return path


class _FtpServer(object):
    def __init__(self, root):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        auth = DummyAuthorizer()
        auth.add_user("u", "p", str(root), perm="elradfmwMT")
        handler = FTPHandler
        handler.authorizer = auth
        self.srv = FTPServer(("127.0.0.1", self.port), handler)
        self.thread = threading.Thread(
            target=self.srv.serve_forever, daemon=True,
            kwargs={"timeout": 0.05, "handle_exit": False})
        self.thread.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.2).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("测试 FTP 服务器没起来")

    def close(self):
        try:
            self.srv.close_all()
        except Exception:
            pass
        self.thread.join(timeout=2)


class FtpEnv(object):
    def __init__(self, tmp_path):
        self.root = tmp_path
        self.ftp_root = tmp_path / "ftp"
        (self.ftp_root / "backup").mkdir(parents=True)
        (self.ftp_root / "src").mkdir(parents=True)
        self.local = tmp_path / "local"
        self.local.mkdir()
        self.server = _FtpServer(self.ftp_root)
        self.profile = {"name": "t", "host": "127.0.0.1", "port": self.server.port,
                        "user": "u", "password": "p", "remote_dir": "/",
                        "tls_mode": "none", "allow_selfsigned": False}
        self.profiles = [self.profile]
        self.db = state_db.TransferStateDB(str(tmp_path / "sync.db"))
        self.db.ensure_schema()
        self.engine = sync_core.SyncEngine(self.db, ftp_timeout=5)

    def job(self, variant="backup", left="local", right="ftp",
            compare="time_size", allow_delete=False, **kw):
        left_ep = ({"kind": "local", "path": str(self.local)} if left == "local"
                   else {"kind": "ftp", "path": "/src", "profile": "t"})
        right_ep = ({"kind": "ftp", "path": "/backup", "profile": "t"}
                    if right == "ftp"
                    else {"kind": "local", "path": str(self.local)})
        return config._clean_sync_job({
            "id": "j-ftp", "name": "ftp测试", "variant": variant,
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

    def close(self):
        self.server.close()


@pytest.fixture()
def ftp_env(tmp_path):
    if FTPServer is None:
        pytest.skip("没装 pyftpdlib（requirements-dev.txt）")
    logging.getLogger("pyftpdlib").setLevel(logging.CRITICAL)
    env = FtpEnv(tmp_path)
    yield env
    env.close()


def _versions(root, name):
    d = root / config.SYNC_VERSION_DIR
    return [p for p in d.rglob(name)] if d.exists() else []


def test_ftp_upload_backup_semantics(ftp_env):
    env = ftp_env
    write(env.local / "a.dcm", b"AAAA", 1000)
    job = env.job()
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_ONLY
    assert plan.items[0].action == R.ACT_COPY_L2R
    res = env.execute(job, plan)
    assert res.status == "done" and res.copied == 1
    remote = env.ftp_root / "backup" / "a.dcm"
    assert remote.read_bytes() == b"AAAA"
    st = env.db.load_sync_state("p-1")["a.dcm"]
    assert st["l_size"] == 4 and st["r_size"] == 4
    assert st["r_mtime"] is not None

    # 第二次：上传没保留 mtime 也不会被误判成右端较新（靠基线）
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_EQUAL and res.copied == 1

    # 远端被删 → 从源端补回
    remote.unlink()
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_AFTER_RIGHT_DELETE
    res = env.execute(job, plan)
    assert res.copied == 1 and remote.read_bytes() == b"AAAA"

    # 源端修改 → 上传 + 旧版进远端版本目录
    write(env.local / "a.dcm", b"BBBBBB", 2000)
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_NEWER
    res = env.execute(job, plan)
    assert res.copied == 1 and remote.read_bytes() == b"BBBBBB"
    vers = _versions(env.ftp_root / "backup", "a.dcm")
    assert len(vers) == 1 and vers[0].read_bytes() == b"AAAA"

    # 源端删除 → 备份保留
    (env.local / "a.dcm").unlink()
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_RIGHT_AFTER_LEFT_DELETE
    assert plan.items[0].action == R.ACT_NONE
    assert remote.read_bytes() == b"BBBBBB"


def test_ffs_xml_remote_ftp_profile_import(ftp_env, tmp_path):
    env = ftp_env
    write(env.local / "a.dcm", b"XML-FTP", 1000)
    xml = """<FreeFileSync XmlType="BATCH" XmlFormat="23">
<Compare Variant="TimeAndSize" Symlinks="Exclude"/>
<Synchronize><Differences LeftOnly="right" RightOnly="right" LeftNewer="right" RightNewer="right"/></Synchronize>
<Filter/>
<FolderPairs><Pair><Left>%s</Left>
<Right>ftp://u:p@127.0.0.1:%d/backup</Right></Pair></FolderPairs>
</FreeFileSync>""" % (env.local, env.server.port)
    path = tmp_path / "remote.ffs_batch"
    path.write_text(xml, encoding="utf-8")
    job = sync_ffs.import_ffs_batch(str(path))
    plan = env.engine.build_plan(job, [])
    res = env.engine.execute(job, plan, [])
    assert res.status == "done" and res.copied == 1
    assert (env.ftp_root / "backup" / "a.dcm").read_bytes() == b"XML-FTP"


def test_ftp_source_download_and_restore(ftp_env):
    env = ftp_env
    write(env.ftp_root / "src" / "a.dcm", b"REMOTE", 1000)
    job = env.job(left="ftp", right="local")
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_ONLY
    res = env.execute(job, plan)
    assert res.copied == 1
    local_file = env.local / "a.dcm"
    assert local_file.read_bytes() == b"REMOTE"

    # 下载完成后基线生效 → 第二次相同
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_EQUAL

    # 本地（备份端）被删 → 从 FTP 源补回
    local_file.unlink()
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_AFTER_RIGHT_DELETE
    res = env.execute(job, plan)
    assert res.copied == 1 and local_file.read_bytes() == b"REMOTE"

    # 远端源修改 → 下载，旧版本地文件进本地版本目录
    write(env.ftp_root / "src" / "a.dcm", b"REMOTE2", 2000)
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_LEFT_NEWER
    res = env.execute(job, plan)
    assert res.copied == 1 and local_file.read_bytes() == b"REMOTE2"
    assert len(_versions(env.local, "a.dcm")) == 1


def test_ftp_content_compare_reads_remote(ftp_env):
    env = ftp_env
    write(env.local / "a.dcm", b"hello", 1000)
    write(env.ftp_root / "backup" / "a.dcm", b"hello", 1000)
    job = env.job(compare="content")
    plan = env.plan(job)
    assert plan.items[0].category == R.CAT_EQUAL

    write(env.ftp_root / "backup" / "a.dcm", b"world", 1700000000)
    plan = env.plan(job)
    it = plan.items[0]
    assert it.category in (R.CAT_LEFT_NEWER, R.CAT_RIGHT_NEWER)
    assert it.action == (R.ACT_COPY_DATED if it.category == R.CAT_RIGHT_NEWER
                         else R.ACT_COPY_L2R)


def test_ftp_mirror_deletes_remote_into_version(ftp_env):
    env = ftp_env
    write(env.local / "a.dcm", b"A", 1000)
    write(env.ftp_root / "backup" / "a.dcm", b"A", 1000)
    write(env.ftp_root / "backup" / "extra.dcm", b"EXTRA", 1000)

    job_off = env.job(variant="mirror", allow_delete=False)
    plan, res = env.run(job_off)
    it = {i.rel: i for i in plan.items}["extra.dcm"]
    assert it.action == R.ACT_SKIP
    assert (env.ftp_root / "backup" / "extra.dcm").exists()

    job_on = env.job(variant="mirror", allow_delete=True)
    plan, res = env.run(job_on)
    it = {i.rel: i for i in plan.items}["extra.dcm"]
    assert it.action == R.ACT_DELETE_R
    assert res.deleted == 1
    assert not (env.ftp_root / "backup" / "extra.dcm").exists()
    vers = _versions(env.ftp_root / "backup", "extra.dcm")
    assert len(vers) == 1 and vers[0].read_bytes() == b"EXTRA"


def test_ftp_cleanup_backup_only(ftp_env):
    env = ftp_env
    write(env.ftp_root / "backup" / "old1.dcm", b"O1", 1000)
    job = env.job()
    plan = env.plan(job)
    assert plan.items[0].action == R.ACT_NONE
    res = env.engine.cleanup_backup_only(job, [("p-1", "old1.dcm")], env.profiles)
    assert res.status == "done" and res.deleted == 1
    assert not (env.ftp_root / "backup" / "old1.dcm").exists()
    assert len(_versions(env.ftp_root / "backup", "old1.dcm")) == 1


def test_ftp_validation_errors(ftp_env):
    env = ftp_env
    job = env.job()
    job["pairs"][0]["right"]["profile"] = "nope"
    with pytest.raises(sync_core.SyncError):
        env.plan(job)
    job2 = env.job()
    job2["pairs"][0]["right"]["path"] = "/does-not-exist"
    with pytest.raises(sync_core.SyncError):
        env.plan(job2)


def test_ftp_endpoint_passes_tls_settings(monkeypatch):
    import ftp_client
    captured = {}

    class FakeConn(object):
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(ftp_client, "FTPPooledConn", FakeConn)
    profile = {"name": "t", "host": "h", "user": "u", "password": "p", "port": 2121,
               "tls_mode": "explicit", "allow_selfsigned": True}
    ep = sync_core.FtpEndpoint(
        {"kind": "ftp", "path": "/backup", "profile": "t"}, [profile], timeout=7)
    ep._get_conn()
    assert captured["tls_mode"] == "explicit"
    assert captured["allow_selfsigned"] is True
    assert captured["timeout"] == 7


def test_ftp_parallel_upload_uses_threads(ftp_env):
    env = ftp_env
    for i in range(6):
        write(env.local / ("f%02d.dcm" % i), b"data-%d" % i, 1000 + i)
    job = env.job(threads=3)
    plan, res = env.run(job)
    assert res.status == "done" and res.copied == 6 and res.failed == 0
    for i in range(6):
        assert (env.ftp_root / "backup" / ("f%02d.dcm" % i)).read_bytes() \
            == b"data-%d" % i
    assert len(env.db.load_sync_state("p-1")) == 6


def test_ftp_list_remote_dirs(ftp_env):
    env = ftp_env
    r = sync_core.list_remote_dirs("ftp", env.profiles, "t", "/")
    assert r["ok"] is True and {"backup", "src"} <= set(r["dirs"])
    assert r["parent"] == "/"
    r2 = sync_core.list_remote_dirs("ftp", env.profiles, "t", "/backup")
    assert r2["ok"] is True and r2["path"] == "/backup"
    assert r2["parent"] == "/"


def test_ftp_parallel_scan_nested_dirs(ftp_env):
    env = ftp_env
    write(env.local / "a" / "f1.dcm", b"1", 1000)
    write(env.local / "b" / "f2.dcm", b"22", 1001)
    write(env.local / "c" / "d" / "f3.dcm", b"333", 1002)
    job = env.job(threads=3)
    plan, res = env.run(job)
    assert res.status == "done" and res.copied == 3 and res.failed == 0
    for rel in ("a/f1.dcm", "b/f2.dcm", "c/d/f3.dcm"):
        assert (env.ftp_root / "backup" / rel).exists()


def test_ftp_helper_remembers_mlsd_unsupported():
    class FakeFTP:
        def __init__(self):
            self.calls = []
        def cwd(self, path):
            return None
        def retrlines(self, cmd, cb):
            self.calls.append(cmd)
            if cmd == "MLSD":
                raise ftplib.error_perm("500 MLSD not understood")
            cb("drwxr-xr-x 1 u g 0 Jan 01 2020 dir")

    h = ftp_client.FTPHelper.__new__(ftp_client.FTPHelper)
    h.ftp = FakeFTP()
    h._mlsd_ok = True
    h.list_dir_strict("/a")
    h.list_dir_strict("/b")
    assert h.ftp.calls == ["MLSD", "LIST", "LIST"]
