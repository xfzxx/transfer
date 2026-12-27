# -*- coding: utf-8 -*-
"""开机选壳：C3 → C4（仅现代浏览器）→ 自带便携 Chromium → 提示（绝不交给 IE）。"""
import os

import host_probe
import web_app


def _reader(mapping):
    def read(key_path, value_name):
        return mapping.get((key_path, value_name))
    return read


def test_is_modern_browser_whitelist():
    for progid in ("MSEdgeHTM", "ChromeHTML", "ChromiumHTM",
                   "FirefoxURL-308046B0AF4A39CB", "BraveHTML",
                   "VivaldiHTM", "OperaStable", "ThoriumHTM"):
        assert host_probe.is_modern_browser(progid) is True, progid
    for progid in (None, "", "IE.HTTP", "AppXq0fevzme2pys62n3e0fbqa7peapykr8v"):
        assert host_probe.is_modern_browser(progid) is False, progid


def test_default_browser_progid_reads_http_then_https():
    http_keys = {(host_probe.URL_ASSOC_HTTP, "ProgId"): "ChromeHTML"}
    assert host_probe.default_browser_progid(_reader(http_keys)) == "ChromeHTML"

    https_only = {(host_probe.URL_ASSOC_HTTPS, "ProgId"): "MSEdgeHTM"}
    assert host_probe.default_browser_progid(_reader(https_only)) == "MSEdgeHTM"

    assert host_probe.default_browser_progid(_reader({})) is None

    def boom(key_path, value_name):
        raise RuntimeError("registry denied")
    assert host_probe.default_browser_progid(boom) is None


def test_choose_shell_order():
    assert web_app._choose_shell(True, False, None) == "c3"
    assert web_app._choose_shell(True, True, "chrome.exe") == "c3"
    assert web_app._choose_shell(False, True, "chrome.exe") == "c4"
    assert web_app._choose_shell(False, False, "chrome.exe") == "portable"
    assert web_app._choose_shell(False, False, None) is None


def test_find_portable_browser_paths(tmp_path):
    assert web_app._find_portable_browser([]) is None
    exe = tmp_path / "chrome.exe"
    assert web_app._find_portable_browser([str(exe)]) is None
    exe.write_bytes(b"MZ")
    assert web_app._find_portable_browser([str(exe)]) == str(exe)
    # 第一个不存在时继续看下一个
    assert web_app._find_portable_browser([str(tmp_path / "nope.exe"), str(exe)]) == str(exe)
    assert web_app._find_portable_browser() == web_app._find_portable_browser(None)


def test_portable_browser_cmd_is_app_window(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    exe = str(tmp_path / "browser" / "chrome.exe")
    cmd = web_app._portable_browser_cmd(exe, "http://127.0.0.1:8765/")
    assert cmd[0] == exe
    assert "--app=http://127.0.0.1:8765/" in cmd
    assert "--no-first-run" in cmd
    profile = [a for a in cmd if a.startswith("--user-data-dir=")][0]
    assert profile.endswith(os.path.join("文件传输工具", "browser-profile"))
    assert os.path.isdir(profile.split("=", 1)[1])
