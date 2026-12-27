# 回滚与重新打包说明

## 1. 一键切回旧前端（旧 `web/` 一字未动）

旧前端保留在 `web/index.html`、`web/app.js`、`web/app.css`（未删除、未改名、未覆盖），并用 git tag `web-legacy-v2.8.0` 固定基线。

### 方式 A：环境变量（无需改代码、无需重打包）
```powershell
# 源码运行
$env:TRANSFER_WEB_FRONTEND = "legacy"
python web_app.py --c4
# 或直接指定任意静态目录（调试/灰度）
$env:TRANSFER_WEB_DIR = "D:\AI\05-code\transfer\web"
python web_app.py --c4
```
- 打包 exe 同样识别这两个环境变量（`web_app.py` 的 `WEB_DIR` 选择逻辑，frozen 下也生效）。
- 去掉环境变量即恢复新前端（默认：存在 `web/dist/index.html` 用 `web/dist`）。

### 方式 B：改静态目录默认值（彻底回滚）
1. 把 `web/dist` 移走/改名（例如删除 `web/dist` 目录即可让默认逻辑退回旧 `web/`）。
2. 或恢复 `web_app.py` 中 `WEB_DIR` 旧两行（见 git 历史/`docs/frontend-contract.md`）。
3. 重打包（见下）。

### 方式 C：回滚到重构前的完整提交
```bash
git checkout web-legacy-v2.8.0 -- web/index.html web/app.js web/app.css web_app.py
# 或整体 checkout tag；旧版安装包在 delivery\文件传输工具-v2.7.94\ 等历史目录
```

## 2. 重新打包（无需联网即可完成——构建产物已入库）

### 只改后端 Python / 重新出 exe
```powershell
cd D:\AI\05-code\transfer
D:\AI\08-env\python312\python.exe -m PyInstaller --noconfirm "文件传输工具.spec"
```
> spec 打包整个 `web/`（含 `web/dist/` 与旧 `web/`），无需 Node/npm。

### 前端源码有改动时才需要 Node（一次性联网装依赖）
```powershell
cd D:\AI\05-code\transfer\web-next
npm ci --registry=https://registry.npmmirror.com   # 或官方源；package-lock.json 已入库锁定版本
npm run build                                       # 输出 web-next/dist
# 同步到运行目录（PyInstaller 打包的是 web/）：
Remove-Item -Recurse -Force ..\web\dist
Copy-Item -Recurse dist ..\web\dist
```
开发调试（免复制）：`npm run dev` 起 Vite（`/api` 代理到 `127.0.0.1:8765`），同时源码目录另起后端：
```powershell
$env:FTP_TRANSFER_DATA_DIR = "D:\AI\99-temp\shot-data"   # 隔离数据
python web_app.py --c4 --port 8765 --no-browser
```

### 三档安装包
```powershell
$env:NSIS_MAKENSIS = "D:\AI\99-temp\nsis-build\dist\nsis-3.10\makensis.exe"
D:\AI\08-env\python312\python.exe installer\build.py            # 完整版
D:\AI\08-env\python312\python.exe installer\build.py --lite     # 轻量版
D:\AI\08-env\python312\python.exe installer\build.py --compat   # 兼容版（需 installer\vendor\chromium\；
                                                                # 缺失时先 python installer\fetch-chromium.py）
```
产物在 `installer\out\`；把三个 exe 与 `SHA256SUMS.txt` 复制到 `delivery\文件传输工具-<版本>\`（本次为 `delivery\文件传输工具-v2.8.0\`），指南由 `docs/用户安装与首次使用指南.md` 转 CRLF 生成 `.txt`。

## 3. 验收脚本（可选，需 Python playwright + 便携 Chromium）
```powershell
cd D:\AI\05-code\transfer
python web-next\e2e\smoke_p0_legacy.py   # 旧前端基线（legacy 模式）
python web-next\e2e\smoke_p1.py          # 壳 + 四条隐性行为 + 分包
python web-next\e2e\smoke_p2_p6.py       # 关键可写操作
python web-next\e2e\smoke_layout.py      # 1280/1366/1024 无横向溢出
python web-next\e2e\shoot_screenshots.py # 重拍 19 张截图
```
所有脚本使用隔离演示数据 `D:\AI\99-temp\shot-data`（`demo_data.py` 生成），不会触碰真实 `data/` 与真实 FTP 配置。

## 4. 数据 / 兼容注意
- 新前端与旧前端共用同一后端与同一份 `data/`，回滚不丢配置、状态库、同步任务、定时任务。
- 新前端只改静态文件与 `WEB_DIR` 选择，不改任何 API / 数据格式，可直接与旧前端来回切换。
