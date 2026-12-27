# -*- coding: utf-8 -*-
r"""取便携 Chromium（ungoogled-chromium，Windows x64）→ `installer\vendor\chromium\`。

【为什么是它】兼容版要在「没有 WebView2、没有可用系统浏览器（只有 IE）、也没有
.NET」的机器上跑 Web 界面。WebView2 是系统组件、pywebview 要 .NET，都靠不住；
直接把一份 Chromium 解压到程序目录里，用 `chrome.exe --app=http://127.0.0.1:端口/`
开一个无地址栏窗口 —— 免安装、免管理员、不碰系统组件。

【来源】https://github.com/ungoogled-software/ungoogled-chromium-windows
  开源构建（BSD 许可的 Chromium 去 Google 服务组件版），压缩包内含单层目录。

用法：
    python installer/fetch-chromium.py                 # 已解压则跳过；无 zip 则下载
    python installer/fetch-chromium.py --zip <路径>     # 用已下好的 zip
    python installer/fetch-chromium.py --force          # 重新解压
"""
import hashlib
import os
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, "vendor")
DEST_DIR = os.path.join(VENDOR, "chromium")
ZIP_PATH = os.path.join(VENDOR, "chromium.zip")

CHROMIUM_VERSION = "159.0.8154.112-1.1"
URL = ("https://github.com/ungoogled-software/ungoogled-chromium-windows/"
       "releases/download/%s/ungoogled-chromium_%s_windows_x64.zip"
       % (CHROMIUM_VERSION, CHROMIUM_VERSION))
SHA256 = "0605aabc71e05a580023bc660d07ba2bbc704c2605f641d955e35d01d27d311f"
SIZE = 207526857


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if total:
                sys.stdout.write("\r  下载中 %5.1f%%  (%.0f / %.0f MB)"
                                 % (got * 100.0 / total, got / 1048576.0, total / 1048576.0))
                sys.stdout.flush()
        sys.stdout.write("\n")


def _extract(zip_path):
    r"""解压并剥掉包内单层目录 → vendor\chromium\chrome.exe。"""
    if os.path.isdir(DEST_DIR):
        import shutil
        shutil.rmtree(DEST_DIR)
    os.makedirs(DEST_DIR, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename
            if info.is_dir():
                continue
            parts = name.split("/", 1)
            rel = parts[1] if len(parts) == 2 and parts[1] else parts[0]
            target = os.path.join(DEST_DIR, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    dst.write(chunk)


def main():
    force = "--force" in sys.argv
    zip_arg = None
    if "--zip" in sys.argv:
        zip_arg = sys.argv[sys.argv.index("--zip") + 1]
    exe = os.path.join(DEST_DIR, "chrome.exe")
    if os.path.isfile(exe) and not force and zip_arg is None:
        print("已存在，跳过：%s（%.1f MB）" % (exe, os.path.getsize(exe) / 1048576.0))
        return 0
    os.makedirs(VENDOR, exist_ok=True)
    zip_path = zip_arg or ZIP_PATH
    if zip_arg is None and not os.path.isfile(zip_path):
        print("从 %s 下载 Chromium %s（约 %.0f MB）…"
              % (URL, CHROMIUM_VERSION, SIZE / 1048576.0))
        _download(URL, zip_path)
    if zip_arg is None or os.path.isfile(zip_path):
        digest = _sha256(zip_path)
        if digest != SHA256:
            print("[错误] SHA256 不符：%s\n       期望 %s" % (digest, SHA256))
            return 1
    print("解压 %s → %s …" % (zip_path, DEST_DIR))
    _extract(zip_path)
    if not os.path.isfile(exe):
        print("[错误] 解压后找不到 chrome.exe")
        return 1
    print("完成：%s" % exe)
    return 0


if __name__ == "__main__":
    sys.exit(main())
