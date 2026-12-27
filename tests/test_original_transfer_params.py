# -*- coding: utf-8 -*-
"""原「文件传输」定时任务参数必须带 source_type/dest_type，否则无头 FTP 会被当成本地路径。"""
import types

import sched_tab
import transfer_form


class _Var(object):
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


def test_transfer_task_params_include_types():
    fake = types.SimpleNamespace(
        source_path=_Var("ftp://127.0.0.1:2121/src"),
        source_type=_Var("ftp"),
        source_list=["ftp://127.0.0.1:2121/src"],
        dest_path=_Var(r"D:\out"),
        dest_type=_Var("local"),
        multi_dest=_Var(False), dest_path2=_Var(""),
        transfer_mode=_Var("copy"), file_filter=_Var(""),
        thread_count=_Var(1), flatten=_Var(False), ftp_timeout=_Var(10),
        retry_count=_Var(1), reconnect_count=_Var(1), db_keep_days=_Var(30),
        log_level=_Var("INFO"), log_export_dir=_Var(""),
        date_template=_Var(""))
    p = sched_tab.SchedTab._collect_task_params(fake)
    assert p["source_type"] == "ftp" and p["dest_type"] == "local"
    assert p["source_path"].startswith("ftp://")


def test_apply_active_profile_keeps_tls_fields():
    class V(object):
        def __init__(self, value):
            self.value = value

        def get(self):
            return self.value

        def set(self, value):
            self.value = value

    fake = types.SimpleNamespace(
        ftp_profiles=[{"name": "t", "host": "127.0.0.1", "port": 2121,
                       "user": "u", "password": "p", "remote_dir": "/",
                       "tls_mode": "explicit", "allow_selfsigned": True}],
        ftp_active="t", source_type=V("ftp"), dest_type=V("local"),
        source_path=V("ftp://127.0.0.1:2121/src"),
        dest_path=V(r"D:\out"), ftp_source_config=None, ftp_dest_config=None)
    transfer_form.TransferForm._apply_active_profile(fake)
    assert fake.ftp_source_config["tls_mode"] == "explicit"
    assert fake.ftp_source_config["allow_selfsigned"] is True
