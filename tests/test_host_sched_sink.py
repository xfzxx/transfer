# -*- coding: utf-8 -*-
"""_HostSchedSink 必须暴露 source_type / dest_type。

Web 档的 sched_form / sched_save 会经 `SchedTab._collect_task_params()` 读取这两个变量；
宿主句柄漏了它们，新建/编辑传输类定时任务就会 AttributeError（真实注册冒烟抓到的缺陷）。
"""

from types import SimpleNamespace

import file_transfer


def test_host_sched_sink_exposes_source_and_dest_type():
    app = SimpleNamespace(source_type="ftp", dest_type="local")
    sink = file_transfer._HostSchedSink(app)
    assert sink.source_type == "ftp"
    assert sink.dest_type == "local"
