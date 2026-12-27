# transfer — 文件传输工具

本地硬盘 ↔ FTP 服务器之间批量传文件的 Windows 桌面工具。整个文件夹递归传，复制或移动，
支持断点续传——几百 TB 传到一半断了，接着往下跑，不用从头再来。

三档壳，**同一套传输内核**：`--tk` 真 Tk 窗口 / `--c3` WebView2 窗口壳 / `--c4` 系统浏览器。
不带参数时由 `host_probe` 自检挑一档（只会挑 C3 或 C4）。

> 本文只是入口页。**使用者请读 [`README_FINAL.md`](README_FINAL.md)**（写给不懂编程的人），
> **开发者请读 [`PROJECT_STATE.md`](PROJECT_STATE.md)**（319 KB，设计与踩坑全在里面）。

---

## 界面

传输页（多源列表、目标目录、第二目标、进度与日志）：

![传输页](docs/screenshots/01-transfer.png)

设置页（多套 FTP 配置、并发与重试参数、状态库维护）：

![设置页](docs/screenshots/02-settings.png)

## 能力

- 多源传输：一次加好几个源，点一下「开始传输」按顺序一个接一个传
- 复制 / 移动，递归子目录，文件覆盖策略可选
- 断点续传：中断后从已传位置继续，进度落在本地状态库
- 失败清单：失败条目落成 `.log`，可点「重传失败」只重跑那几条
- 多套 FTP 配置（主机 / 口令 / 远端目录），一键切换「设为当前」
- 第二目标目录：一次同时投递到两处
- 定时任务：写进 Windows 计划任务，无头跑 `--run-task <名字>`，退出码即结果
- 实时速度 / 日志导出 / 清空状态库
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

## 直接使用（exe）

打包后的 exe 双击即用，免装 Python。仓库里**不含** exe（`.gitignore` 屏蔽 `*.exe`，
二进制不进版本库），需要自己打一次，见下面「打包」一节。

> 判断手里的 exe 是否落后于源码：看它的「修改日期」，比项目里任何一个 `.py` 旧就说明该重打了。

## 从源码运行

```bash
pip install -r requirements.txt
python web_app.py --tk       # 纯 Tk 窗口：不装替身、不起浏览器，日常开发用这个
python web_app.py            # 默认：host_probe 自检选档（C3 或 C4）
python web_app.py --c4       # 强制 Web 档，用系统浏览器打开
python web_app.py --c3       # 强制 Web 档，用 WebView2 窗口壳
python web_app.py --port 8123 --no-browser   # 指定端口 / 不起浏览器
```

显式给了参数就**不参与单实例互斥**，也不顺延端口——探针和并排调试要能同时开好几个。
无头模式下由 Windows 计划任务调用 `--run-task <任务名>`，不弹窗。

> `--tk` 是 `file_transfer.__main__` 那条老入口的等价物（同一个 `FileTransferApp`），
> 但走 `web_app.py` 这个统一入口，省得两处入口各自演化。
> 冻结在 2026-10-17 的纯 Tk 老代码留在分支 `tk-only`（标签 `v0.9-tk`），**只作存档、不再维护**。

## 开发约定：改一处还是改三处

| 你改的东西 | 处数 | 动哪里 |
|---|---|---|
| 传输逻辑 / 参数 / 状态 | 1 | `transfer_core` / `config` / `state_db` |
| 装配逻辑（控件怎么连、点一下干什么） | 1 | `file_transfer` / `transfer_form`（三档共用） |
| 纯外观（颜色 / 间距 / 字号） | 2 | ttkbootstrap 主题 ↔ `web/app.css` |
| **新增一个控件或设置项** | **3** | ①Tk 装配 ②`web_host`/`web_kit` 补替身 ③`web/` 三件套 |
| 新增一个对话框 | 2 | `ui_dialogs`（Tk）+ `web_app._dialog` |

**铁律：新增控件时三处必须在同一个 commit 里改完。** 否则会出现「Tk 有、Web 没有」的半成品。
先在 `--tk` 里看效果（启动快），再补 web 侧；替身缺实现会以 `NotImplementedError` 当场报错，
不会拖到发布才暴露。

## 依赖

见 [`requirements.txt`](requirements.txt)。要点：

- 运行必需 `ttkbootstrap` + `Pillow`（界面控件靠 Pillow 现画）+ `pywebview`（C3 档）
- `pyinstaller` 只在打包时用
- 其余全是标准库（tkinter / sqlite3 / ftplib / threading）

## 主要模块

| 文件 | 职责 |
|---|---|
| `web_app.py` | **打包入口**。三档壳：`--tk` 真窗口 / C3 / C4，外加 HTTP 服务与桥 |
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
| `sync_core.py` | 同步引擎：本地/FTP 端点、扫描、计划、执行、版本目录、基线、任务锁 |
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

## 文档与归档

- `README_FINAL.md` — 使用者说明（版本历史、界面变化、打包步骤）
- `PROJECT_STATE.md` — 开发者文档（设计决策、失败过的方案、契约）
- `SUMMARY.md` — 早期阶段小结
- 旧版 exe 不进仓库，单独归档保存

## 版本

git tag 从 `v1.0.0` 起打，起始于 2026-11-03 这批修复。

## 许可

[MIT](LICENSE) © 2026 xfzxx
