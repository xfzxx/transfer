# -*- mode: python ; coding: utf-8 -*-
# Win7 x64 专用精简包（Python 3.8 + 封存 Tk 界面，仅传输/设置/定时任务，无同步）。
# 正常 2.8.x 构建用 文件传输工具.spec；本 spec 只在 Win7 兼容打包时使用：
#   D:\AI\08-env\python38\python.exe -m PyInstaller --noconfirm ^
#       --workpath build\win7 --distpath dist-win7 win7_transfer.spec
import os
import re

from PyInstaller.utils.hooks import collect_data_files, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
    VarStruct, VSVersionInfo)

_here = globals().get("SPECPATH") or os.path.abspath(os.getcwd())

# ttkbootstrap 1.11 + Pillow：子模块按名字动态导入，数据文件显式收集
_tb_datas = collect_data_files('ttkbootstrap')
_tb_hidden = collect_submodules('ttkbootstrap') + ['PIL._tkinter_finder']

# Win7 没有 Universal CRT 更新（KB2999226）时，Python 3.8 会缺 api-ms-win-crt-*.dll。
# 把 Windows SDK 的 UCRT redist 以应用本地（app-local）方式一起打进 exe。
_ucrt_dir = r"C:\Program Files (x86)\Windows Kits\10\Redist\ucrt\DLLs\x64"
_ucrt = []
if os.path.isdir(_ucrt_dir):
    _ucrt = [(os.path.join(_ucrt_dir, f), ".")
             for f in sorted(os.listdir(_ucrt_dir)) if f.lower().endswith(".dll")]

with open(os.path.join(_here, "config.py"), encoding="utf-8") as _f:
    _m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', _f.read(), re.M)
_VER = _m.group(1) if _m else "0.0.0"
_nums = [int(x) for x in (_VER.split(".") + ["0", "0", "0"])[:3]]
_ver4 = (_nums[0], _nums[1], _nums[2], 0)
_version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_ver4, prodvers=_ver4, mask=0x3f, flags=0x0,
                      OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
    kids=[
        StringFileInfo([
            StringTable('080404B0', [
                StringStruct('CompanyName', '院内文件传输'),
                StringStruct('FileDescription', '文件传输工具 (Win7 兼容版)'),
                StringStruct('FileVersion', _VER),
                StringStruct('InternalName', 'transfer-win7'),
                StringStruct('OriginalFilename', '文件传输工具-Win7.exe'),
                StringStruct('ProductName', '文件传输工具'),
                StringStruct('ProductVersion', _VER),
            ])
        ]),
        VarFileInfo([VarStruct('Translation', [0x0804, 1200])]),
    ])

_ver_path = os.path.join(_here, "build", "win7", "version_info.txt")
os.makedirs(os.path.dirname(_ver_path), exist_ok=True)
with open(_ver_path, "w", encoding="utf-8") as _f:
    _f.write(str(_version_info))

a = Analysis(
    ['win7_entry.py'],
    pathex=[_here],
    binaries=_ucrt,
    datas=_tb_datas,
    hiddenimports=_tb_hidden,
    # 同步模块与 Win7 不需要的依赖整块排除；传输路径本身不引用它们。
    excludes=['sync_tab', 'sync_core', 'sync_realtime', 'sync_cli', 'sync_ffs',
              'sync_rules', 'sync_tmp', 'sync_native', 'web_app', 'web_host',
              'web_kit', 'webview', 'paramiko', 'watchdog', 'tkinterdnd2',
              'unittest', 'test', 'pydoc'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='文件传输工具-Win7',
    icon=os.path.join(_here, 'app.ico'),
    version=_ver_path,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                    # 与主包同一条红线：UPX 易触发杀软
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
