# transfer — 文件传输工具

本地硬盘 ↔ FTP 服务器之间批量传文件的 Windows 桌面工具。整个文件夹递归传，复制或移动，
支持断点续传——几百 TB 传到一半断了，接着往下跑，不用从头再来。

另有第四页「同步」：FreeFileSync 风格的多对目录同步（备份 / 镜像 / 更新 / 双向 / 自定义），
支持本地、FTP/FTPS、SFTP，含版本目录、FFS `.ffs_batch` XML 导入导出、复制后校验、VSS、ACL、长路径等。

界面壳（**Web 唯一主线，Tk 已封存**）：`--c3` WebView2 窗口壳 / `--c4` 系统现代浏览器 /
`--portable` 自带便携 Chromium（兼容版）。不带参数时自动选壳：WebView2 → 系统现代浏览器 →
自带便携 Chromium → 提示；**默认浏览器是 IE / 旧 Edge 时绝不交给它渲染**。
`--tk` 真 Tk 窗口保留在 `legacy/tk-v2.8.0` 存档分支，只作备查、不再新增功能。
**C3（WebView2 窗口）模式**下点窗口关闭按钮只是收进右下角托盘（传输/对比/同步继续跑）：左键单击托盘图标还原窗口，右键菜单「显示主界面 / 退出程序」；真正退出也可用「设置」页的「退出程序」。C4 / 便携模式仍保持关页/关窗即退出。

**运行环境**：Windows 10 x64（1809+）/ Windows 11 / Windows Server 2016+（桌面体验）。
不支持 Windows 7 与 Server Core。完整安装包自带 WebView2 离线安装器；兼容版自带便携 Chromium；
都不依赖系统浏览器。

> 本文只是入口页。**使用者请读 [`README_FINAL.md`](README_FINAL.md)**（写给不懂编程的人），
> **开发者请读 [`PROJECT_STATE.md`](PROJECT_STATE.md)**（约 360 KB，设计与踩坑全在里面），
> 同步引擎设计见 [`docs/sync-design.md`](docs/sync-design.md)，FFS 功能对齐清单见
> [`docs/ffs-parity.md`](docs/ffs-parity.md)。

---

## 界面

传输页（多源列表、目标目录、第二目标、进度与日志）：

![传输页](docs/screenshots/01-transfer.png)

设置页（多套 FTP 配置、并发与重试参数、状态库维护）：

![设置页](docs/screenshots/02-settings.png)

定时任务页（写入 Windows 计划任务、无头运行、日期分层增量）：

![定时任务页](docs/screenshots/03-schedule.png)

同步页（FreeFileSync 式：目录对卡片、对比后的差异计划表、行级状态，支持右键排除/外部程序）：

![同步页](docs/screenshots/05-sync-compare.png)

同步设置（同步 / 过滤 / 高级 三个页签，含版本保留、校验、VSS、ACL、长路径等选项）：

![同步设置](docs/screenshots/11-sync-settings-basic.png)

> 更多界面截图见 [`docs/screenshots/`](docs/screenshots/)（共 21 张：19 张界面 + C3/便携真实窗口 2 张）：任务管理、新建/编辑目录对、
> 自定义规则、清理备份独有、FTP 配置、定时任务新建、失败清单、传输完成日志等。

## 能力

- 多源传输：一次加好几个源，点一下「开始传输」按顺序一个接一个传
- 复制 / 移动，递归子目录，文件覆盖策略可选
- 断点续传：中断后从已传位置继续，进度落在本地状态库
- 失败清单：失败条目落成 `.log`，可点「重传失败」只重跑那几条
- 多套 FTP 配置（主机 / 口令 / 远端目录），一键切换「设为当前」
- 第二目标目录：一次同时投递到两处
- 定时任务：写进 Windows 计划任务，无头跑 `--run-task <名字>`，退出码即结果
- 实时速度 / 日志导出 / 清空状态库
- 传输增强（2.9.0）：预检（试运行）/ 稳定文件检测 / FTP 限速与允许传输时段 / 传输方案模板 / 运行历史；
  失败清单按原因分类可筛选导出；FTP 口令 DPAPI 加密；配置包导出导入
- 同步（FreeFileSync 式，第四页「同步」）：多对目录；备份/镜像/更新/双向/自定义五种模式；时间+大小/内容/仅大小三种比较；
  先对比出计划再执行；删除需显式开启并二次确认；被删/被覆盖文件进 `.transfer_versions` 版本目录；
  备份模式右端较新时保留右端，把左端内容另存为 `原名_YYYYMMDD.扩展名` 日期副本；
  可勾选清理备份端独有文件；双向冲突人工选择（左→右/右→左/保留两份/跳过）；
  include/exclude 通配符 + 大小/年龄过滤；本地↔本地、本地↔FTP/FTPS、本地↔SFTP。
  重命名检测（内容哈希版）；命名同步任务、`--run-sync <任务名>` 无头命令行、
  接入 Windows 定时任务（同步页「加入定时任务」）、实时监控（左端本地目录，watchdog）；
  FTP/SFTP 复制也支持多线程（每线程一条连接）；空目录删除（右端）、版本目录保留期自动清理（默认 30 天）、
  FTP/SFTP 远程目录浏览、本地 file id 级重命名检测（file id 或 大小+mtime，再比内容哈希）。
  Web 同步页 2.7.2 起改为 FreeFileSync 式布局：目录对卡片（可交换左右）、目录树、分类徽章、搜索/排序、
  只看差异、行级运行状态、任务管理模态框与集中设置页签；Tk 档 2.7.3 起对齐（目录对卡片、目录树
  Listbox、只看差异、搜索/排序、行级状态、任务管理对话框）。
  2.7.4 扫描提速：FTP/SFTP 目录并行扫描（并发数，最多 4 连接）、MLSD 不支持只试一次、
  本地未改文件复用基线 file id、本地文件不再逐个做 junction 检查。
  2.7.5 计划提速：C++ 原生分类（pybind11，随 exe 打包）、无过滤时跳过逐文件过滤、对比不写任务锁、
  「只看差异」服务端过滤；重复对比 6000 文件 ~0.61s→~0.13～0.17s。
  2.7.6 原生批量复制（本地↔本地的新文件）：6000 小文件首次同步 并发2 8.96s→6.53s、并发4 →5.45s；
  覆盖/版本/删除仍走通用路径，未达 2～4 倍。
  2.7.7 equal 项懒加载（`SyncPlan` 拆真实项/紧凑 equal 行，items 属性按需物化）；内存/对象更省，
  计划段耗时没有明显再降（PlanItem 创建本来只占 ~0.02s）。
  2.7.8 Web 状态即时推送：对比/同步完成时立刻唤醒 SSE，不再等 0.3s 轮询；908 文件演示点击→计划 0.43s→0.31s。
  2.7.9 网络盘（UNC/映射盘）扫描：跳过网络盘侧逐文件 file id 的 os.stat，网络盘目录并行列举。
  2.7.10 原生本地/UNC 扫描器（C++ FindFirstFileExW + 线程池）；本机 6000 文件扫描 0.03～0.05s→约 0.01s。
  2.7.11 大计划差异列表：默认只看差异上限 3000→100,000；全部/相同改为分页懒物化，不再全量建 PlanItem。
  2.7.12 大计划 equal 行超过 20 万后溢出到临时 SQLite，分页/执行从磁盘读，不再常驻 Python tuple。
  2.7.13 大计划扫描/基线流式化：本地↔本地 >20 万文件走二进制扫描→SQLite JOIN 基线，不建全量 scan/baseline dict。
  2.7.14 大路径分类按 5000 行调用 C++；equal 首次基线批量 executemany（不跳过任何行）。
  2.7.15 大路径 Unicode casefold；CSV 流式归并；4.4M 合成元数据分类 310s、基线写入 68s。
  2.7.16 大路径 mmap 扫描读取 + FULL OUTER JOIN + 20000 批；4.4M 合成分类 116.7s、基线 65s。
  2.7.17 大路径 raw chunk（equal 行不建 Entry）；4.4M 合成分类 105.4s、1M 23.9s。
  2.7.18 大路径 baseline 延迟建 dict（equal 行只留原始 tuple）；20 万已有基线 9.67s。
  2.7.19 大路径空 baseline 查询裁列（不选 12 个 NULL baseline 列）；基准波动大。
  2.7.20 无 baseline 时 C++ 分类不再构造 7 个空基线数组；实测仍慢于 FFS 14.14（1.5～1.65s vs 2.75～4.5s）。
  2.7.21 50 万以内大路径用内存 SQLite；300k 实测 2.75～2.89s，仍慢于 FFS 1.52～1.65s。
  2.7.22 60 万以内走原生扫描内存列表 + 内存分类；300k 实测 2.58～2.78s，仍慢于 FFS。
  2.7.23 无 baseline 的内存 raw 分类（不建 Entry）；300k 实测 1.81～1.87s，仍慢于 FFS 1.52～1.65s。
  2.7.24 raw 分类去重复 dict 查找；300k 实测 1.11～1.20s，该场景已快于 FFS。
  2.7.25 无 baseline 内存 raw 路径扩到 600 万；有 baseline 仍 >60 万走 SQLite。
  2.7.26 equal 行内存阈值 250 万 + raw 行对象精简；4.4M 合成分类 42.31→14.69s。
  2.7.27 raw 路径纯小写文件名跳过 casefold 映射；4.4M 合成 14.69→13.39s。
  2.7.28 4.4M 真实文件实测：UNC/SMB 首次同步 55.9s vs FFS 190.2s（3.4x）；已有 baseline 95.7s（2x）。
  2.7.29 原生扫描/复制释放 GIL，修复网络盘扫描时窗口“未响应”；进度条仍可能停在 0% 直到扫描结束。
  2.7.30 大计划分类阶段显示“正在生成计划 x/y”和百分比，修复停在右端计数不动。
  2.7.31 900 万级测试构建：raw 阈值扩到 1200 万、equal 内存阈值 500 万；8.8M 合成分类 28.87s。
  2.7.32 有 baseline 的 time_size/size raw 内存路径；4.4M UNC baseline 88.56s。
  2.7.33 原生扫描实时进度（scan_status）+ 扫描线程翻倍；修复“扫描中”一分钟不动。
  2.7.34 所有模式共享 raw 内存路径（content/custom 走 Python 分支）；仍 ≤1200 万。
  2.7.35 复制 worker 翻倍（threads*2，上限 8）；覆盖/删除/版本仍未改。
  2.7.36 无上限流式重构（大计划不再受文件数阈值限制）；2.7.37 写基线修复；2.7.38 运行日志与停止后续跑；
  2.7.39 对比收尾与网络复制并发；2.7.40 并行扫描/排序、差异项 file-id 跳过；2.7.41 对比后列表 10 秒空白修复、Z: 盘拓扑判定；
  2.7.42 复制并发自动探测；2.7.43 Web 初始只加载 5,000 行；2.7.44 Tk 计划表上限 3,000 行、进度不互相覆盖；
  2.7.45 软件内定时同步表单；2.7.46 版本命名三种方式（时间戳文件/文件夹、替换）；2.7.47 路径宏与卷标；
  2.7.48 CLI JSON 输出、file ID 改名同时改内容；2.7.49 删除去向（版本目录/回收站/永久删除）；2.7.50 SFTP 压缩选项；
  2.7.51 每目录对本地过滤；2.7.52–2.7.53 复制后二进制校验；2.7.54 重命名检测 file ID 基线；2.7.55 符号链接 Follow；
  2.7.56 后台优先级；2.7.57 自定义版本目录名；2.7.58 FTP/SFTP 连接测试按钮；2.7.59 批处理错误策略；
  2.7.60 版本目录日期宏；2.7.61–2.7.63 符号链接 As link；2.7.64 同步期间锁目录；2.7.65 原传输页 FTP 定时任务 source_type 修复；
  2.7.66 自定义规则按数据库变化检测；2.7.67 过滤语法补齐；2.7.68 版本目录嵌套相对路径；2.7.69–2.7.71 include/exclude 空目录规则；
  2.7.72 `--run-sync-file` 任务文件 CLI；2.7.73 原传输页 FTPS tls_mode 丢失修复；2.7.74 原传输页本地续传线程日志修复；2.7.75 失败清单回退 data 目录；
  2.7.76 VSS 卷影复制；2.7.78–2.7.80 FFS `.ffs_batch`/`.ffs_gui` XML 导入导出；2.7.81 ACL/DACL 复制；2.7.82–2.7.85 版本按天/按份数保留、长路径；
  2.7.86–2.7.92 FFS XML 远程 FTP/SFTP URL、Tk/Web 导入导出按钮、SFTP keyfile/agent、timeout=、每对 Compare/Synchronize 覆盖；
  2.7.93 `ftp|ssl` 证书策略对齐；2.7.94 高级 UI（拖入 / 右键排除 / 外部程序与宏 / 缩略图）；2.8.0 版本号定为 2.8.0；
  2.8.0 同步临时文件治理：`.sync_*` 带 PID 标记，启动时自动清理死进程遗留的孤儿文件。
  2.8.1 新前端（React/TS/Vite/Tailwind/Radix）成为默认界面；Web 档定时任务保存修复、传输 KPI 补齐；
  Firefox / 真实计划任务 / C3 与便携窗口验收补齐；版本号升至 2.8.1。
  2.8.2 修复 C3（WebView2 窗口）下确认框/问答框阻塞消息泵导致「主循环没有在跑」；
  修复「工具已移动」提示条重新注册成功后不消失；版本号升 2.8.2。
  2.8.3 原生排序/归并释放 GIL（百万文件对比时界面不再“未响应”、可停止）；
  同步类定时任务详情不再显示空的源/目标与问号；版本号升 2.8.3。
  2.8.4 修复同路径被误报「工具已移动」（忽略计划任务 XML `<Command>` 外层引号），
  横幅文案改为指向「全部重新注册」；版本号升 2.8.4。
  2.8.5 C3 窗口新增系统托盘图标：关窗收进右下角托盘继续跑任务，左键还原，右键显示/退出；版本号升 2.8.5。
  2.8.6 定时任务「刷新状态」会重读磁盘记录（长开界面也能看到上次运行）；同步定时任务补记日志路径与退出码，
  详情显示耗时/删除/改名/传输量/退出码；版本号升 2.8.6。
  2.8.7 C3 托盘创建失败时不再静默放弃：每 0.5 秒后台重试（任务栏未就绪/重启后自动补上），
  失败原因写入界面日志与诊断包；exe 随包带 app.ico；版本号升 2.8.7。
  2.9.0 传输增强：传输预检（试运行，只扫描统计不传）；稳定文件检测（跳过最近 N 分钟内还在写的文件）；
  运行历史（传输/重传/同步，保留 1000 条/90 天，可筛选导出 CSV）；配置包导出/导入（默认不含口令，
  导入前自动备份，重启生效）；口令 DPAPI 加密存储（旧明文配置启动自动迁移）；
  FTP 上传/下载限速与允许传输时段（到点暂停、进入时段继续）；失败清单分类/筛选/导出 CSV、
  重试退避可调；传输方案模板；版本号升 2.9.0。
  2.9.1 --run-sync 无头同步写入运行历史（含失败项明细）；运行历史/同步页可按历史只重传失败项；
  版本号升 2.9.1。
- FreeFileSync 对齐（2.7.36–2.8.0）：`.ffs_batch` / `.ffs_gui` XML 导入导出（含 FTP/SFTP 远程 URL）；
  每目录对可覆盖 Compare / Synchronize 设置；版本目录命名（时间戳文件 / 文件夹 / 替换）、
  `MaxAge` / `MaxCount` / `MinCount` 保留策略与自定义目录名/日期宏；复制后二进制校验；
  删除去向（版本目录 / 回收站 / 永久删除）；VSS 卷影复制；ACL/DACL 权限复制；超 260 字符长路径；
  符号链接 Follow / As link；同步期间锁目录；自定义规则按数据库变化检测；路径宏与卷标；
  批处理错误策略；SFTP keyfile/agent 与压缩；`copy_permissions`、`long_paths` 等在 Tk/Web 可勾选。
- 高级 UI（2.8.0）：拖入文件/文件夹、计划行右键排除、外部程序与宏菜单（`%file%` `%dir%` `%name%`
  `%rel%` `%side%` `%pair%`）、Web 行内缩略图预览、Tk 选中行预览。
- 无头 CLI：`--run-sync <任务名>` / `--run-sync-file <文件>` / `--export-sync <任务名> <xml>`，输出 JSON，退出码即结果。

## 直接使用（exe）

打包后的 exe 双击即用，免装 Python。仓库里**不含** exe（`.gitignore` 屏蔽 `*.exe`，
二进制不进版本库），需要自己打一次，见下面「打包」一节。

> 判断手里的 exe 是否落后于源码：看它的「修改日期」，比项目里任何一个 `.py` 旧就说明该重打了。

## 从源码运行

```bash
pip install -r requirements.txt
python web_app.py --tk       # 纯 Tk 窗口（已封存，仅开发调试/备查）
python web_app.py            # 默认：自动选壳（C3 → C4 → 便携 Chromium）
python web_app.py --c4       # 强制 Web 档，用系统浏览器打开
python web_app.py --c3       # 强制 Web 档，用 WebView2 窗口壳
python web_app.py --portable # 强制用自带便携 Chromium（兼容版外壳）
python web_app.py --port 8123 --no-browser   # 指定端口 / 不起浏览器
```

显式给了参数就**不参与单实例互斥**，也不顺延端口——探针和并排调试要能同时开好几个。
无头模式下由 Windows 计划任务调用 `--run-task <任务名>`，不弹窗。

> `--tk` 是 `file_transfer.__main__` 那条老入口的等价物（同一个 `FileTransferApp`），
> 但走 `web_app.py` 这个统一入口。
> **Tk 界面已于 2026-12-27 封存**：最后一代含 Tk 的完整代码在分支 `legacy/tk-v2.8.0`（标签 `v2.8.0`），
> 更早的纯 Tk 老代码在 `tk-only`（标签 `v0.9-tk`），两者**只作存档、不再维护**。

### 前端（`web-next/`，React 19 + TypeScript + Vite + Tailwind + Radix + zustand + lucide）

- **运行时不需要 Node/npm**：构建产物 `web-next/dist` 与复制到 `web/dist` 的产物都已入库，
  PyInstaller/安装包直接打包 `web/`；`clone` 后无需联网即可打包。
- **只有改前端源码才需要**（一次性联网装依赖）：
  ```bash
  cd web-next
  npm install          # 或 npm ci；registry 用官方源或 npmmirror 均可
  npm run build        # 输出 web-next/dist
  # 把 web-next/dist 同步到 web/dist（或开发期设 TRANSFER_WEB_DIR=.../web-next/dist 直接指向）
  ```
- **静态目录选择**（`web_app.py`，不涉及 API/业务逻辑）：
  1. 环境变量 `TRANSFER_WEB_DIR=<目录>` 优先；
  2. `TRANSFER_WEB_FRONTEND=legacy` → 强制旧 `web/`（**一键回滚**，旧前端一字未动）；
  3. 默认：`web/dist/index.html` 存在则用新前端（`web/dist`），否则退回旧 `web/`。
- 旧前端（`web/index.html`、`app.js`、`app.css`）保留在仓库中至少 1–2 个版本，契约见
  [`docs/frontend-contract.md`](docs/frontend-contract.md)；回滚与重打包步骤见 [`docs/rollback.md`](docs/rollback.md)。
- 冒烟脚本在 `web-next/e2e/`（Python Playwright + 便携 Chromium，隔离演示数据 `D:\AI\99-temp\shot-data`）：
  `smoke_p0_legacy.py`、`smoke_p1.py`、`smoke_p2_p6.py`、`smoke_layout.py`、`smoke_extra.py`、`smoke_firefox.py`、`smoke_sched_real.py`、`shoot_screenshots.py`、`capture_windows.py`。

## 开发约定：改一处还是改两处

**Tk 封存后，新功能与界面改动只做 Web 一处**：不再改 Tk 装配、不再给 `web_host` / `web_kit`
补替身（这两层只减不增，逐步退役）。

| 你改的东西 | 处数 | 动哪里 |
|---|---|---|
| 传输 / 同步逻辑、参数、状态 | 1 | `transfer_core` / `sync_core` / `config` / `state_db` |
| 语义接口（动作与快照） | 1 | `web_app.py`（HTTP 桥 / `_semantic` / 快照） |
| 纯外观与交互 | 1 | `web/app.css` / `web/app.js` / `web/index.html` |
| 新增一个控件或设置项 | 2 | ①后端语义接口/快照（如涉及）②`web/` 三件套 |

旧表格（「新增控件 = Tk 装配 + 替身 + web 三处」）只适用于 `legacy/tk-v2.8.0` 分支与 `--tk` 调试。

## 依赖

见 [`requirements.txt`](requirements.txt)。要点：

- 运行必需 `ttkbootstrap` + `Pillow`（界面控件靠 Pillow 现画）+ `pywebview`（C3 档）
- `pyinstaller` 只在打包时用
- 其余全是标准库（tkinter / sqlite3 / ftplib / threading）

## 主要模块

| 文件 | 职责 |
|---|---|
| `web_app.py` | **打包入口**。自动选壳：C3 WebView2 / C4 系统浏览器 / `--portable` 便携 Chromium；HTTP 服务与桥；静态目录选择（新 `web/dist` / 旧 `web/` 回滚） |
| `web-next/` | **新前端源码**（React+TS+Vite+Tailwind+Radix+zustand+lucide），`web-next/dist/` 为构建产物，`e2e/` 为 Playwright 冒烟与截图脚本 |
| `web/dist/` | 新前端运行产物（`web-next/dist` 的副本，被 PyInstaller/安装包打包）；旧 `web/index.html`、`app.js`、`app.css` 原样保留作回滚 |
| `app_bootstrapper.py` | 启动装配、命令行参数、无头模式 |
| `file_transfer.py` | 主窗口与交互 |
| `transfer_core.py` | 传输核心：复制 / 移动 / 断点 / 失败清单 |
| `ftp_client.py` / `ftp_transfer.py` | FTP 连接操作与传输流程 |
| `state_db.py` | 本地状态库（sqlite），断点记录与 schema 迁移 |
| `config.py` | 配置读写（原子写）、数据落点选择 |
| `transfer_form.py` / `sched_tab.py` / `ui_dialogs.py` | 传输表单 / 定时任务页 / 对话框 |
| `ui_channel.py` | UI 线程泵与跨线程通道 |
| `web_host.py` / `web_kit.py` / `web/` | Web 档宿主替身层、工具层、前端三件套 |
| `host_probe.py` | 开机自检，决定起哪一档 |
| `sync_rules.py` | 同步纯规则：分类 / 动作表 / 容差 / 版本路径 / 过滤（无 IO） |
| `sync_core.py` | 同步引擎：本地/FTP/SFTP 端点、扫描、计划、执行、版本目录、基线、任务锁 |
| `sync_native.cpp` | C++ 原生扩展（pybind11）：原生扫描 / 分类 / 批量复制，随 exe 打包 |
| `sync_ffs.py` | FreeFileSync `.ffs_batch` / `.ffs_gui` XML 导入导出（含远程 URL） |
| `sync_tmp.py` | 同步临时文件 PID 命名与启动时孤儿清理 |
| `sync_cli.py` | 无头同步 CLI：`--run-sync` / `--run-sync-file` / `--export-sync` |
| `sync_realtime.py` / `notify_win.py` / `ui_dnd.py` | 实时监控（watchdog）/ Windows 通知 / 可选拖放（tkinterdnd2） |
| `sync_tab.py` | 第四页「同步」的 Tk 界面与后台线程调度（Web 档走替身 + 快照） |

## 数据落点

优先级从高到低（`config.py` 里的 `_default_data_dir`）：

1. 环境变量 `FTP_TRANSFER_DATA_DIR`
2. 程序同级 `data\`（源码运行即本目录下的 `data\`；exe 即 exe 同目录）
3. `%LOCALAPPDATA%\文件传输工具\data`（仅打包后兜底，防只读位置闪退）

`data\` 里是配置、状态库、日志，**含 FTP 明文口令，已在 `.gitignore` 中屏蔽，绝不入库**。

## 打包

```bash
pyinstaller 文件传输工具.spec
```

必须用 spec，不能手敲 `pyinstaller -F web_app.py`——手敲出来的包会缺模块，一点开就崩。

出来 `dist\文件传输工具.exe` 后，用 `installer/build.py` 生成 NSIS 安装包（`NSIS_MAKENSIS` 指向
`makensis.exe`）：默认「完整版」（带 WebView2 离线安装器）、`--lite` 轻量版、`--compat` 兼容版
（自带便携 Chromium，先跑 `python installer/fetch-chromium.py` 取到 `installer/vendor/chromium\`）；
产物在 `installer/out/`，交付时把安装包、`SHA256SUMS.txt` 一起放进 `delivery\文件传输工具-<版本>\`。

开机选壳顺序（`web_app._choose_shell`）：WebView2 + .NET 4.7.2+ ⇒ C3；否则系统默认浏览器是
Edge / Chrome / Firefox 等现代浏览器 ⇒ C4；否则目录里有随包便携 Chromium ⇒ `--portable`；
都没有 ⇒ 弹窗提示装「兼容版 / 完整版」，**绝不把界面交给 IE 或旧 Edge**。
探测函数在 `host_probe.py`（`detect` / `default_browser_progid` / `is_modern_browser`）。

### Win7 兼容包（仅传输，一次性）

主安装包基于 Python 3.12，**不能**在 Win7 运行。给 Win7 x64 的单独交付包用
`win7_entry.py`（`config.TRANSFER_ONLY=True`，只有传输/设置/定时任务，无同步、无网页界面）
配合 `win7_transfer.spec`，在 D 盘的 Python 3.7.9 环境（`D:\AI\08-env\python37`，
ttkbootstrap 1.10.1 + Pillow 9.5.0 + PyInstaller 5.13.2）里打包：

```bash
D:\AI\08-env\python37\python.exe -m PyInstaller --noconfirm --workpath build\win7py37 --distpath dist-win7 win7_transfer.spec
```

产物 `dist-win7\文件传输工具-Win7.exe`（Python 3.7 + ttkbootstrap 1.10.1 + 内置 UCRT），
交付到 `delivery\文件传输工具-<版本>-win7\`。

> 为什么用 Python 3.7 而不是 3.8：Python 3.8 在 Win7 上加载扩展模块依赖补丁 `KB2533623`，
> 缺它时报 `DLL load failed while importing pyexpat: 参数错误`；3.7.9 走旧的扩展加载方式，
> **不需要该补丁**，适合不让打补丁的 Win7 机器。

## 文档与归档

- `README_FINAL.md` — 使用者说明（版本历史、界面变化、打包步骤）
- `PROJECT_STATE.md` — 开发者文档（设计决策、失败过的方案、契约）
- `docs/sync-design.md` — 同步引擎设计与各版本实现记录
- `docs/ffs-parity.md` — FreeFileSync 功能对齐清单与剩余缺口
- `docs/frontend-contract.md` — 旧前端契约与隐性行为清单（P0 冻结）
- `docs/decisions.md` / `docs/blockers.md` / `docs/progress.md` / `docs/acceptance.md` / `docs/rollback.md` — 前端重构记录
- `docs/用户安装与首次使用指南.md` — 面向最终用户的安装与首次使用指南
- `installer/` — NSIS 安装包脚本（`build.py` 完整版 / `--lite` 轻量版）
- `SUMMARY.md` — 早期阶段小结
- 旧版 exe 不进仓库，单独归档保存

## 版本

git tag 从 `v1.0.0` 起打，起始于 2026-11-03 这批修复。

## 许可

[MIT](LICENSE) © 2026 xfzxx
