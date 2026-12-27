# -*- coding: utf-8 -*-
"""失败清单：exe 同目录不可写时回退到 data 目录。"""
import transfer_core
import config


def test_failed_list_falls_back_to_data_dir(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(transfer_core.sys, "frozen", True, raising=False)
    monkeypatch.setattr(transfer_core.sys, "executable",
                        str(tmp_path / "missing" / "tool.exe"))

    class UI(object):
        def __init__(self):
            self.logs = []

        def _update_log(self, msg):
            self.logs.append(msg)

    obj = transfer_core.TransferCore.__new__(transfer_core.TransferCore)
    obj._ui = UI()
    path = obj._save_failed_list([("s.dcm", "d.dcm", "boom")])
    assert path and path.startswith(str(data_dir))
    assert "s.dcm\td.dcm\tboom" in open(path, encoding="utf-8").read()
