# -*- coding: utf-8 -*-
"""FTP 连接池 TLS 透传 + 同步要用的流式哈希/改名/mtime 小操作。"""
import calendar
import hashlib
import re
import time
from pathlib import Path

import ftp_client

ROOT = Path(__file__).resolve().parent.parent


class _FakeFTP(object):
    def __init__(self, data=b"abc"):
        self.data = data
        self.calls = []

    def retrbinary(self, cmd, callback, blocksize=8192, rest=None):
        self.calls.append(cmd)
        callback(self.data)

    def sendcmd(self, cmd):
        self.calls.append(cmd)
        return "213 20261225103045"

    def rename(self, src, dst):
        self.calls.append(("rename", src, dst))


def test_helper_hash_file_streams_remote():
    h = ftp_client.FTPHelper("h", "u", "p")
    h.ftp = _FakeFTP(b"hello world")
    assert h.hash_file("/x.bin") == hashlib.sha256(b"hello world").hexdigest()
    assert h.ftp.calls == ["RETR /x.bin"]


def test_helper_mtime_parses_mdtm():
    h = ftp_client.FTPHelper("h", "u", "p")
    h.ftp = _FakeFTP()
    want = calendar.timegm(time.strptime("20261225103045", "%Y%m%d%H%M%S"))
    assert h.mtime("/x.bin") == want
    assert h.ftp.calls == ["MDTM /x.bin"]


def test_helper_mtime_none_when_command_fails():
    class BadFTP(object):
        def sendcmd(self, cmd):
            raise IOError("500 not implemented")

    h = ftp_client.FTPHelper("h", "u", "p")
    h.ftp = BadFTP()
    assert h.mtime("/x.bin") is None


def test_helper_rename_delegates():
    h = ftp_client.FTPHelper("h", "u", "p")
    h.ftp = _FakeFTP()
    h.rename("/a", "/b")
    assert h.ftp.calls == [("rename", "/a", "/b")]


def test_pooled_conn_passes_tls_to_helper(monkeypatch):
    captured = {}

    class FakeHelper(object):
        def __init__(self, *args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs

        def set_log_callback(self, cb):
            pass

        def connect(self):
            pass

        def disconnect(self):
            pass

    monkeypatch.setattr(ftp_client, "FTPHelper", FakeHelper)
    conn = ftp_client.FTPPooledConn(
        "h", "u", "p", 21, 10, None, None,
        tls_mode="explicit", allow_selfsigned=True)
    conn.connect()
    assert captured["kwargs"]["tls_mode"] == "explicit"
    assert captured["kwargs"]["allow_selfsigned"] is True
    assert captured["args"][:5] == ("h", "u", "p", 21, 10)


def test_connection_pool_passes_tls_to_every_conn(monkeypatch):
    created = []

    class FakeConn(object):
        def __init__(self, *args, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr(ftp_client, "FTPPooledConn", FakeConn)
    ftp_client.FTPConnectionPool("h", "u", "p", 2121, size=3,
                                 tls_mode="implicit", allow_selfsigned=True)
    assert len(created) == 3
    assert all(k["tls_mode"] == "implicit" and k["allow_selfsigned"] is True
               for k in created)


def test_pooled_conn_hash_and_mtime_and_rename(monkeypatch):
    class FakeHelper(object):
        def hash_file(self, path, algorithm):
            return "digest:%s:%s" % (algorithm, path)

        def rename(self, src, dst):
            return ("renamed", src, dst)

        def mtime(self, path):
            return 12345

    conn = ftp_client.FTPPooledConn("h", "u", "p")
    conn._helper = FakeHelper()
    conn._last_ok_at = time.monotonic()
    monkeypatch.setattr(conn, "ensure_connected", lambda: None)
    assert conn.hash_file("/x", "sha256") == "digest:sha256:/x"
    assert conn.mtime("/x") == 12345
    assert conn.rename("/a", "/b") == ("renamed", "/a", "/b")


def test_all_pool_construction_sites_pass_tls():
    """防回归：所有建池/建连接处都必须显式带 tls_mode（否则 FTPS 退化成明文）。"""
    for name in ("ftp_transfer.py", "maintenance_worker.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        found = list(re.finditer(r"ftp_client\.(FTPConnectionPool|FTPPooledConn)\(", text))
        assert found, name
        for m in found:
            chunk = text[m.start():m.start() + 900]
            assert "tls_mode=" in chunk, "%s 里有一处建连接没传 tls_mode：\n%s" % (
                name, chunk[:200])
            assert "allow_selfsigned=" in chunk, "%s 里有一处建连接没传 allow_selfsigned" % name
