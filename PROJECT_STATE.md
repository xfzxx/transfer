# PROJECT_STATE — 项目状态快照

> **上下文压缩后第一件事就是读这个文件。**
> 对任何设计决策不确定时，以本文件为准，不要凭印象重做。
> 维护约定：每完成一个阶段就更新本文件（阶段小节 + 已知边界 + 下一步）。
>
> **归档判断标准（2026-09-20 裁定 —— 它先于"归档放哪个目录"）**：
> 遇到「要不要归档」，**三条全满足才归档**：
>   ① **未来可能被追问**（"以防万一"不算 —— 那是个理由的形状，不是理由）
>   ② **无法从现有代码 / 文档重建**
>   ③ **对象本身有非零价值**
> **任一条不满足 ⇒ 不归档，该删就删。**
> * 归档根：`D:\dcm_test\_archive\`（`README.md` 里写着这三条）。
> * 守卫：运行时 `_checks\_archive_guard.py` 的 `safe_rmtree()` +
>   静态 `_checks\check_archive_guard.py`（在常驻回归里）。
> * **来历**：2026-09-20 把 16 份「要清空的测试数据」归档进了 `_checks\_artifacts\`，
>   下一轮 `run_all.py` 开跑第一件事就把整个 `_artifacts\` 清空 —— 归档当场没了。
>   事后裁定：**损失为零**（那 16 份逐条都是测试数据）；**真正的错误是归档动作本身**
>   —— 归档"要清空的测试数据"，等于把垃圾装裱起来。
>   所以这三条比"改哪个目录"更根本。全过程见 `_checks\_nightly\42_step_sandbox_guard.md`。

最后更新：**2026-10-15（乙重构收官：7 步全落，5 个模块 → 12 个模块 / 8 层）**
* ⚠️ **本文正文 §1~§7.19 写于"乙"开工之前**（2026-09-19 ~ 09-21），那时全项目 **5 个模块、
  `file_transfer.py` 7529 行**。**现状视图只看新增的 §0**，往下读到"5 个模块 / 7500 行 /
  单文件上帝对象"一律是**历史快照**。
* **7 步全落**：第 0 步（回滚协议 + 比较工具 + 行为基线，2026-09-30）→ 第 1 步 `ui_channel`
  → 第 2 步 `transfer_core` → 第 3 步 `ftp_transfer` → 第 4 步 `maintenance_worker`
  → 第 5a 步 `transfer_form` / 第 5b 步 `sched_tab` → **第 6 步 `app_bootstrapper`（2026-10-15 收官）**。
* **每步都落了一个可独立恢复的存档点**：`D:\AI\apps\workbuddy-data\_backups\decouple\step0-before … step6`。
* 逐步骤完整记录：`_checks\_nightly\56 / 57 / 60 / 65 / 74＋77·78 / 85 / 87 / 90 / 96`；
  总览与遗留待办：`_checks\_nightly\00_STATUS.md` 的「**乙重构收官总结**」节。

前一次：**2026-09-21（第十二轮：P1 判重记录内存预取 —— 先量后拍 → 达标 → 落码）**
* **四条裁定同日落地**：① P1 同意方案但**必须先量**（门槛写死：内存 < 200 MB 且墙钟改善 > 50%）
  ② **B-③ 降频不做** ③ **`FLOOR_RATIO_MAX` 保留两条** ④ **`run_all` 打印条目数（做）**。
* **测量**（`_checks\_probe_p1_prefetch.py`，20 万行合成库落在 `D:\dcm_test\p1_prefetch\`）：
  口径改了**三次**（每次都是"我不信这个数"）—— 第 1 版 361.9 MB（tracemalloc 与进程口径
  **混在一轮**里量）、第 2 版 269.4 MB（夹具把"本次扫描的量"预建成 205k 的表，**白送 75 MB**）、
  第 3 版**起界面**才算真实形态。
* **判定用的数**：**进程峰值 186.5 MB < 200 MB**（7c 真实形态：界面 51.2 → +路径表 75.0 →
  +dict 166.2 → +`occupied`/`handed_out` 182.5）；**墙钟 17.92 s → 0.97 s = 改善 94.6%**
  （另两轮 95.1% / 96.5%）⇒ **两条都 PASS ⇒ 达标、落码**。dict 常驻 84.83 MB（**445 B/行**）。
* **落码**（3 个生产文件）：`config.SKIP_STATE_FIELDS` + `SKIP_STATE_IDX`（六字段**唯一来源**）；
  `state_db.load_skip_states(src_root)`（列名**由常量派生**）；`file_transfer` 的
  `_state_getter` / `_skip_states_begin` / `_skip_states_release` + `_should_skip` 改从快照取数
  （**六条闸门一个字未改**）+ 三处接线（建在派发前 / 与 `_date_layer_finish` 同一道终态闸 /
  重传路径显式清空）。见 `_checks\_nightly\49_p1_prefetch.md`。
* **验收 34/34 PASS**（`_checks\_verify_p1_prefetch.py`，五组）：字段同源（含**四段**合成源码
  正反对照）/ 等价性与跳过率（20 万条逐条比、0 处不同）/ 安全方向（预取抛错退回逐文件、
  别的源快照一条不误跳）/ 生命周期 / **端到端真跑三趟**（首趟全传 → 二趟全跳过 →
  **关掉预取的对照趟跳过数相同**）。已进常驻回归 ⇒ `SUITES` 23 → **24**、总条目 28 → **29**。
* ⚠️ **回归这一轮没跑到底，如实记**：`run_all.py` 开跑要先清空 `_checks\_artifacts\`
  （**9.85 万个文件**的历轮残留），被**宿主的批量删除保护**挡下（阈值 50 个/轮）。
  已跑到的 **17 条全 PASS**（py_compile 5 + 静态 8 + stage1/2a/2b/2c/2d +
  `_verify_headless` / `_probe_headless_modal_doors` / `_probe_pct_split` / `_verify_date_layer`）；
  其余被**同一个保护**挡下（**不是判据红**，是"要删的东西太多、需要人确认"）。
* ⚠️ **本次没重打包 exe**（P0-1 那份包还在）—— 说一声就打。

前一次：**2026-09-21（第十一轮：P0-1 日期分层增量四步全落）** —— 回归 28/28 PASS、
重打包 exe、exe 侧签名验收全绿；顺带撞出并修掉 `_purge_state_db` 确认框里一个**逗号**
导致的 `TypeError`（「清空状态库」按钮从阶段二起就是死的）。见 `_checks\_nightly\48_step_date_layer.md`。
（**注**：§7.10 及以后的正文小节**还没回填** P0-1 与 P1 这两轮 —— 目前只有 `_nightly` 里的详细记录。）

前一次：**2026-09-20（第九轮：逐项裁定第 1 步 —— §三 B+C 落地）**
* **§三 B+C 已落代码 + 已重打包 exe**（这是本次**唯一的**生产代码改动）：
  注册完任务后**再补一趟** `<StartWhenAvailable>true</StartWhenAvailable>`
  （`schtasks` 命令行没有这个开关，只能「读回系统 XML → 改一个元素 → `/Create /XML`」）。
  Tab3 说明加一行把两条系统默认值讲给用户看（C）。**`DisallowStartIfOnBatteries` 没动**（用户只裁 B）。
* **实机验收通过**：`_checks\_verify_sched_settings.py`，用**生产函数本身**在真机建/删一条
  中文名临时任务，15 条断言全 PASS，改前 8 个 `<Settings>` 元素改后一个没丢，无残留。
  ⇒ 简报 `_checks\_nightly\47_step_sched_settings.md`。
* **exe**：改前那份存档为 `旧版备份\文件传输工具_20260920_§三B前.exe`（逐位一致），
  新包 20,863,891 字节 `08BAFB2E…`，mtime 17:19:34（晚于 `file_transfer.py`）；
  `_verify_exe_d1.py` 全绿（5 条新签名命中，改前 exe 一对都搜不到）。
* **全量回归**：`_verify_schedule_tab.py` 被这次改动打红（3 条），根因**在测试侧**——
  替身对所有调用一律回「成功创建计划任务」，没有把真实系统的答复演出来；
  已改成**有状态、且答复像真的**替身，并把 `len(CALLS)==1` 这条形状断言换成**更强的四枪断言**
  （不是放宽）。现在 **96 PASS / 0 FAIL** + 两条新阳性对照。

前一次：**2026-09-20（第八轮：G4 裁定落地 + 两份增量方案 + DAILY 实机验证）**
* **G4 断言已放宽**（`== 1` → `< 2`，用户裁定）：判别力不变（修复版恒 `n_dst==2`，G1 钉着；
  变异体恒 `<2`，两者不相交），`auto_test_stage3.py` 单跑绿。
* **两份增量方案已落盘** ⇒ `_checks\_nightly\45_plan_incremental.md`
  （P0-1 日期分层增量 **待拍板 A-①~④**，未落代码；P1 建议**不做真增量、
  改做内存预取**，理由与实测数字见 §B.0）。
* **DAILY 实机验证通过**（第 15 项那个洞补上了）⇒ `_checks\_nightly\46_step_daily_selftest.md`：
  三次运行，**前两次都是自写脚本的缺陷**（第 1 次 `/TR` 注册成生产 argv ⇒ 自删/沙箱
  一步没跑到、判据还给了假绿；第 2 次 `UnboundLocalError` 崩在注册之后 ⇒ 留下孤儿任务）。
  第 3 次六条断言全 True，用户真实数据逐位未动。
  **顺带一条新发现（待拍板）**：见「仍未裁定」第 6 条。
* **本批 0 行生产代码改动，不重打包 exe**（exe 14:49:23 比 5 个生产模块都新）。

前一次：**2026-09-20**（归档守卫落盘：`D:\dcm_test\_archive\` + 运行时闸 + 静态判据
进常驻回归 ⇒ `SUITES` 21 → **22**、总条目 26 → **27**；`run_all` 的两处删除改走
`safe_rmtree`，并删掉 `import shutil` 让"写回裸调用"变成一个看得见的动作。
**全量回归 27 条 → 26 PASS / 1 FAIL**，唯一红灯是 `auto_test_stage3.py` 的 **G4 阳性对照**
（间歇性 flake，见「仍未裁定」第 5 条）。
**完整功能核查已落盘 ⇒ `_checks\_nightly\44_功能核查表.md`**：
**日期分层增量 = 没做；无分层增量 = 只有"全量遍历 + 文件级状态库判重"**
（`file_transfer.py` 四处 `os.walk` 全是 `for dirpath, _, filenames in …`，`dirs` 槽被丢掉
⇒ 结构上就没有裁剪目录的抓手；状态库无任何扫描游标列）。
**本批无生产代码改动，故不重打包 exe。**）
前一次：**2026-09-19 夜**（**功能 A/B/C1/C2 + D-1 + 共享文件夹模式 + 阶段四无头定时任务
已全部落盘并验收；全量回归 20/20 PASS + 产物污染 PASS；exe 已重打包**）。

* **当前形态**：`--run-task <名>` 无头定时传输（真 Tk 窗口 + `withdraw()`，路线 B）＋ **Tab3「定时任务」**。
  见 **§7.18**（阶段四）/ `_checks\_nightly\30_phase4_close.md`。
* **阶段三**：源类型菜单加 `share`，**底层走本地那条分支**。见 **§7.17**。
* **状态库 schema = v3**（`files` 主键 = `src_path`）。见 **§7.16**。
* **⚠️ 仍未裁定（等用户拍板，我没有替你拍）**：
  1. **扫描缓存** —— 按字面做会**静默漏传**，**持异议、一行代码没写** →
     `_checks\_nightly\23_STOP_scan_cache.md`；**实测数字**见 `26_M4_scan_cost.md`
     （结论：方案 B 收益上限仅 1.0%，应否掉；而**同一个判据不改、只把状态库取数换成每线程复用连接就能省 92%**）。
  2. **§7.17.7 那条既有日志缺陷**（多源里第一个源被跳过时日志从不清）—— **已在多源日志那一刀里修掉**，
     见 `_checks\_nightly\25_step_multi_source_log.md`。
  3. ~~**`run_all` 会挪走 `~\.ftp_transfer_state.db`**（`fresh_db()`）~~ —— **已修（2026-09-20）**：
     `run_all.py` 的循环改走 `env=_sandbox_env()`，家目录**整进程改道**到 `_artifacts\_run_all_home`
     ⇒ "根本走不到真家目录"是第一道；`fresh_db()` 的挪库守卫是第二道。见 **§7.18.8.5** /
     `_checks\_nightly\42_step_sandbox_guard.md` §二。
  4. ~~**`run_all.py` docstring 里的"条目数"是写死的，已经四次对不上了**~~ ——
     **已裁定并落地（2026-09-21，裁定四）**：**打印出来**。
     `run_all.py` 开跑第一行打 `条目数: SUITES 24 + py_compile 5 = 29`
     （`len(SUITES) + len(COMPILE_TARGETS)` 现算），docstring 里那段"五次对不上"的
     数字**删掉了**（留着它就是在留一个必然过时的数字）。见 `49_p1_prefetch.md` §二。
     核实：这一行现在**自己**证明了自己 —— 本轮往 `SUITES` 加了一条（28 → 29），
     数字跟着变，**没有人手改任何一行**。
  5. ~~**`auto_test_stage3.py` G4 阳性对照的断言过窄**~~ —— **已裁定并落地（2026-09-20）**：
     用户同意把断言从 `== 1` 放宽到 `< 2`。理由：**判别力不变**（修复版恒为 `n_dst==2`，
     由 G1 钉着；变异体恒为 `<2`，两者从不相交），但不再被"第三种伤害形态"误伤。
     四次观测见到了**全部三种形态**：形态一（静默覆盖，completed=2）、形态二（抢 `.part`，
     completed=1）、形态三（两个都失败，completed=0）。见 `43_step_archive_guard.md` §六.1。
  6. **计划任务的两条系统默认值会咬到「每天凌晨 2 点」这个真实场景**（2026-09-20 新发现）——
     真机注册读回的 XML 里 `<Settings>` 段**全是系统默认**，生产代码一条都没覆盖
     （`config.schtasks_create_args` 只拼 `/F /SC DAILY /ST HH:MM`，`config.py:1205-1209`）。
     **两条各拍一半：**
     * ~~无 `<StartWhenAvailable>` ⇒ 错过就是错过，不补跑~~ —— **已裁定并落地（2026-09-20）**：
       用户选 **B + C**（B = 注册后补 `<StartWhenAvailable>true</StartWhenAvailable>`；
       C = Tab3 加一行文案说明限制；**不做 A**，全套改怕引副作用）。
       落点 `config.SCHEDULE_EXTRA_SETTINGS` / `schtasks_patch_schedule_xml` /
       `schtasks_create_xml_args` + `file_transfer._sched_ensure_settings`，已重打包 exe。
       见 `_checks\_nightly\47_step_sched_settings.md`。
     * **`<DisallowStartIfOnBatteries>true</DisallowStartIfOnBatteries>` ⇒ 电池上不启动
       —— 这条仍未裁定。** 用户明确只做 B，没顺手加它
       （`config.py` 里 `SCHEDULE_EXTRA_SETTINGS` 旁边写了「不要顺手加」的警示）。
     改它 = 改生产 argv = 设计变更（还可能牵动"只在登录时运行"那条前提），
     原四个选项（A 全套 / B 只加补跑 / C 只写文档 / D 先问场景）
     见 `_checks\_nightly\46_step_daily_selftest.md` §五。
     ⚠️ **已知边界（2026-09-20 裁定二，不是待办、是要告诉用户的话）：**
     **本次改动只让「新注册 / 重新保存」的任务带上补跑。已经配好的那些老任务，
     在 Tab3 点一次「保存」或「全部重新注册」之前，系统里仍然没有
     `<StartWhenAvailable>` —— 它们照旧"错过就是错过"。**
     这不是缺陷，是"改注册方式只影响改完之后写进去的那一份"的必然结果；
     要消掉它只能靠用户手动重存一次，没有别的路（程序不会自己去动已有任务）。
     已写进用户文档：`README_FINAL.md` 四、常见问题 **Q7**。

  7. ~~**`FLOOR_RATIO_MAX` 要不要退役**~~ —— **已裁定（2026-09-21，裁定三）：保留两条**。
     理由（用户原文）：冗余判据成本几乎为零；冗余的好处是"一条写歪另一条兜住"；
     "还没穷举所有突变体"就不能退；**看不到互补不等于没有互补**。
     留档：`45_plan_incremental.md` §B.3 那条"部分冗余"的实测事实仍在，但结论是**不退**。
  8. ~~**B-③：`_read_conn_alive` 的探测要不要降频**~~ —— **已裁定（2026-09-21，裁定二）：不做**。
     理由（用户原文）：4.9 µs 与 P1 的 100 MB 内存代价相比是小头；降频引入"检测窗口变宽"
     的新风险；若 P1 落地，降频收益会被预取吃掉。**等 P1 落地后看效果再回头决定。**
     ⇒ 现在 P1 已落地（`49_p1_prefetch.md`），这条可以回头议了，但**本轮没动**。
     ⚠️ 它动的是**安全设计**（库被换掉必须发现），不是性能 —— 要动得单独拍板。

* **历史**：D-1 方案见 §7.9.6 / 落地记录 §7.9.7~§7.12；C1 见 §7.7（窗口 640 → **660**，上限 680）；
  C2 见 §7.8。

---

## 0. 当前架构速查（**乙重构收官 · 2026-10-15**）—— 先读这一节，再往下

> **为什么要加这一节**：正文 §1~§7.19 写于 2026-09-19 ~ 09-21（"乙"开工之前），
> 那时全项目 **5 个模块、`file_transfer.py` 7529 行**。
> 2026-09-30 ~ 10-15 的「**乙：真解耦**」把上帝对象拆成 **12 个生产模块 / 8 层依赖**。
> ⇒ **§0 是唯一的现状视图**；往下读到的任何"5 个模块 / 7500 行 / 单文件上帝对象"
> 都是**历史快照**，不是现状。
> 逐步骤的完整记录在 `_checks\_nightly\56 / 57 / 60 / 65 / 74＋77·78 / 85 / 87 / 90 / 96`。

### 0.1 生产模块与行数（**12 个**，`wc -l` 实测 2026-10-15）

| 层 | 模块 | 行数 | 职责一句话 |
|---|---|---|---|
| **-1**（基座） | `config.py` | 1706 | 常量 / 纯工具 / 五档退出码 / schtasks argv —— **被每一层 import** |
| **L0** | `state_db.py` | 1158 | 状态库（任务锁 / 心跳 / 续传记录 / 目录缓存 / 覆盖审计 / 维护） |
| **L0** | `ftp_client.py` | 891 | FTP 客户端（看门狗 / 连接池 / 断线重放 / 目录缓存） |
| **L0** | `ui_dialogs.py` | 606 | FTP 设置对话框等（**一个字节没改过，但换肤后看起来变了**） |
| **L1** | `ui_channel.py` | 931 | UI 消息泵 / 进度 / 速度与剩余时间 / 日志与导出 |
| **L2** | `transfer_core.py` | 2349 | 传输**内核**：逐源编排 / 判重 / 落盘 / 重传 / 统计 / 终态 / db 写线程 |
| **L3** | `ftp_transfer.py` | 1014 | FTP worker / 生产者 / 池编排 / 远端路径解析 |
| **L4** | `maintenance_worker.py` | 342 | 后台三件套：`.part` 回收 / 库维护 / 状态库清理 |
| **L5** | `transfer_form.py` | 1157 | 传输页与设置页构建 / 源列表 / 路径浏览 / FTP 配置档（37 个 property 代理） |
| **L6** | `sched_tab.py` | 907 | 定时任务页 / 注册与回查 / schtasks 命令行 |
| **L7** | `app_bootstrapper.py` | 1582 | **装配器**：装配序列 / UI 骨架 / 无头族 / UX 状态 / 关闭 |
| **L8**（宿主） | `file_transfer.py` | 1246 | **只剩**：`__main__` 入口 / `_launch_argv_prefix` / 若干模块级常量 / `FileTransferApp` 委托壳 |

合计 **13,889 行**（12 个模块）。另有 `文件传输工具.spec`（打包用）与 `*.py.bak_*`（拆分前的旧件，非生产）。

> **【同步 · 2026-12-25】新增 3 个模块（一期）**：
> `sync_rules.py`（L0，纯规则）、`sync_core.py`（L2，引擎：端点/扫描/计划/执行/版本/基线/锁）、
> `sync_tab.py`（L6，第四页「同步」Tk 界面 + 后台线程调度）。
> `config.py` 加同步任务 JSON 与 `sync_state` 表（`DB_SCHEMA_VERSION` 3→4）；
> `state_db.py` 加 v3→v4 迁移、基线读写、`heartbeat_short` / `finish_task_short`；
> `ftp_client.py` 的连接池开始透传 `tls_mode/allow_selfsigned`（修既有池路径 FTPS 退化明文）；
> `web_app.py` 加 `sync` 快照、`/api/sync/plan`、5 个同步语义动作；`web/` 加同步页与两个模态框。
> 设计与实施记录：`docs/sync-design.md`（§13 是偏差与验证结果）。
>
> **【同步二期 · 2026-12-25】已落码**：双向同步（冲突人工选择：左→右/右→左/保留两份/跳过；
> 删除传播受 `allow_delete` 门控）、自定义规则（五桶六动作）、高级过滤（include/exclude 通配符、
> 大小 KB/年龄天上下限）、SFTP 端点（`paramiko==5.1.0`，密码认证，懒导入）。记录见 `docs/sync-design.md §14`。
> 重命名检测（大小+mtime+内容哈希版）也已落码；**未做**：真实 SFTP/FTPS 服务器现场验证、
> FTP/SFTP 并发（`threads` 仍只对本地↔本地复制生效）、file id 级重命名检测。
>
> **【同步三期 · 2026-12-25 · v2.7.0】已落码**：命名同步任务（新建/另存为/切换/删除）、
> `sync_cli.py`（`--run-sync <任务名>` 无头命令行，退出码 0/1/2/3/4）、同步页「加入定时任务」
> （`kind=sync` 的定时任务记录，schtasks 用 `--run-sync`）、实时监控（`sync_realtime.py` + watchdog，
> 只管左端本地目录，防抖 2s）、FTP/SFTP 复制并发（端点改线程本地连接）。**仍未做**：空目录删除、
> 真实 FTP/FTPS/SFTP 服务器验证、版本目录自动清理、file id 级重命名检测。
>
> **【同步收尾 · 2026-12-25 · v2.7.1】已落码**：空目录删除（镜像/双向右端）、
> 版本目录保留期（`version_keep_days`，默认 30 天，0=不清理）、同步页 FTP/SFTP 远程目录浏览、
> file id 级重命名检测（`sync_state` 加 `l_file_id/r_file_id`，DB_SCHEMA_VERSION 4→5）。
> 仍未做：真实 FTP/FTPS/SFTP 服务器现场验证。
>
> **【同步界面 · 2026-12-25 · v2.7.2】Web 档深度改版**：FreeFileSync 式目录对卡片（交换左右、编辑、删除）、
> 主操作条与大进度条、目录树结果表（折叠、文件夹汇总）、分类徽章/只看差异、搜索、列排序、动作颜色图标、
> 底部汇总、运行中逐项状态、可折叠日志；设置收进三页签对话框；任务管理模态框（切换/重命名/删除）。
> 新增语义 `sync_swap_pair`、`sync_job_rename`。**Tk 档未改**（用户选 Web 先改）；拖入文件夹不可行（浏览器安全限制）。
>
> **【同步界面 · 2026-12-25 · v2.7.3】Tk 对齐**：目录对卡片（Canvas，交换左右/编辑/删除）、
> 任务管理对话框、Listbox 目录树（可折叠/展开、文件夹汇总）、默认只看差异、搜索、排序下拉、
> 动作颜色/图标、行级状态、进度条按字节。Tk 仍是 Listbox 文本行（无真列/表头排序）。
>
> **【扫描提速 · 2026-12-25 · v2.7.4】**：FTP/SFTP 目录并行扫描（`threads` 生效、最多 4 连接）、
> FTP 记住 MLSD 不支持（每连接只试一次）、本地未改文件复用基线 file id（新增/改动才 os.stat）、
> 本地文件不再逐个做 junction 检查（只查目录）。修了 FTP 上传到新嵌套目录 pre-check 误报。
> 合成基准 6000 文件：本地纯扫描 0.43s→0.06s，build_plan 1.23s→0.79s。
>
> **【计划原生提速 · 2026-12-25 · v2.7.5】**：新增 C++/pybind11 `sync_native` 分类热路径
> （`setup_native.py` 编译 .pyd，spec hiddenimports 带上，缺了自动回退）；无过滤时扫描跳过
> `passes_filter`；保留名只看 entry 名；build_plan 不再抢写任务锁（只读检查活跃任务）；
> 「只看差异」下推 API（`hide_equal`）。6000 文件有基线 build_plan 实测 ~0.13～0.17s（v2.7.4 ~0.61s）。
> **复制段原生批处理未做**。
>
> **【原生批量复制 · 2026-12-25 · v2.7.6】**：`sync_native.copy_new_files`（CopyFileExW+MoveFileEx 不覆盖）
> 用于本地↔本地、计划时目标不存在的新文件，C++ 多线程、分块 200；目标已存在/源变了/失败退回通用路径。
> 6000 小文件首次同步：并发2 8.96s→6.53s（1.37x），并发4 →5.45s（1.64x），未达 2～4 倍（copy2 地板 3.83s）。
> **仍未做**：equal 项懒加载、覆盖类复制原生批处理。
>
> **【equal 项懒加载 · 2026-12-25 · v2.7.7】**：`SyncPlan` 拆 `_real_items` + `_equal_rows`，
> `items` 属性按需物化；`recount/summary/total/page(hide_equal)` 不建 equal PlanItem；execute 用
> `real_items`，equal 行直接计 skipped 并写基线。计划耗时无实质再降（0.13～0.17s 量级），
> 收益是内存/对象数与「只看差异」路径。**仍未做**：覆盖类复制原生批处理。
>
> **【Web 状态即时推送 · 2026-12-25 · v2.7.8】**：`WebBridge._state_wakeup` 事件；
> SSE 循环改 `wait(0.3)`，`SyncTab._notify_state()` 在对比/同步状态变化时 set；
> 908 文件演示点击→新计划 0.43s→0.31s。Tk tick 仍 250ms；覆盖类原生复制试做后因更慢（30s vs 25s）已回退。
>
> **【网络盘扫描 · 2026-12-25 · v2.7.9】**：`_is_network_path`（UNC/映射盘）；
> 网络盘侧跳过逐文件 file id 的 os.stat；网络盘本地目录用 `_scan_parallel` 并行列举。
> 本机模拟 `fs_remote=True` 测试通过；无真实 SMB 环境测速。
>
> **【原生扫描器 · 2026-12-26 · v2.7.10】**：`sync_native.scan_local`（FindFirstFileExW + C++ 线程池）
> 接入 `LocalEndpoint.scan`；本地/UNC 都优先走原生，异常回退 Python。本机 6000 文件扫描 ~0.01s。
> 覆盖类原生复制试过更慢已回退；B 的覆盖/版本路径仍为 Python。
>
> **【大计划差异列表 · 2026-12-26 · v2.7.11】**：现场 4,413,538 项/差异 15,757 项。Web/Tk 默认只看差异
> 上限 3000→100,000；`SyncPlan.page` 对全部/相同改为 `_page_merge`/切页懒物化，不建全量 PlanItem；
> 运行中 >3000 行不再每 250ms 重拉。内存/baseline 全量问题仍未解决。
>
> **【equal 行磁盘溢出 · 2026-12-26 · v2.7.12】**：`_EqualRows` 超过 20 万行后写临时 SQLite，
> 分页/执行从磁盘读；`SyncPlan.close` 清理。扫描结果与 baseline 仍是内存 dict（下一阶段）。
>
> **【大计划流式扫描/基线 · 2026-12-26 · v2.7.13】**：原生扫描支持二进制落盘；本地↔本地 >20 万走
> SQLite `l/r` + ATTACH `sync_state` JOIN，逐行分类，不建 scan/baseline dict；重命名只看差异项。
> 6000 强制大路径 build 0.81s / repeat 0.45s；无 4.4M 真实环境测试。大路径分类仍是 Python。
>
> **【大路径 C++ 分类 + baseline 批量 · 2026-12-26 · v2.7.14】**：5000 行 chunk 调 C++ classify；
> `upsert_sync_equal_rows` 以紧凑 tuple + executemany 批量写 equal 基线（不跳过）；`apply_sync_state_ops`
> 也改 executemany。6000 强制大路径 build 0.69s；278 tests。
>
> **【4.4M 合成压测 · 2026-12-26 · v2.7.15】**：Unicode casefold；CSV 用 iter_rows 流式；
> 合成 4.4M 全 equal 分类 310.30s（20 万 12.56s / 100 万 86.31s）；4.4M baseline 批量写 67.88s。
> 非真实文件/网络扫描；278 tests。
>
> **【4.4M 再压 · 2026-12-26 · v2.7.16】**：mmap 扫描读取；l/r WITHOUT ROWID；FULL OUTER JOIN；
> JOIN 大小写冲突；20000 批量。4.4M 合成分类 310.30s→116.70s；baseline 67.88→64.99s；278 tests。
>
> **【raw chunk 分类 · 2026-12-26 · v2.7.17】**：大路径 equal 行不再建 Entry；C++ 直接吃 raw rows。
> 4.4M 合成分类 116.70→105.37s；1M 35.11→23.89s；200k 8.88→4.54s。FFS 基准仍未取得。
>
> **【baseline tuple 化 · 2026-12-26 · v2.7.18】**：大路径 equal 行不再建 baseline dict；
> C++ 数组直接读 tuple，只有差异/错误/content 等才建 dict。20 万已有基线 9.67s；278 tests。
>
> **【空 baseline 裁列 · 2026-12-26 · v2.7.19】**：按 pair 查是否有 baseline；没有则不选 12 个
> baseline 列。基准波动大（4.4M 105～168s）；FFS 基准仍未取得。
>
> **【FFS 14.14 同机基准 · 2026-12-26 · v2.7.20】**：用户授权安装到默认 C:；300k 文件（150k 两侧）
> FFS 1.52～1.65s，本工具 2.75～4.5s → 慢约 1.7～3x；目标未达成。
>
> **【内存 SQLite · 2026-12-26 · v2.7.21】**：≤50 万文件大路径用内存 SQLite；300k 本工具 2.75～2.89s，
> FFS 1.52～1.65s，仍慢 1.7～1.9x。
>
> **【60 万以内内存路径 · 2026-12-26 · v2.7.22】**：C++ scan_local collect_limit 自动选择内存/二进制；
> 60 万以内走内存列表 + _build_pair_items；300k 2.58～2.78s，仍慢于 FFS 1.52～1.65s。
>
> **【内存 raw 分类 · 2026-12-26 · v2.7.23】**：无 baseline 的 20～60 万走 raw 内存分类（equal 不建 Entry）；
> 300k 1.81～1.87s，仍慢于 FFS 1.52～1.65s。
>
> **【raw 去重复查找 · 2026-12-26 · v2.7.24】**：chunk 保存 (rel,l,r)，分类循环不再二次 dict.get。
> 300k 本工具 1.11～1.20s，FFS 1.52～1.86s → 该场景已快约 20%～35%。4.4M 仍未达标。
>
> **【600 万内存 raw · 2026-12-26 · v2.7.25】**：无 baseline 的 raw 内存阈值扩到 600 万；
> 有 baseline >60 万仍走 SQLite（has_sync_state 快速判断）。4.4M 无 baseline 走内存但未实测。
>
> **【4.4M raw 再压 · 2026-12-26 · v2.7.26】**：equal 行内存阈值 250 万；raw 行不再预建 side 元组。
> 4.4M 合成（不含扫描）42.31→14.69s；1M 8.20→3.01s；278 tests。
>
> **【小写文件名跳 casefold · 2026-12-26 · v2.7.27】**：无 baseline raw 路径两侧文件名全小写时
> 跳过 casefold 映射；4.4M 合成 14.69→13.39s；1M 3.01→2.83s。
>
> **【4.4M 真实 SMB 实测 · 2026-12-26 · v2.7.28】**：4.4M 真实文件，回环 UNC/SMB：
> FFS 190.15s；本工具无 baseline plan+execute 55.91s（3.4x），已有 baseline plan 95.70s（2x）。
> 修复有 baseline >60 万时扫描收集上限/大路径空二进制 bug。278 tests。
>
> **【原生扫描释放 GIL · 2026-12-26 · v2.7.29】**：scan_local/copy_new_files 线程池等待期间
> `py::gil_scoped_release`；修复 Z: 网络盘扫描时 Tk/Web 窗口“未响应”。验证主线程 tick 最大间隔 0.064s。
>
> **【分类阶段进度 · 2026-12-26 · v2.7.30】**：大路径 SQLite l/r 加载后进入 classify；旧 UI 只识别 scan，
> 所以停在右端最终计数。现在 classify 阶段显示“正在生成计划 x/y”并更新百分比。
>
> **【900 万测试构建 · 2026-12-26 · v2.7.31】**：raw 阈值 1200 万、equal 内存 500 万；8.8M 合成分类 28.87s。
> 仅无 baseline/time_size/size；有 baseline 与 custom/content 仍慢，目标未完成。
>
> **【baseline raw · 2026-12-26 · v2.7.32】**：time_size/size + backup/mirror/update/two-way 有 baseline
> 也走 raw 内存分类；4.4M UNC baseline 88.56s（FFS 190.15s）；custom/content 仍未覆盖。
>
> **【原生扫描进度 · 2026-12-26 · v2.7.33】**：C++ scan_status + Python 0.2s 轮询，扫描中实时更新文件数/字节；
> 扫描 worker threads*2（上限 8）。复制路径未改。
>
> **【所有模式 raw · 2026-12-26 · v2.7.34】**：raw_ok 放开到 content/custom；content equal 行修复；
> 仍 ≤1200 万、content/custom Python 分支慢、同步未改。
>
> **【复制 worker · 2026-12-26 · v2.7.35】**：本地新文件原生复制 worker threads*2（上限 8）；覆盖/删除/版本未改。
>
> **【无上限流式重构 · 2026-12-26 · v2.7.36（内部验证版）】**：本地/UNC 对比改为原生扫描→外部排序→
> SQLite baseline 顺序流三路归并→紧凑计划文件；五种模式与 content/size 共用，删除本地路径固定阈值。
> 4.4M 真实 UNC：无 baseline 16.21s、有 baseline 19.79s（v2.7.35 为 16.88s / 82.23s）；
> 9.2M 合成扫描记录：无 baseline 合并 16.7～18.6s，有 baseline 23.1～28.3s，首次写 4.6M 行 baseline 40.9s。
> 执行端新增/覆盖/删除批处理，backup 右端较新改为保留右端并另存 `原名_YYYYMMDD.扩展名` 日期副本；
> Tk/Web 显示 scan/sort/classify/baseline/run 真实进度并可取消。**未做 9.2M 真实文件扫描与用户现场验收；
> diff 列表仍为 Python 内存对象；FTP/SFTP 未批处理。不可当作完成版。**
> 已构建 v2.7.36 exe / 完整安装包 / 轻量版到 `delivery\文件传输工具-v2.7.36\`（未安装、未现场验收）。
>
> **【现场反馈修复 · 2026-12-27 · v2.7.37（未现场验收）】**：现场 v2.7.36 报 4.745M 项对比 92.754s、
> 345,758 项复制时进度显示“3690/345758、复制 0、0%”。修复：原生批处理实时上报
> copied/bytes/deleted/versioned，不再等 5000 项批次回填；同步 baseline 事务从 200 条/批
> 提到 5000 条/批（100k 新增 84.65s→51.42s），默认复制 worker 4→8；尝试提高扫描并发在
> 回环 UNC 4.4M 上退化到 104s，已回退。10k 新增 5.67s、覆盖+版本 9.55s、删除 3.50s。
> **仍不能宣称达标：现场 168GB 复制与右端 92.75s 查询未解决/未复测。**
> 已构建 v2.7.37 exe / 安装包到 `delivery\文件传输工具-v2.7.37\`（未安装、未现场验收）。
>
> **【运行日志 + 停止续跑 · 2026-12-27 · v2.7.38（未现场验收）】**：每次对比/同步写独立日志
> `sync-<任务>-<时间>-<compare|run>.log`，每秒记录阶段/计数/字节/速度，结束写总耗时与 MB/s；
> 启动时按 14 天 / 80 文件 / 20MB 自动清理；CLI 固定日志超过 2MB 自动归档。停止后保留同一 plan，
> 已完成项跳过、失败项重试、已写 equal baseline 不重写，覆盖已版本化未复制的项续跑时当新增复制。
> 本机 10k 项实测：停止时 done=1277 / pending=8723，续跑复制 8723，最终 10000 文件且 done。
> `pytest -q` 284 passed / 1 skipped。**仍未用户现场验收。**
> 已构建 v2.7.38 exe / 安装包到 `delivery\文件传输工具-v2.7.38\`（未安装、未现场验收）。
>
> **【现场日志分析 · 2026-12-27 · v2.7.39（未现场验收）】**：现场 v2.7.38 对比 96.884s，其中
> 合并后 Python 计划收尾 32.8s；差异读取改 mmap 后 426 万条全差异读取 79.84s
> （339,594 条约 6.4s）。同步 run 日志 9,368 项/5,109.7MB/240.9s，平均 21.2 MB/s、39 文件/s，
> 168GB 外推约 2.2 小时；网络盘 Copy worker 从 8 提到 24（回环 SMB 512KB 测试 81→97 MB/s）。
> **仍慢，须现场重测；21.2MB/s 是否接近链路/服务端上限未知。**
> 已构建 v2.7.39 exe / 安装包到 `delivery\文件传输工具-v2.7.39\`（未安装、未现场验收）。
>
> **【并行扫描/排序 · 2026-12-27 · v2.7.40（未现场验收）】**：混合本地/UNC 才并行扫描，
> 两侧 UNC 串行（并行曾从 18s 退化到 131s）；左右外部排序并行（独立进度槽）。
> 4.4M 实际 UNC 无 baseline 计划 17.75s→10.99s，混合拓扑 17.82s→10.64s；
> 无 baseline 差异候选时不逐项 os.stat 取 file ID。复制端沿用 24 worker。
> **现场对比/同步仍需用户最终测试，不能宣称达标。**
> 已构建 v2.7.40 exe / 安装包到 `delivery\文件传输工具-v2.7.40\`（未安装、未现场验收）。
>
> **【首屏空白 + Z: 跨卷判定 · 2026-12-27 · v2.7.41（未现场验收）】**：现场 v2.7.40 对比
> 61.788s（原 96.884s），合并后收尾 5.9s（原 32.8s）；但右端扫描仍串行、同步 19.2MB/s，
> 说明 Z: 未被 GetDriveType 判为 remote。改为不同盘符也算跨卷：并行扫描/复制 24 worker 生效；
> 日志打印 `复制并发：N`。Web 计划列表从“100 次×1000 行全部拉完才显示”改为首块 5000 行立即显示、
> 每 5000 行增量刷新，后端单页上限 5000。**现场首屏时间与同步吞吐仍待最终验证。**
> 已构建 v2.7.41 exe / 安装包到 `delivery\文件传输工具-v2.7.41\`（未安装、未现场验收）。
>
> **【复制并发自动探测 · 2026-12-27 · v2.7.42（未现场验收）】**：同步前按真实链路抽最多
> 32 文件/16MB，先预热源缓存，再测 8/16/24/32 worker（本地 4/8/16）吞吐，选最快档并写日志；
> 探测目录用保留前缀、逐文件/逐空目录清理，不进计划/基线。回环 SMB 2000×512KB：
> 8=114.4、16=82.2、24=140.4、32=93.1 MB/s，自动选 24，整批 13.52s。
> SMB Multichannel/压缩仍由系统透明生效，软件不替服务器改配置；Robocopy/rclone 本机对照更慢，不采用。
> 已构建 v2.7.42 exe / 安装包到 `delivery\文件传输工具-v2.7.42\`（未安装、未现场验收）。
>
> **【界面卡顿修复 · 2026-12-27 · v2.7.43（未现场验收）】**：现场 v2.7.41 对比 60.784s，
> 24 worker 同步 20.7MB/s（24 worker 仍约 20MB/s，链路/服务端上限）。点击/对比完成卡顿
> 定位为 Web 计划表首屏加载 100,000 行 DOM；改为首屏 5,000 行、一次请求、一次渲染，
> 「加载更多」每次 +5000 行。Tk 档仍 200 行/页。**现场响应待最终确认。**
> 已构建 v2.7.43 exe / 安装包到 `delivery\文件传输工具-v2.7.43\`（未安装、未现场验收）。
>
> **【Tk 计划表 10 万行 + 排序进度覆盖 · 2026-12-27 · v2.7.44（未现场验收）】**：截图
> “排序 4745551/4745551、100%”是左右排序并行但共用单个 progress，左端完成后覆盖右端；
> 改为两 slot 合并 files/total。Tk 差异表原来一次插入 10 万行 Listbox，改为 3000 行
> （Web 首屏已是 5000 行）。现场 8/24 worker 都约 20MB/s，链路/服务端上限判断成立。
> 已构建 v2.7.44 exe / 安装包到 `delivery\文件传输工具-v2.7.44\`（未安装、未现场验收）。
>
> **【FFS 范围清单 + 软件内定时同步 · 2026-12-27 · v2.7.45（未最终验收）】**：用户确认范围
> A（Windows 本地/UNC/FTP/FTPS/SFTP 对齐 FFS；Tk/Web 一致、Web 优先；不做实时同步/云盘/MTP）。
> 新增 `docs/ffs-parity.md` 功能清单/缺口/优先级。同步页「定时同步…」直接打开现有定时表单
> （每天/每周/每 N 小时/单次、时间、启停），保存即经 `_sched_save` 注册 Windows 计划任务；
> 后台仍由 `--run-sync` 无头执行，关窗口可跑。**真实到点触发和原传输页回归仍待完成。**
> 2026-12-27 10:37 已实测真实 Windows 计划任务到点调用打包 exe `--run-sync`：rc=0、
> 右端文件生成、日志写出；临时任务已删除。另发现中文系统单次 `/SD` 需 yyyy/mm/dd，
> 现有表单按 MM/DD/YYYY，列为待修项；v2.7.45 尚未重新打包。
> 已修：`_format_schtasks_date` 按用户 locale 补零格式化，真实 schtasks 创建单次任务成功；
> v2.7.45 已构建到 `delivery\文件传输工具-v2.7.45\`（未安装、未现场验收）。
>
> **【FFS 版本命名 · 2026-12-27 · v2.7.46（未现场验收）】**：新增 `version_naming`
> time_folder（默认）/time_file/replace，Tk 高级设置与 Web 同步设置均可选；本地原生批次、
> FTP/SFTP、保留两份、清理备份独有全部传递 naming。time_file=`<rel> <stamp>.<ext>`，
> replace 同路径覆盖。测试通过；time_file/replace 暂无自动清理。
> 已构建 v2.7.46 exe / 安装包到 `delivery\文件传输工具-v2.7.46\`（未安装、未现场验收）。
>
> **【FFS 路径宏/卷标 · 2026-12-27 · v2.7.47（未现场验收）】**：`expand_local_path` 支持
> `%Date%` 等 FFS 时间宏、Windows 环境变量、`%csidl_*%` 特殊目录、`[卷标]\目录` 解析；
> 配置保留宏原文，建立 LocalEndpoint 时展开。测试通过；v2.7.47 待构建。
> 已构建 v2.7.47 exe / 安装包到 `delivery\文件传输工具-v2.7.47\`（未安装、未现场验收）。
>
> **【CLI JSON + file ID 改名更新 · 2026-12-27 · v2.7.48（未现场验收）】**：`--run-sync`
> 结束/失败输出一行 JSON（计数/字节/duration/退出码），日志与退出码不变；file ID 命中时
> 支持改名同时改内容（目标旧内容进版本后再复制新内容）。限制：原生相等基线行通常无 file ID，
> 两条 file ID 测试在基线缺 ID 时 skip，实际仍多走内容哈希回退。全量 290 passed/2 skipped。
> 已构建 v2.7.48 exe / 安装包到 `delivery\文件传输工具-v2.7.48\`（未安装、未现场验收）。
>
> **【FFS 删除去向 · 2026-12-27 · v2.7.49（未现场验收）】**：新增 `delete_mode`
> version（默认）/recycle/permanent；本地固定/可移动盘回收站用 SHFileOperationW
> FOF_ALLOWUNDO；UNC/FTP/SFTP 或回收站失败回退版本目录；永久删除不可恢复。
> 原生覆盖/删除批次与 Python 端点、保留两份/清理/改名更新均遵循。测试覆盖本机回收站/永久；
> 仍待真实 UNC/FTP/SFTP 复测与最终打包。
> 已构建 v2.7.49 exe / 安装包到 `delivery\文件传输工具-v2.7.49\`（未安装、未现场验收）。
>
> **【SFTP 压缩 · 2026-12-27 · v2.7.50（未现场验收）】**：profile 新增 `compress`，
> Tk/Web 配置可勾选「SFTP 启用压缩（FTP 忽略）」，paramiko connect 传 compress=True。
> SftpEndpoint 已是 thread-local 多连接（每 worker 一条）。fake 客户端测试通过；
> 真实 SFTP 服务器吞吐/压缩未验证。
> 已构建 v2.7.50 exe / 安装包到 `delivery\文件传输工具-v2.7.50\`（未安装、未现场验收）。
>
> **【原传输页 e2e 回归 · 2026-12-27】**：用临时数据目录 + v2.7.50 打包 exe
> `--run-task E2E-Orig` 实测原「文件传输」无头本地复制：退出码 0，右端 `orig.dcm`
> 内容 `ORIGINAL-TRANSFER-OK`，日志“复制 1 个，跳过 0 个，失败 0 个”。
> FTP/SFTP、续传、失败重试仍待最终定向回归。
>
> **【每目录对本地过滤 · 2026-12-27 · v2.7.51（未现场验收）】**：pair 新增
> include_patterns/exclude_patterns；Tk/Web 目录对表单可填；全局 include + 本对 include
> 为 AND，排除任一命中即排除；Python 扫描与原生 merge_plan 同步支持。测试已加。
> 已构建 v2.7.51 exe / 安装包到 `delivery\文件传输工具-v2.7.51\`（未安装、未现场验收）。
>
> **【VerifyCopiedFiles · 2026-12-27 · v2.7.52（未现场验收）】**：job 新增
> `verify_copied_files`（默认 false），Tk/Web 可勾选；标准复制/覆盖后对源/目标做 SHA-256
> 比对，不一致记失败且不写基线；本地原生与 Python/FTP/SFTP 路径均接入。日期副本/保留两份
> 尚未接入校验；耗时翻倍，默认关闭。
> 已构建 v2.7.52 exe / 安装包到 `delivery\文件传输工具-v2.7.52\`（未安装、未现场验收）。
>
> **【VerifyCopiedFiles 补齐日期副本/保留两份 · 2026-12-27 · v2.7.53】**：`_verify_pair`
> 支持左右不同 rel；日期副本按 左源↔右日期名 比对，保留两份对原名/conflict 副本分别比对。
> 测试新增日期副本 verify 通过。
> 已构建 v2.7.53 exe / 安装包到 `delivery\文件传输工具-v2.7.53\`（未安装、未现场验收）。
>
> **【Detect Moved Files / file ID 基线 · 2026-12-27 · v2.7.54（未现场验收）】**：job 新增
> `detect_moves`（默认 false），Tk/Web 可勾选；同步结束后给本地非 UNC 相同基线行补 l/r
> file ID（下次对比生效）。file ID 优先匹配，改名同时改内容也识别；FTP/SFTP/UNC 仍回退
> 哈希。补 ID 逐文件 stat，默认关闭以保护大库性能。
> 已构建 v2.7.54 exe / 安装包到 `delivery\文件传输工具-v2.7.54\`（未安装、未现场验收）。
>
> **【FFS 符号链接 Follow · 2026-12-27 · v2.7.55（未现场验收）】**：新增 `symlink_mode`
> skip（默认）/follow；follow 本地/UNC 跟随文件/目录链接，Python 扫描写原生二进制后
> 仍走原生排序/合并，用目录 file ID 防回环；默认 skip 仍 C++ 快路径。As link 未做；
> 本机无文件 symlink 权限，仅实测 junction（含回环）。Tk/Web 均已有下拉。
> 已构建 v2.7.55 exe / 安装包到 `delivery\文件传输工具-v2.7.55\`（未安装、未现场验收）。
>
> **【RunWithBackgroundPriority · 2026-12-27 · v2.7.56（未现场验收）】**：job 新增
> `background_priority`（默认 false），Tk/Web 可勾选；build_plan/execute 期间把当前进程设为
> BELOW_NORMAL_PRIORITY_CLASS，finally 恢复原优先级。已验证 GetCurrentProcess 64 位句柄。
> 已构建 v2.7.56 exe / 安装包到 `delivery\文件传输工具-v2.7.56\`（未安装、未现场验收）。
>
> **【自定义版本目录名 · 2026-12-27 · v2.7.57（未现场验收）】**：job 新增 `version_dir`
> （单层相对目录名，默认 .transfer_versions）；Tk/Web 可填；各端端点独立保存，扫描保留名、
> Python/原生 move_to_version、_purge 与批次都带 version_dir。测试自定义 `.my_versions`
> 覆盖后旧文件进入该目录、默认目录为空。限制：不支持嵌套/绝对路径/宏，每端各一份。
> 已构建 v2.7.57 exe / 安装包到 `delivery\文件传输工具-v2.7.57\`（未安装、未现场验收）。
>
> **【FTP/SFTP 连接测试 · 2026-12-27 · v2.7.58（未现场验收）】**：Tk/Web 配置表单拆成
> 「测试 FTP」「测试 SFTP」两个按钮；SFTP 测试真正连 SFTP、列 remote_dir 并传压缩选项；
> Web 新增 /api/sftp/test。fake paramiko 测试通过；真实服务器未验证。
> 已构建 v2.7.58 exe / 安装包到 `delivery\文件传输工具-v2.7.58\`（未安装、未现场验收）。
>
> **【批处理错误策略 Cancel · 2026-12-27 · v2.7.59（未现场验收）】**：job 新增
> `cancel_on_error`（默认 false 忽略继续 / true 首个错误后停止新任务）；Tk/Web 可勾选。
> Python serial/并行结果循环与原生 5000 项块边界会停；当前已提交块可能继续（best-effort），
> 不能保证瞬时取消在复制文件。测试注入首条失败后第二条不复制。
> 已构建 v2.7.59 exe / 安装包到 `delivery\文件传输工具-v2.7.59\`（未安装、未现场验收）。
>
> **【版本目录日期宏 · 2026-12-27 · v2.7.60（未现场验收）】**：`version_dir` 支持 FFS 日期/时间
> 宏展开（只展开日期宏，不展开环境/路径宏）；建立端点时使用展开后的单层目录名，配置保留宏。
> 示例 Rev_%Year% → Rev_2026。嵌套/绝对路径仍不支持。
> 已构建 v2.7.60 exe / 安装包到 `delivery\文件传输工具-v2.7.60\`（未安装、未现场验收）。
>
> **【符号链接 As link · 2026-12-27 · v2.7.61（未现场验收）】**：`symlink_mode=as_link`
> 本地把链接对象作为 link 条目（size=目标字符串长度、mtime=0），本地↔本地不走原生扫描/复制；
> junction 用 mklink /J、其他 os.symlink；测试 junction 复制后右端仍是 junction、再次对比 equal。
> 文件 symlink 未实测；as_link 覆盖/删除 junction 的版本移动待补。
> 已构建 v2.7.61 exe / 安装包到 `delivery\文件传输工具-v2.7.61\`（未安装、未现场验收）。
>
> **【as_link 覆盖/删除 · 2026-12-27 · v2.7.62（未现场验收）】**：as_link 跳过原生
> prepare_overwrite/删除批次，统一 Python `_run_item`：os.replace 移动 junction 到版本目录，
> 再建新链接；删除 junction 用 os.rmdir。测试覆盖 junction 覆盖与镜像删除。
> 已构建 v2.7.62 exe / 安装包到 `delivery\文件传输工具-v2.7.62\`（未安装、未现场验收）。
>
> **【as_link 保留两份/日期副本链路 · 2026-12-27 · v2.7.63】**：`_copy_explicit`/
> `_copy_within_endpoint` 对 as_link 创建链接；`_copy_dated_item` 加 verify。测试 as_link
> 双向冲突选择 both：原名指向左目标、conflict 副本指向右目标，左端也得到副本 junction。
> 已构建 v2.7.63 exe / 安装包到 `delivery\文件传输工具-v2.7.63\`（未安装、未现场验收）。
>
> **【LockDirectoriesDuringSync · 2026-12-27 · v2.7.64（未现场验收）】**：job 新增
> `lock_directories`（默认 false）；本地/UNC 根用 msvcrt.locking 锁 .__transfer_tmp__lock，
> 第二持有者抛 SyncError；execute/清理 finally 释放，进程退出 OS 释放。测试二锁互斥/释放后可跑。
> 已构建 v2.7.64 exe / 安装包到 `delivery\文件传输工具-v2.7.64\`（未安装、未现场验收）。
>
> **【原传输页 FTP 定时任务 source_type bug · 2026-12-27 · v2.7.65】**：原定时任务参数漏
> source_type/dest_type，无头 FTP URL 被当本地路径预检失败。已补参数收集与白名单恢复；
> 用 pyftpdlib + 原无头 --run-task 实测 FTP 下载成功（rc=0、内容一致）。旧任务需重存一次。
> 已构建 v2.7.65 exe / 安装包到 `delivery\文件传输工具-v2.7.65\`（未安装、未现场验收）。
>
> **【自定义规则按数据库变化 · 2026-12-27 · v2.7.66（未现场验收）】**：job 新增
> `custom_use_changes`（默认 false），自定义模式生效；按基线算左右 created/updated/deleted，
> 复用 5 桶：更新→left/right_newer，两端都变→conflict，删除合并 left/right_only。
> 原生/Python 计划接入；测试右端改内容但 mtime 更旧仍识别 right_newer 并 copy_r2l。
> 已构建 v2.7.66 exe / 安装包到 `delivery\文件传输工具-v2.7.66\`（未安装、未现场验收）。
>
> **【FFS 过滤语法 · 2026-12-27 · v2.7.67（未现场验收）】**：parse_patterns 支持 `|`、前导
> `/`/`\`、结尾 `:`（仅文件）、结尾 `/`（目录→/*）、`?*`；原生与 Python 共用转换。
> 测试 include `*:` + exclude `\cache\ | *.tmp:` 只复制 a.dcm。限制：目录过滤未接 dirs_to_create。
> 已构建 v2.7.67 exe / 安装包到 `delivery\文件传输工具-v2.7.67\`（未安装、未现场验收）。
>
> **【版本目录嵌套相对路径 · 2026-12-27 · v2.7.68】**：`version_dir` 支持
> `Revisions/2026` 等相对路径；端点 version_skip=顶层目录用于扫描跳过，version_dir 完整
> 路径用于版本写入/清理。测试嵌套目录旧文件归档后再次对比 equal。绝对路径/环境变量宏仍不支持。
> 已构建 v2.7.68 exe / 安装包到 `delivery\文件传输工具-v2.7.68\`（未安装、未现场验收）。
>
> **【file-only include 不建空目录 · 2026-12-27 · v2.7.69】**：`build_filter` 检测所有 include
> token 以 `:` 结尾时 no_empty_dirs=True；原生流式/Python 大计划/内存计划的 dirs_to_create
> 为空。测试 `*:` + 空 empty 目录后右端不出现 empty。限制：exclude 目录模式仍未用于 dirs_to_create。
> 已构建 v2.7.69 exe / 安装包到 `delivery\文件传输工具-v2.7.69\`（未安装、未现场验收）。
>
> **【exclude 目录模式用于 dirs_to_create · 2026-12-27 · v2.7.70】**：build_filter 记录
> exclude_dirs（token 结尾 / 或 \）；R.dir_excluded 检查目录及祖先；三种 dirs_to_create
> 都跳过被排除目录。测试 `\cache\` + include `*:` 后右端不建 cache 空目录。
> 已构建 v2.7.70 exe / 安装包到 `delivery\文件传输工具-v2.7.70\`（未安装、未现场验收）。
>
> **【include 目录模式限定空目录 · 2026-12-27 · v2.7.71】**：build_filter 记录 include_dirs；
> R.dir_included 按目录及祖先匹配；三种 dirs_to_create 与 dir_excluded 同时检查。
> 测试 include `\included\` 时只创建 included/empty，不创建 other。
> 已构建 v2.7.71 exe / 安装包到 `delivery\文件传输工具-v2.7.71\`（未安装、未现场验收）。
>
> **【真实 SFTP 临时服务器验收 · 2026-12-27】**：临时安装 sftpserver 0.3 到 99-temp，用
> paramiko 真实 SFTP 服务器验证：上传 a.dcm=REAL-SFTP-OK；two-way 下载 a.dcm/b.dcm 2 项成功；
> compress=True。未改正式依赖/代码；医院现场仍需验证。
>
> **【--run-sync-file · 2026-12-27 · v2.7.72】**：新增同步任务文件 CLI，支持单 job JSON 或
> 命名任务库 active/首个；清洗后无头执行，record_schedule=False，输出 JSON/退出码。
> web_app/file_transfer 入口均识别。测试单 job 文件复制成功。
> 已构建 v2.7.72 exe / 安装包到 `delivery\文件传输工具-v2.7.72\`（未安装、未现场验收）。
>
> **【真实 FTPS 临时服务器验收 · 2026-12-27】**：临时 pyOpenSSL + pyftpdlib TLS_FTPHandler
> （自签证书、explicit、控制/数据 TLS）：上传 a.dcm=REAL-FTPS-OK、two-way 下载 b.dcm=FTPS-DOWN
> 成功；未覆盖 implicit FTPS/医院现场。
>
> **【原传输页 FTPS 丢 TLS 配置修复 · 2026-12-27 · v2.7.73】**：`_apply_active_profile`
> 只复制 host/port/user/password/remote_dir，丢 tls_mode/allow_selfsigned，导致原传输页
> FTPS 以明文连接报 550。已补字段；真实 FTPS 服务器下原 --run-task 下载 rc=0、
> dest a.dcm=ORIG-FTPS-OK。新增单测检查 TLS 字段保留。
> 已构建 v2.7.73 exe / 安装包到 `delivery\文件传输工具-v2.7.73\`（未安装、未现场验收）。
>
> **【原传输页本地续传线程日志修复 · 2026-12-27 · v2.7.74】**：5MB 源/2MB .part 续传时
> `_atomic_write_local` worker 线程直接 `_ui._update_log` 被主线程守卫拒绝，任务失败。
> 改 `_threadsafe_log`；重跑 rc=0，日志 40.0% 续写、结果一致。新增单测。
> 已构建 v2.7.74 exe / 安装包到 `delivery\文件传输工具-v2.7.74\`（未安装、未现场验收）。
>
> **【原传输页失败后重跑验证 · 2026-12-27】**：独占锁 b.dcm 时无头 run1 rc=1、成功1失败1；
> 释放后同任务 run2 rc=0、复制1（b.dcm=B-LOCKED）跳过1失败0。UI「重传失败」按钮仍未定向。
>
> **【打包 exe v2.7.74 抽检 · 2026-12-27】**：dist exe 跑原传输页强制 TLS FTPS 下载
> rc=0、a.dcm=EXE-FTPS-OK；同 exe `--run-sync-file` rc=0、copied=1、s.dcm=SYNC-FILE-EXE。
>
> **【Web 重传失败按钮定向验证 · 2026-12-27】**：临时 Web 应用启动，锁 b.dcm 点 start_btn
> → a 成功 b 失败；解锁点 retry_btn → b.dcm=B-RETRY 成功。Web 与 Tk 共用同一 command。
>
> **【当前结论审计 · 2026-12-27】**：FFS 清单底部已更新到 v2.7.74；仍未最终版，主要缺口
> VSS（无管理员权限未实现/未测）、.ffs_batch XML 不兼容（JSON 文件等价）、高级 UI 项、
> ACL/ADS/长路径、time_file/replace 保留策略；真实 SFTP/FTPS 仅临时服务器验证。
>
> **【失败清单回退 data 目录 · 2026-12-27 · v2.7.75】**：_save_failed_list 先写 exe 目录，
> 失败回退 config.DATA_DIR；测试 sys.frozen + 不存在 exe 目录时回退成功。
> 已构建 v2.7.75 exe / 安装包到 `delivery\文件传输工具-v2.7.75\`（未安装、未现场验收）。
>
> **【Round 40 收尾 · 2026-12-27】**：最终最新 v2.7.75（325 passed / 2 skipped）。仍未最终版；
> 硬阻塞：当前会话无管理员权限，`vssadmin list shadows` 返回权限不足，VSS 卷影复制无法实现/
> 无法本机验收。其余缺口：.ffs_batch XML 不兼容（有 JSON 任务文件）、高级 UI 项、ACL/ADS/长路径、
> time_file/replace 保留策略；SFTP/FTPS 仅临时服务器验证。目标按 blocked 处理，不宣称最终版。
>
> **【VSS 实现 · 2026-12-27 · v2.7.76（提权恢复后）】**：用户允许改用提权环境，当前会话
> High Mandatory Level，vssadmin 可用。新增 job `vss`（默认 false，Tk/Web 勾选）：execute
> 用 Win32_ShadowCopy 建 ClientAccessible 影子，复制/校验 read_path 读影子，写原目录；
> finally vssadmin 删除。真实独占锁 a.dcm 测试：copied=1、右端=VSS-CONTENT、D: 影子清理为 0。
> 测试 test_sync_vss.py（非管理员 skip）。限制：build_plan/content 哈希仍实时、UNC 不建影子。
> 已构建 v2.7.76 exe/安装包到 `delivery\文件传输工具-v2.7.76\`；打包 exe 在独占锁下
> `--run-sync-file` rc=0、copied=1、VSS-EXE-OK，D: 影子数 0（未现场验收）。
>
> **【VSS content 对比 lazy 影子 · 2026-12-27 · v2.7.77】**：LocalEndpoint.vss_lazy 在
> hash_file 读锁住文件失败时临时建影子哈希后删除；job.vss=True 时本地计划改走 Python 路径
> （C++ merge_plan 哈希不能走影子）。测试 compare=content、左端独占锁、左右同大小同 mtime
> 内容不同：build_plan 成功、execute 后右端=VSS-CONTENT。
> 已构建 v2.7.77；打包 exe 同场景 rc=0、copied=1、right=VSS-CONTENT，D: 影子数 0。
>
> **【FFS .ffs_batch XML 导入 · 2026-12-27 · v2.7.78】**：对照 FreeFileSync config.cpp
> 实现 sync_ffs.import_ffs_batch：Compare/Differences|Changes 方向/DeletionPolicy/VersioningFolder/
> Filter/Batch ErrorDialog；--run-sync-file 自动识别 .ffs_batch/.ffs_gui/XML。测试 Differences
> 镜像 XML 实际复制+删除进版本、Changes 双向方向映射。限制：不导出/远程路径/每对独立配置。
> 已构建 v2.7.78；打包 exe --run-sync-file job.ffs_batch rc=0、copied=1、deleted=1，
> 右端 a.dcm=FFS-XML-EXE、b.dcm 进 versions 时间戳。
>
> **【FFS BATCH XML 导出 · 2026-12-27 · v2.7.79】**：sync_ffs.export_ffs_batch 写 BATCH
> XML（Compare/Differences/DeletionPolicy/VersioningFolder/Filter/FolderPairs/Batch）；
> CLI --export-sync <任务名> <路径>。测试导入→导出→再导入字段一致；命名任务导出并导入。
> 限制：总是 Differences、change 模式折叠 5 桶、backup 日期副本不能表达、仅本地路径。
> v2.7.80：导出省略默认 0 的 SizeMin/SizeMax/TimeSpan，避免 FFS 误读 0 上限。
> 已构建 v2.7.80 exe/安装包到 `delivery\文件传输工具-v2.7.80\`（未现场验收）。
>
> **【ACL 复制选项 · 2026-12-27 · v2.7.81】**：ADS 实测由 CopyFileEx 保留；ACL 默认不复制。
> 新增 job copy_permissions（默认 false，Tk/Web 勾选）：_copy_dacl 用 Get/SetNamedSecurityInfoW
> 复制 DACL，接入 local_to_local/explicit/within；开启时禁用原生批量复制。测试 icacls
> Everyone:R 源→目标 Everyone:(R)。限制：仅 DACL、仅本地；性能低于原生。
> 已构建 v2.7.81；打包 exe 同选项 rc=0、copied=1，目标 ACL 含 Everyone:(R)（未现场验收）。
>
> **【time_file 按天清理 · 2026-12-27 · v2.7.82】**：_purge_old_versions 按 version_naming
> 分流；time_file 递归解析文件名 `YYYYMMDD-HHMMSS` 删除过期版本；replace 按 FFS 不清理。
> 测试旧版本 20200101 删除、20991231 保留。FFS XML 导入/导出 replace 忽略/不写 MaxAge。
> 已构建 v2.7.82 exe/安装包到 `delivery\文件传输工具-v2.7.82\`（未现场验收）。
>
> **【长路径选项 · 2026-12-27 · v2.7.83】**：job long_paths（默认 false，Tk/Web 勾选）→
> LocalEndpoint.enable_long_path 本地 `\\?\`/UNC `\\?\UNC\`；计划/execute/cleanup 应用；
> VSS volume root 剥前缀。实测 272 字符相对/305 全路径 copied=1、LONG-OPTION。
> 已构建 v2.7.83 exe/安装包到 `delivery\文件传输工具-v2.7.83\`（未现场验收）。
>
> **【版本按份数保留 · 2026-12-27 · v2.7.84】**：job version_keep_max（默认 0）；
> time_folder/time_file 按原始相对路径分组保留最新 N 份；days=0 时仍执行份数清理；
> FFS XML 导入/导出 MaxCount。测试 5 个版本留最新 2。MinCount/总大小仍未做。
> 已构建 v2.7.84 exe/安装包到 `delivery\文件传输工具-v2.7.84\`（未现场验收）。
>
> **【MinCount / 分组保留 · 2026-12-27 · v2.7.85】**：新增 version_keep_min（Tk/Web、FFS XML
> MinCount）。保留清理统一按原始相对路径分组：days>0 用 age 计数，min_count 抬高、max_count
> 压低；days<=0 忽略 min_count。time_folder 删空目录。测试 5 个旧版本 min=3 留最新 3。
> 已构建 v2.7.85 exe/安装包到 `delivery\文件传输工具-v2.7.85\`（未现场验收）。
>
> **【打包 exe 长路径复测 + 清单审计 · 2026-12-27】**：v2.7.85 dist exe --run-sync-file
> long_paths=True，272 字符相对路径 rc=0、copied=1、LONG-EXE。ffs-parity 底部结论已更新到
> v2.7.85：VSS/ACL/长路径/XML/保留策略已完成项从缺口移除；剩余远程 XML/每对独立配置、
> 高级 UI、VSS/ACL 范围、医院现场验收、XML UI 导入导出按钮。
>
> **【FFS XML 远程路径 · 2026-12-27 · v2.7.86】**：sync_ffs 解析 ftp/sftp URL（user/pass、
> host/port、ssl/zlib/pass64）→ job.profiles；config 保留 profiles，engine pmap 合并；
> 导出回写 URL。真实 pyftpdlib + XML 内嵌 profile 上传成功。限制：keyfile/agent/chan/timeout/
> 自签证书选项、每对独立配置仍未支持；密码随 XML/任务落盘（FFS 同）。
> 已构建 v2.7.86 exe/安装包到 `delivery\文件传输工具-v2.7.86\`（未现场验收）。
>
> **【FFS XML 界面入口 · 2026-12-27 · v2.7.87】**：SyncTab 新增 import_ffs_job_file/
> export_ffs_job_file；Tk 任务管理加导入/导出 FFS XML 按钮；Web 加 sj-import-ffs/
> sj-export-ffs + 语义 sync_job_import_ffs/export_ffs。测试 SyncTab 方法导入→导出→再导入。
> Web 后端实测 import 后 jobs 出现 in，export 写出 out.ffs_batch。已构建 v2.7.87。
>
> **【SFTP keyfile/agent · 2026-12-27 · v2.7.88】**：profile 新增 keyfile/use_agent；FFS XML
> 解析/导出 `|keyfile=...`/`|agent`；SftpEndpoint key_filename 或 allow_agent 认证。真实
> RSA key + 临时 SFTP 服务器 engine 上传 a.dcm=KEY-AUTH。chan/timeout/自签证书仍未做。
> 已构建 v2.7.88 exe/安装包到 `delivery\文件传输工具-v2.7.88\`（未现场验收）。
>
> **【FFS URL timeout= · 2026-12-27 · v2.7.89】**：profile timeout；FTP/SFTP endpoint
> 使用 profile timeout；XML 解析/导出 timeout=N。测试 sftp URL timeout=30。chan/自签证书仍缺。
> 已构建 v2.7.89 exe/安装包到 `delivery\文件传输工具-v2.7.89\`（未现场验收）。
>
> **【每对 Compare 覆盖 · 2026-12-27 · v2.7.90】**：pair.compare 可选；_plan_pair 用 pjob
> 覆盖 compare；FFS XML 导入/导出 Pair/Compare Variant。测试全局 time_size 无动作，
> pair=content 后 action=copy_l2r。每对 Synchronize 仍未支持。
> 已构建 v2.7.90 exe/安装包到 `delivery\文件传输工具-v2.7.90\`（未现场验收）。
> 打包 exe JSON job（全局 time_size、pair.compare=content、backup）实测 copied=1、右端 AAAA。
>
> **【每对 Synchronize 覆盖 · 2026-12-27 · v2.7.91】**：pair 可覆盖 variant/custom_rules/
> allow_delete/delete_mode/version_naming/version_dir/keep 等；FFS XML Pair/Synchronize 导入/
> 导出；_plan_pair/execute 用 pjob；有 pair 覆盖禁用原生批量。测试全局 backup + pair 镜像：
> a 复制、b 删除进版本。
> 修：pair 清洗不写空 compare（否则全任务误判 pair override）；已构建 v2.7.91。
>
> **【per-pair version_dir 执行修复 · 2026-12-27 · v2.7.92】**：execute 端点全局 version_dir
> 之后按 pair.version_dir 更新该 pair 两端点；测试 pair 镜像删除 b 进入 `pv/.../b.dcm`。
> 已构建 v2.7.92；打包 exe 同场景 rc=0、copied=1、deleted=1、versions `pv/20261227-174655-1/b.dcm`。
>
> **【v2.7.92 清单审计】**：FFS 清单底部结论更新到 v2.7.92；已支持项从剩余缺口移除；
> 仍剩 chan/自签证书、高级 UI、VSS/ACL 范围、现场验收、XML UI 真实点击。
>
> **【FFS ftp|ssl 证书策略 · 2026-12-27 · v2.7.93】**：FFS 源码 FTP TLS 禁用证书校验；
> 导入 ftp://...|ssl 时 allow_selfsigned=True。测试 URL tls explicit/allow_selfsigned=True。
> 已构建 v2.7.93 exe/安装包到 `delivery\文件传输工具-v2.7.93\`（未现场验收）。
>
> **【高级 UI · 2026-12-27 · v2.7.94】**：拖入（ui_dnd/tkinterdnd2 可选；Tk 源列表/目录对
> 路径/同步目录对卡片；Web 源列表/目录对卡片/左右路径 file URI/路径文本）；右键排除
> （计划行 pair.exclude_patterns `\rel`）；外部程序/宏菜单（复制路径/打开文件夹/默认程序/
> 外部命令 %file% %dir% %name% %rel% %side% %pair%）；缩略图（Web /api/sync/thumb 行内，
> Tk 选中行预览）。测试 test_sync_ui_advanced 3 项。真实人工拖放/点击未做。
> 已构建 v2.7.94；打包 Tk --tk 启动主窗口标题 v2.7.94（tkinterdnd2 已打包）；未现场验收。
>
> **【版本号 2.8.0 · 2026-12-27】**：按用户要求将高级 UI 里程版本从 2.7.94 改为 2.8.0；
> 仅版本号变化，重建 exe/安装包；348 passed / 2 skipped。
>
> **【Round 60 审计 → v2.7.94 高级 UI 已补】**：Round 60 时最新 v2.7.93；随后 v2.7.94 已实现
> 拖入、右键排除、外部程序/宏、缩略图（348 passed / 2 skipped）。仍不能称最终版：XML `chan`、
> VSS/ACL 范围、医院现场验收、真实人工拖放/点击验收。目标保持 active。

### 0.2 铁规（**判据真在守它，不是口号**）

1. **每一层只许 import 它下面的层；下层永不知道上层存在。**
   `ftp_transfer`(L3) 与 `maintenance_worker`(L4) 互不依赖，都只依赖 `core` 与 `ui_channel`。
2. **除 `file_transfer.py` 之外，谁也不 import `app_bootstrapper`。**
   实测：全项目 `import app_bootstrapper` **只出现在 `file_transfer.py:43`**（模块级，不在 `__main__` 里）；
   其余 10 个生产模块各 **0 次** ⇒ 不造环。
3. **层号是判据的真假条件**，写在 `_checks\_verify_shared_instance.py` 的 `LAYERS`
   （该文件头写明"改这三张表要用户点头"）。
4. ⚠️ 判据用**严格 `>`** ⇒ **同层依赖当场报红**。第 6 步正是因此把**宿主从 7 抬到 8、新模块占 7**
   （6 < X < 7 在整数层里无解）。三态实测：现状未登记 RC=1 ｜只加新模块 7 而宿主仍 7 ⇒ RC=1（同层依赖）
   ｜**两者同改 ⇒ RC=0**。

### 0.3 宿主侧 7 个"持有者"（恰好各一份）

```
FileTransferApp
  ._boot    app_bootstrapper.AppBootstrapper      L7   ← 第 6 步
  ._sched   sched_tab.SchedTab                    L6   ← 第 5b 步
  ._form    transfer_form.TransferForm            L5   ← 第 5a 步
  ._maint   maintenance_worker.MaintenanceWorker  L4   ← 第 4 步
  ._ftp     ftp_transfer.FtpTransfer              L3   ← 第 3 步
  ._core    transfer_core.TransferCore            L2   ← 第 2 步
  ._ui      ui_channel.UIChannel                  L1   ← 第 1 步
```

* **装配顺序不是随意的**：`self._sched` 必须**早于** `self._ui`
  （`_ui` 的 handlers 表**构造时就要取** `self._sched._sched_check_done`）。
* **循环依赖一律用"先建空、后补挂"解**：`attach_channel` / `attach_ui` /
  `attach_host_widgets` / `attach`；补挂入口**只许挂一次**（第二次当场 assert）。
  见 `74 §8.9` 第 **17** 项。
* 7 个持有者由硬自检 **6b8** 机械枚举（第 6 步把它从 6 扩到 7）；**顺序**由 **6b11** 钉住。

### 0.4 读本文的正确姿势（防翻旧方案）

| 你想知道 | 该读 |
|---|---|
| **现在的模块 / 层 / 行数** | **本节 §0** |
| 每一步搬了什么、怎么证明、真红几条 | `_checks\_nightly\56`(第0步) `57`(1) `65`(2) `74`＋`77/78`(3) `85`(4) `87`(5a) `90`(5b) `96`(6) |
| **7 步总览 + 遗留待办清单** | `_checks\_nightly\00_STATUS.md` 的「**乙重构收官总结**」节 |
| 拆模块的**通用教训 18 条**（每次搬家前必读） | `_checks\_nightly\74` 的 **§8.9** ＋ **§8.9.1 已知限制** |
| 冻结中的 **19 条收尾 + 13 条新功能** | `_checks\_nightly\99`（分类与优先级）／原始清单 `53_feature_inventory.md` |
| **存档点 / 回滚** | `D:\AI\apps\workbuddy-data\_backups\decouple\`（`step0-before` … `step6`）＋ `restore.py` / `_drill_restore.py` |

---

## 1. 项目定位

* **产物**：`D:\AI\projects\transfer\` 下的 **5 个模块**（**纯标准库**，禁止任何第三方依赖；LF 换行；
  Tkinter 单窗口 UI）。**行数用 `ReadAllLines(UTF8)` 实测**（2026-09-19，§7.9.7 六）：

  | 模块 | 行数 | 职责 |
  |---|---|---|
  | `file_transfer.py` | **4093** | 主模块（UI + 传输编排 + 状态接线） |
  | `ftp_client.py` | 858 | FTP 连接池 / 断线重放 |
  | `config.py` | 725 | 常量 + `_SCHEMA_DDL` + 纯工具 |
  | `state_db.py` | 598 | 状态库（任务锁 / 心跳 / 续传 / 维护） |
  | `ui_dialogs.py` | 396 | 对话框 |
  | **合计** | **6670** | |

  > ⚠️ **行数是会变的，引用前必须重测。** 上表是 **2026-09-19 D-1 收尾（裁定③）落盘后**的值。
  > 同一天更早：步 2+3 结束时 `file_transfer.py` 是 **3573** / 合计 **6150**；
  > 步 4 结束时是 **3594** / **6171**（净增 21）；步 5 结束时是 **3957** / **6534**
  > （净增 363，见 §7.10）；步 6 结束时是 **4040** / **6617**（净增 83，见 §7.11）；
  > **D-1 收尾净增 53**（跨源日志聚合，见 §7.12）。
  > **五个数都对**，只是时点不同。
  > 本表更早的一版把 3573 写成"权威数字"，其实它只是**那一刻**的权威数字；
  > **"权威"指的是量法，不是数字**。这一步是自己在核对步 4 改动行数时才发现的。
  >
  > **行数的唯一权威量法**（2026-09-19 裁定）：用 **Python** 自己数 ——
  > ```python
  > with open(f, encoding='utf-8') as fp:
  >     n = sum(1 for _ in fp)
  > ```
  > 等价的 PowerShell 写法是 `[System.IO.File]::ReadAllLines($p,[Text.Encoding]::UTF8).Count`。
  > 两者已逐位对照一致（步 2+3 时对 6150；步 4 的 6171；步 5 的 3957 / 6534；
  > 步 6 的 4040 / 6617；D-1 收尾的 **4093 / 6670**）。
  >
  > ⚠️ **绝不要用 `Get-Content`** —— 中文 Windows 上它默认按 **GBK** 解 UTF-8 文件，
  > **会吞掉换行**（实测同一份 `file_transfer.py`：`Get-Content` 报 2725、真值 3573）。
  > 本条原先写的是"**单文件** 4921 行"，两处都已过时（拆分早已完成、数字也来自有瑕疵的量法），
  > 于 2026-09-19 一并改正。历史记录里的 `4922`/`4462` 未回改，**标注存疑**。
* **干什么**：DICOM 海量小文件在 **本地磁盘 ↔ FTP** 之间搬运；目标规模 TB 级、单任务 20 万+ 个文件、以 KB~MB 的小文件为主。
* **优先级（冲突时按此让步）**：**正确性 > 稳定性 > 效率 > 内存 > 体验**。
  * 正确性 = 绝不静默漏传 / 错传 / 谎报成功（"任务完成"四个字必须为真）。
  * 稳定性 = 链路抖动自愈、进程崩溃可续、终态永远可解释。
  * 效率、内存、体验都让位于上面两条（例如：宁可重传不可漏传；宁可多占一条连接也不冒池饥饿死锁的风险）。

---

## 2. 已完成的阶段

### 阶段 1：线程安全 UI 通道
* worker 线程**绝不直接碰 Tk**：跨线程 UI 操作一律 `_post_ui(...)` → 队列 → 主线程 `_drain_ui_queue`（100 ms 轮询，单次最多 500 条）。
* `root.after` 调用点共 **10 处 / 涉及 7 个函数**，全部在主线程；`_DEBUG_UI_THREAD_ASSERT` 常驻（7 个引用点），出现越界当场 assert。
* 日志聚合：`LOG_BATCH_SIZE=50` 条 / `LOG_FLUSH_INTERVAL_S=0.3` 秒；`MAX_LOG_LINES=1000`。
* 回滚：`_UI_QUEUE_ENABLED = False`（退回 worker 直接 `after`）。
* 验收：`check_stage1_ast_whitelist.py` + `check_stage1_after_audit.py` + `auto_test_stage1.py`。

### 阶段 2a：SQLite 状态库 + 任务级锁
* `TransferStateDB`（`~/.ftp_transfer_state.db`，WAL）；**单写线程 db-writer** + 批量提交（`DB_BATCH_SIZE=200` / `DB_COMMIT_INTERVAL_S=1.0`），UI 恢复由 db-writer 投递保证"记录先落库"。
* 任务级锁：`claim_task()`，另一进程在跑同一任务时抛 `TaskLockedError`。
* 心跳 10 s（`DB_HEARTBEAT_INTERVAL_S`），陈旧阈值 30 s（`DB_STALE_AFTER_S`）：**running 且心跳陈旧 = 上次崩溃**。
* 回滚：`_STATE_DB_ENABLED = False`。降级时任务照跑（`_state_db_degraded`），只是不留痕。

### 阶段 2b：原子落盘 + 覆盖审计
* 落盘一律 `.part` → `os.replace`（`_atomic_write_local` / `_atomic_write_download`），失败清 `.part` 不留残渣。
* 上传：`.part` → SIZE 自检 → RNTO，服务器不支持则 DELE + 重试（识别"STOR 截断却回 226"的谎报）。
* 覆盖审计：目标已存在且 size/mtime 变了 → 记 `overwrite` 行（同一文件重复投递则静默）。
* **绑定约束**：`_STATE_DB_ENABLED=True` 时 `_ATOMIC_WRITE_ENABLED` 必须为 True（回滚要成对）。
* 回滚：`_ATOMIC_WRITE_ENABLED = False`。

### 阶段 2c：FTP mtime 采集 + 可信续传
* 远端文件按**五元组**采集：`(size, mtime_raw, mtime, precision)`；MLSD 的 `modify=` 是 UTC，LIST 是**服务器本地时间**（客户端无从得知时区 → 恒定偏移，判定不受影响，§4.3 明确接受）。
* 续传判等 = **filename + size + mtime + 精度一致**；任一侧 mtime 或 precision 为 `None` → **不跳过**（安全方向：宁可重传）。
* 下载落盘后 `os.utime` 把本地 mtime 对齐到**库里记的 src_mtime**（不是远端真实 mtime）。
* 只覆盖 FTP→本地；**上传路径不做跳过判定**（见"已知边界"）。

### 阶段 2d：崩溃恢复 + 重传 + 连续失败中止
* 启动 200 ms 后询问是否恢复上次中断的任务（`_prompt_resume_task`，UI 文案属"动态文案"，不算改布局）。
* 本地重试退避 `RETRY_BACKOFF_S=(1,3,9)`、4 次尝试（1+3+9 是三次等待）；磁盘满立即中止（`DiskFullError`）。
* **连续失败 `MAX_CONSEC_FAILURES=50` → 中止整个任务**（终态 `consec_fail`，覆盖 stopped/finished）。
* `retry_failed` 重传任务：统计口径与主动传输**彻底分离**（done=重传成功数、skipped=0、total_seen=失败行数）。

### 阶段 3：FTP 并发池 + 链路自愈
* `FTPConnectionPool`：size == worker 数（默认 4），**借不到就阻塞，绝不新建**；`ftplib.FTP` 非线程安全 → 每 worker **独占一条连接**直到退出。
* 看门狗：控制连接健康检查 5 s（`FTP_HEALTHCHECK_IDLE_S`）、**数据连接空闲 30 s**（`FTP_DATA_IDLE_TIMEOUT_S`）——服务器不关连接也不回 226 时唯一能救回来的东西。
* 重连重放：`_is_transport_error` 分类 + `FTP_RECONNECT_BACKOFF_S=(1,3,9)`、`FTP_RECONNECT_ATTEMPTS=4`；`error_perm` 是服务器的**合法拒绝**（不重连），本地 `OSError`（如 `open()` 失败）不吞。
* 有界任务队列 `FTP_TASK_QUEUE_MAXSIZE=1000`；**停止/暂停在生产者侧判**（worker 一旦取走就做完）。
* 回滚：`_FTP_POOL_ENABLED = False` → 单 worker 老路径。

### 阶段 4：流式扫描（边扫边传）
* `FTPHelper.iter_files_recursive()` 生成器（**保留** `list_files_recursive` 全量版：等价对照 + 回滚 + 单文件扫描复用）。三个 LIST 格式正则提到模块级 `_LIST_*_RE`，两版共用一份。
* 生产者 = 扫描器：逐目录 `yield` → 入队 → worker 消费，**扫描与传输重叠**（原来要等整棵树扫完）。
* 扫描用**池外独立连接**（`FTPPooledConn` 直接构造）：若借用池中连接，扫描器会与 worker 抢池 → 借不到就阻塞 → **池饥饿死锁**。
* 重连重放粒度 = **单目录**（一个目录的列举是原子的、可安全重放；整棵树的 list 不能）。
* 上传路径的 `os.walk` 同样流式化（`_iter_local_files`）。
* 进度条：扫描期 `indeterminate` 跑马灯，扫完由 `_scan_finished` 投 `progress_range` 切回 `determinate`；`_set_progress_range` 的 value 从硬写 0 改为 `min(_completed, total)`。
* 扫描异常**绝不落 done**（否则 worker 照常排空队列 → 用户看到"完成"而磁盘少一整片）；扫描期停止/中断的终态判据必须带 `scan_done`（见下）。

### 阶段 5：四个"长期使用"缺口（Q1 立项，按优先级落地）

**5-1 上传路径可信续传**（`UPLOAD_RESUME_ENABLED`）
* `_should_skip` 新增 `dst_probe=None` 参数：上传路径没有本地 dst，改由**远端探测**判定 —— 列举目标目录时本来就已经拿到了每个文件的 `(size, mtime, precision)` 五元组，**不再多发一次 `ftp.size()`**，直接用同一份观测。
* 判据与下载**完全一致**（filename + size + mtime + 精度），任一侧 mtime/precision 为 `None` → 不跳过。
* 只在 local→ftp 生效；上传侧"跳过"不产生任何远端写操作。

**5-2 重传接连续失败中止**（沿用 `MAX_CONSEC_FAILURES=50`）
* `_retry_failed_worker` 里补上 `_note_transfer_result`：与主动传输共用同一套计数器与阈值，全失败的重传不再耗光时间。
* `_retry_failed_done` 新增 `end_reason` 参数与 `consec_fail` 分支：终态原因记成 `consec_fail`（不是 `stopped`），事后分得清"故障"还是"人工"。
* **数据安全**：中止只是"不再试"，**失败行一条不丢**（试过的改挂重传任务、没试的仍留在原任务下，用例 B7 钉死）。

**5-3 远端 `.part` 回收**（`UPLOAD_PART_RECLAIM_ENABLED`）
* 任务启动时起一根**独立后台线程**，用它自己的一条池外连接（同阶段 4 扫描连接的理由：借池会饥饿死锁），遍历 `remote_base` 往下，删"够老的、本工具命名规则认得出的"`.part`。
* **三条安全线**：① 必须以 `.part` 结尾且去掉后基名**仍带扩展名**；② 设了扩展名过滤时基名的扩展名必须在过滤集里；③ 必须读得到 mtime 且比现在旧 `7` 天以上（读不到一律不删）。
* 两道上限（`MAX_DIRS=2000` / `MAX_DEL=5000`）到了就停下并**如实记录"已达上限"**，不静默截断。
* **不 join**：它删的是陈年残留，与在飞文件互不相干，把任务终态压在它后面是本末倒置。

**5-4 状态库长期维护**（`DB_MAINT_ENABLED`）
* 启动 1000 ms 后（排在恢复弹窗之后）起一根后台线程，`TransferStateDB.maintenance()`：行数 > `DB_MAINT_MIN_ROWS`(100 万) 才动手 → 清理"done 且 `updated_at` 早于 730 天"的行 → VACUUM。
* **清理是"确认制"**：判据不是"这行旧了"，而是"这行旧了**且它的目标文件还在**"（`_backup_still_there`：本地路径 + `getsize == dst_size` 才算数）。目标没了的行是"曾经有备份、现在不见了"的**唯一证据**，碰都不碰；**远端路径启动时刻无法核实，一律保留**。非 `done`（failed/pending）是待办，也不碰。
* VACUUM **有界重试**（3 次 / 每次隔 2 s）：它要被授予独占重写权，db-writer 抱着批事务时会被顶回来（`_probe_maint_sqlite.py` 的 P3 实测）。重试满仍失败**不上抛**——清理已经做完了，为一次空间回收把整次维护记成"未完成"是谎报。
* **分层写法**（`maintenance` 记日志 / `_maintenance_body` 干活）：所有提前返回都绕不开那唯一的记日志出口，否则"跳过的理由"最该留痕的地方反而没痕。

**收尾：全量回归 #6 —— 12/12 PASS**（11.1 分钟，`TIME_WAIT` 峰值 5909 / 上限 16384）。
红过一轮（#5，仅 stage2b），根因在**测试夹具**、不在生产代码：`q()` 的 `os.path.exists`
守卫挡不住"库文件已在、表还没建"那个建库窗口（`sqlite3.connect()` 光连接就落盘建文件），
而崩塌点在 `run_to_kill` 的轮询里、子进程没收尸 → 一次单点失败被放大成四个红。
两处夹具修复 + `_probe_2b_window.py` 阳性对照，详见 `_checks\README.md`
「『库文件在』不等于『表已建好』」。**`file_transfer.py` 在这一轮里一个字没动。**

---

## 3. 关键设计决策（为什么这么做）

| 决策 | 一句话理由 |
|---|---|
| `filename` 全局唯一 → 作 `files` 表主键 | 病灶是"同一份片子被多路径/多批次搬来搬去"，按 filename 判等才防得住重复 |
| 续传判等 = filename + size + mtime + 精度一致 | 单看 size 会把"同大小不同片"当成已传（P0-1 风险面）；精度不一致时 mtime 不可比 |
| 任一侧 mtime/precision 为 None → 不跳过 | 安全方向：识别不了就重传，代价是带宽，收益是绝不静默漏传 |
| 终态必须由 **db-writer** 投递 | 保证"记录先落库、UI 再恢复"；UI 先弹"完成"而库里还是 running 是不可接受的 |
| `_STATE_DB_ENABLED=True` 时 `_ATOMIC_WRITE_ENABLED` 必须 True | 没有状态库就没有可信判定，原子写是它的前提；两者必须成对回滚 |
| FTP 失败重传用 `_is_remote_path` 判据 | 不加列、不改表结构就能区分本地源/远端源，避免动 schema |
| UI **动态文案**变化不算"改 UI 布局" | 标题栏/弹窗/日志文案属行为文案；新增/删除/改名控件才算布局变更 |
| 停止语义 = "**在飞的传完，剩下的一律不开始**" | worker 半途停下只会留 `.part` 残渣且零收益；判据放在生产者侧 |
| K5：链路异常时按停止最长等 43 秒 | 1+3+9 重连退避 + 数据连接 30 s 看门狗 ≈ 43 s；只改**日志文案**告知用户，不改语义 |
| 进度条：扫描期跑马灯，扫完切精确 | 总数未知时唯一的诚实表达是"在动"；扫完立刻切 determinate |
| 并发池 size == worker 数，"借不到就阻塞，绝不新建" | 连接数是用户可控的资源承诺；偷偷新建会让"限流"失效并拖垮服务器 |
| **扫描连接在池外独立建** | 扫描器长期持有一条连接，若走池会与 worker 抢 → 饥饿死锁（阶段 4 的关键坑） |
| 流式重连粒度 = **单目录** | 目录列举是原子操作，可安全重放；整棵树物化后重放会重复投递已派发的文件 |
| 判终态必须带 `scan_done` | `_total==0` 有两种来路：真扫完一个都没有（finished）／扫描中途被停止（可能已传完一批）——只看 `_total` 会把后者记成"完成"（阶段 4 实测到的真 bug） |
| 扫描异常 → 终态 `error` | 生产者线程默默死掉时 worker 会照常排空队列 → **静默漏传** |
| 终态权威列是 `end_reason`，不是 `status` | db-writer 把 error/stopped 都映射成 `status='aborted'`，`status` 分不出这两者 |
| 看门狗必须覆盖**数据连接空闲** | 服务器"不关连接也不回 226"时，没有它就会挂到天亮 |
| `error_perm` 不算链路异常、本地 `OSError` 不吞 | 前者是服务器的合法拒绝（重连无用），后者是本地故障（重连会掩盖真因） |
| 上传续传复用**扫描时已经拿到的**远端五元组 | 再发一次 `ftp.size()` 是纯浪费：文件就在刚列的目录清单里，而且"列不动"与"量不到"本来就是同一个判定 |
| 回收/维护都用**池外独立连接** | 与阶段 4 扫描连接同一条理由：借走池里的连接就少一条并发，且"等连接空出来"会与生产者互相等待成死锁 |
| `.part` 回收必须**读得到 mtime** 才动手 | 服务器只认 LIST 而那个格式解析不出时间时，年龄无从判定 —— 删掉的可能是别人正在写的那一份 |
| `.part` 回收认名字时要求"基名还带扩展名" | 本工具产出的恒是 `<完整目标名>.part`；`foo.part` 这种不是它产生的，属于服务器上别人的东西 |
| 库维护的清理是**确认制**（目标在才删） | 目标没了的那一行是数据事故的**唯一线索**，当垃圾清掉=抹证据；远端无法核实 → 一律保留 |
| 库维护的 VACUUM **有界重试且不上抛** | 独占重写权会被 db-writer 的批事务挡住；重试满仍失败只记 `vacuum_error`，因为**记录已经清完了**，记成"未完成"是谎报 |
| 库维护**分两层**（外层记日志 / 内层干活） | 单层写法里那几条提前返回会把尾部的记日志跳过，而"为什么没动手"恰恰最需要留痕 |
| 启动维护排在恢复弹窗**之后**（200 ms → 1000 ms） | 先弹窗后维护，用户的感觉是"程序立刻就在问我"，而不是"卡了一下才问" |
| 测试夹具的故障注入只走模块属性 | `file_transfer.py` 里**不留任何测试专用分支** |

---

## 4. 回滚开关清单

全部是模块级常量，**改一行即可回退**：

| 开关 | 值 | 回退到什么 | 阶段 |
|---|---|---|---|
| `_UI_QUEUE_ENABLED` | `True` | worker 直接 `root.after`（单点合并通道） | 1 |
| `_STATE_DB_ENABLED` | `True` | 不用状态库（无埋点、无续传判定、无锁） | 2a |
| `_ATOMIC_WRITE_ENABLED` | `True` | 直接写目标文件（无 `.part`、无 `os.replace`） | 2b |
| `RETRY_BACKOFF_S` | `(1, 3, 9)` | 改回 `(0.5, 1.0)` + `attempts=3` 即退回旧曲线 | 2d |
| `MAX_CONSEC_FAILURES` | `50` | 调大即弱化"连续失败中止" | 2d |
| `_FTP_POOL_ENABLED` | `True` | 退回单 worker 的 `_ftp_*_worker_single` 老路径 | 3 |
| `FTP_RECONNECT_BACKOFF_S` / `ATTEMPTS` | `(1,3,9)` / `4` | 缩短/减少重连重放 | 3 |
| `FTP_TASK_QUEUE_MAXSIZE` | `1000` | 调大即放松背压（内存换吞吐） | 3/4 |
| `FTP_SCAN_LOG_EVERY` | `5000` | 扫描期心跳日志的粒度 | 4 |
| `UPLOAD_RESUME_ENABLED` | `True` | 上传路径退回"不做跳过判定"（阶段 2c 的行为） | 5-1 |
| `UPLOAD_PART_RECLAIM_ENABLED` | `True` | 不碰服务器上的任何 `.part` | 5-3 |
| `UPLOAD_PART_RECLAIM_DAYS` | `7` | 年龄阈值；调大=更保守 | 5-3 |
| `DB_MAINT_ENABLED` | `True` | 启动时不做库维护 | 5-4 |
| `DB_MAINT_MIN_ROWS` | `1000000` | 行数阈值，调大即降低触发频率 | 5-4 |
| `DB_PRUNE_AFTER_DAYS` | `730` | 清理年龄阈值，调大=更保守 | 5-4 |
| `C_UI_THEME` | `"cosmo"` | 换主题名即换肤（**只能用 1.20.4 的名字空间**，见 §7.7.2；写错=启动即崩） | C1 |

其余可调参数（同样是模块级常量，改一行生效）：

* **路径类**：`CONFIG_FILE`（FTP 配置 JSON）、`STATE_DB_FILE`（状态库），两者都在 `~` 下。
* **状态库时序**：`DB_SCHEMA_VERSION=1`、`DB_HEARTBEAT_INTERVAL_S=10`、`DB_STALE_AFTER_S=30`、
  `DB_BATCH_SIZE=200`、`DB_COMMIT_INTERVAL_S=1.0`、`DB_MAX_CONSEC_ERRORS=20`
  （连续写库失败到此数 → **降级为"续传能力失效"**，不是崩）。
* **UI 通道与日志聚合**：`UI_DRAIN_INTERVAL_MS=100`、`UI_DRAIN_MAX_BATCH=500`、
  `UI_QUEUE_WARN_SIZE=20000`、`LOG_BATCH_SIZE=50`、`LOG_FLUSH_INTERVAL_S=0.3`、`MAX_LOG_LINES=1000`。
* **FTP 池**：`FTP_POOL_DEFAULT_SIZE=4`、`FTP_HEALTHCHECK_IDLE_S=5.0`、`FTP_DATA_IDLE_TIMEOUT_S=30`、
  `FTP_QUIT_TIMEOUT_S=2.0`、`FTP_KNOWN_DIRS_MAX=20000`、`FTP_PROGRESS_MAX_MSGS=1000`。
* **上传 `.part`**：`UPLOAD_PART_SUFFIX=".part"`、`UPLOAD_PART_RECLAIM_MAX_DIRS=2000`、
  `UPLOAD_PART_RECLAIM_MAX_DEL=5000`。
* **库维护**：`DB_MAINT_VACUUM_ATTEMPTS=3`、`DB_MAINT_VACUUM_RETRY_S=2.0`、`DB_MAINT_DELETE_CHUNK=500`。
* **LIST 解析**：`_YEAR_AMBIGUOUS_BASE=70`（两位年份 YY ≥ 70 → 19YY，否则 20YY，覆盖 1945~2070）。

**⚠️ 有一类东西**不在** `config.py`，别来这里找**（功能C2 新增，2026-09-19）：
对话框按钮的 `bootstyle` 是**字面量**，写在 `ui_dialogs.py` 里（`primary` /
`secondary-outline` / `primary-outline`，共 7 处）。
**没有**做成 `config` 常量，这是有意的：C2 的范围是"只加 bootstyle"，
把它抽成常量属于**造一个新的配置面**，超出裁定。要换层次，直接改 `ui_dialogs.py`
那几个字面量（改完 exe 需重打包）。判据见 `_verify_feature_c2.py` 的 K2/K3/K6。

**注意**：`_STATE_DB_ENABLED` 与 `_ATOMIC_WRITE_ENABLED` 必须成对回滚（见设计决策表）。

**不是开关、但同样住在 `config.py`**（拆分时要一并交代，别当成开关去回滚）：
`_TRANSPORT_ERRNOS` / `_TRANSPORT_WINERRORS`（链路错误白名单，`frozenset`）、
`_SCHEMA_DDL`（建库 DDL 文本）、`_LIST_MONTHS` / `_LIST_UNIX_RE` / `_LIST_WIN_DIR_RE` /
`_LIST_WIN_FILE_RE`（LIST 解析资产）。以上均为**内部资产**，改动它们属于改行为，不是回滚。

**回滚的落点在哪**：第一刀之后这些名字**只在 `config.py` 里**（主模块不 re-export，见 §7.4.4），
所以"改一行即可回退"现在的落点是 **`config.py`**。改完直接跑 `.py` 立即生效；
**但 exe 需要重新打包**，否则双击的还是旧版本（见 `README_FINAL.md` 〇节）。

---

## 5. 测试套件

目录：`D:\AI\projects\transfer\_checks\`（全部纯标准库）

| 脚本 | 覆盖 | 源码里的 check 点 |
|---|---|---|
| `run_all.py` | **一条命令跑全套**（py_compile + 下面 10 个）+ 失败现场 dump + TIME_WAIT 峰值采样 | — |
| `check_stage1_ast_whitelist.py` | 类内重复方法 / AST 白名单（跨阶段不变量） | 静态审计 |
| `check_stage1_after_audit.py` | `root.after` 调用点 **15** / 函数 **9** / 线程断言引用 **8**（功能B 抬过，见 §7.6.5） | 静态审计 |
| `auto_test_stage1.py` | 本地拷贝 / 移动 / 过滤 / UI 通道 | 30 |
| `auto_test_stage2a.py` | 状态库 / 任务锁 / 跨进程抢占 | 51 |
| `auto_test_stage2b.py` | 原子落盘 / 覆盖审计 / 原子上传 | 73 |
| `auto_test_stage2c.py` | FTP mtime 采集 / 可信续传 / 崩溃续传 | 74 |
| `auto_test_stage2d.py` | 恢复弹窗 / 重传 / 连续失败中止 / 退避 | 48 |
| `auto_test_stage3.py` | 并发池 / 看门狗 / 重连重放 / 队列上限 | 92 |
| `auto_test_stage4.py` | 用例 M（流式扫描 24 条）/ N（等价 5 变体）/ **P（20 万文件验收实测）** | 48 |
| `auto_test_stage5.py` | 用例 A（上传续传／半途强杀）/ B（重传护栏）/ C（`.part` 回收）/ D（库维护 + VACUUM 实效 + 启动路径端到端） | 64 |
| `mini_ftp.py` | 自写极简 FTP 服务器（故障注入旋钮见模块 docstring） | — |
| `_probe_maint_sqlite.py` | 一次性探针：WAL 下 VACUUM 的实效 / 按年龄选行的 SQL / 写方持事务时的锁行为 | 探针 |
| `_probe_2b_window.py` | 一次性探针：人为造出"库文件已在、表还没建"的建库窗口，钉 `q()/qa()` 的收敛判据与 `run_to_kill` 的收尸 | 探针 |
| `_probe_2b_open.py` | 一次性探针：回归 #5 期间重放 stage2b 用例 A 开场 —— 它**没能复现**那次红，留档是为了记住"单跑不复现"这件事本身 | 探针 |
| `_probe_marquee.py` / `_probe_g_flake.py` | 一次性探针：跑马灯动画不经 `progress.configure` / 旁路抓"整跑才偶发的单点失败" | 探针 |
| `_verify_feature_a.py` / `_smoke_feature_a.py` | **功能阶段（不在常驻回归里）**：功能A 的验收 27 条 / 冒烟 17 条（跨进程真持久化） | 44 |
| `_verify_feature_b.py` / `_smoke_feature_b.py` | **功能阶段（不在常驻回归里）**：功能B 的验收 51 条（算术/格式/状态/布局）/ 冒烟 17 条（真传 2000 个文件逐字节对账） | 68 |
| `_verify_feature_c1.py` | **功能阶段（不在常驻回归里）**：功能C1 换肤验收 39 条。**不截图、不肉眼看** —— 去问控件自己"你的样式叫什么 / 你的菜单里有几项 / 你绑在哪个 Tcl 解释器上"，专门挡换肤特有的**静默失败** | 39 |
| `_verify_exe_c1.py` | **功能阶段（不在常驻回归里）**：**打包后的 exe** 跑完整 100 文件传输，17 条断言（E1~E17）。靠 `USERPROFILE` 把 exe 的三个家目录文件全关进 `_artifacts\exe_c1\home\`。**5/5 复跑 PASS**，五轮写坏的根因见 §7.7.8 | 17 |
| `_probe_exe_rect.py` | 一次性探针：量 exe 窗口的**两套坐标系**（虚拟 vs 物理像素）、**exe 自己是否声明 DPI 感知**（结论：不感知）、以及**窗口被遮挡会让截图失效** | 探针 |
| `_verify_feature_c2.py` | **功能阶段（不在常驻回归里）**：功能C2 对话框按钮层次验收 **22 条**。核心判据 K2/K3 是"**底色 == 主题主色的按钮恰好 1 个**"（改前 3 个 = 三蓝一片），配 K1/K5/K13 三条阳性对照；K7/K9 用**改前冻结值**钉"文字 + 顺序 + `pack side` 没变" | 22 |
| `_probe_c2_fit.py` | 一次性探针：两个对话框按钮的**几何与配色**（改前 / 改后各跑一次）。改前实测 —— 设置框 3 个按钮**全是**主色 `#2780e3`、76×26、内容 266×316（余量 44px） | 探针 |
| `_probe_c2_shots.py` | 一次性探针：C2 改前/改后**截图**（产物流向 `_nightly\c2_dialog_shots\`，**不能落 `_artifacts\`** —— 那里每轮回归开头就被清空）。"改前"那张**自证过**：复原值必须逐个等于真实改前代码的冻结值，否则 `exit(1)` 不出图 | 探针 |
| `_verify_exe_c2.py` | **功能阶段（不在常驻回归里）**：**打包后 exe 里装的确实是 C2 的代码** + 启动验证，**14 条**。用 PyInstaller 的归档读取器从 onefile 的 exe 里取出编译后的 `ui_dialogs`，在里面找 C2 的签名 `bootstyle`；**A7 是配对阳性对照**（同一方法对着改前那个 exe 跑，要求搜不到）。见 §7.8.8 | 14 |
| `_probe_multisrc_skip.py` | **侦察（不是验收，不判产品对错）**：D 的只读探针 —— 多源同名文件会不会**静默漏传**。5 个场景 × 前/后对照，**32 条判据**。初版 31 PASS / 1 FAIL（FAIL 与结论无关），按裁定①修正收尾后 **32/32 PASS、exit=0**，**断言一条未动**且实质结论逐条比对相同（见 §7.9.4）。临时目录 + 探针私有状态库；用户真实数据由 P0-a/P0-b 守着 | 32 |
| `_probe_vardel_isolate.py` | **诊断**：把上面那条 Z3 的 `Variable.__del__` Traceback 缩到"哪个场景产生的"。做法是导入探针模块、替换 `SCENARIOS` 再调 `main()`，**探针文件一个字不改**。结论：单场景 0 次 / 多场景恒 8 次 | 诊断 |
| `_probe_d1_rows.py` | **D-1 第 0 步（已跑通，5 条守卫判据全绿）**：**实测**源路径区换 `Listbox(height=1/2/3)` 之后 `main.winfo_reqheight()` 的真实变化，与 660 的余量对比 → **建议新窗口尺寸**。做法是**换掉真控件**再量（不是另搭架子 —— 需求高是**整行取最大**，那一行本来就被两个 33px 的按钮顶着），每次换完**再换回去量一次**（R1 复位判据）。⚠️ 实测出两条会改变设计的事实：**`ttkbootstrap` 1.20.4 没有 `Listbox`**、**宽度余量 255px 根本不是问题**。见 §7.9.6 | 探针 |
| `_probe_d1_green.py` | **D-1 步 2+3 的转绿证据（36/36 PASS，exit=0）**：拿**生产代码**把新 schema 的每条路走一遍 —— G1 新库 7 项／G2 两源同名各占一行／G3 v1→v2 迁移 13 项（含 **老行回填 → 续传仍生效不重传**、回填不上的落空串 → 宁可重传、**备份是迁移前的形状**、可重入）／G4 迁移失败 7 项（版本仍 1、主键仍 v1 单列 = **DDL 整体回滚**、数据没少、**修好后重试成功**）／G5 `maintenance` 不误删同名别的源。**不依赖回归**（`run_all.py` 的 18 项不含它）。产物落 `_checks\_artifacts\`。见 §7.9.7 | 36 |

* **静态审计组**（在 `run_all.SUITES` 里，上表不逐条列）：
  | 脚本 | 钉住的不变量 | 阳性对照 |
  |---|---|---|
  | `check_stage1_ast_whitelist.py` | 类内重复方法 / 跨阶段 AST 白名单 | — |
  | `check_stage1_after_audit.py` | `root.after` 调用点 / 函数 / 线程断言引用 | — |
  | `check_home_paths.py` | 生产模块里**不许硬编码家目录**（改道隔离的前提） | 12 条合成样本 |
  | `check_sandbox_entry.py` | `_checks\*.py` 必须从 `_sandbox` 拿沙箱环境 | 6 条（含 2 条反向） |
  | `check_archive_guard.py` | **`rmtree` 不许碰到归档根** `D:\dcm_test\_archive` | 10 条（含 3 条反向）+ 3 条真删实验 |

  ⚠️ 后三条是**同一类**东西：把"我记得别那样写"换成"机器每轮替你查一遍"。
  它们失效的症状都是**没有症状**（家目录被动了 / 归档被删了，都不会报错），
  所以必须由机器管，不能由记性管。

* **铁律**：每改必跑全量，不许只跑当阶段 —— 见 `README.md`（拿一次真实事故换来的：2d 加了 `root.after` 而只跑了 2d 的回归，静态审计红着过了两个阶段）。
* **被中断的回归会污染下一轮**：残留子进程占着状态库 → 下一轮大面积假红（`WinError 32` / "已有任务在运行"），看着像代码坏了其实一行没动。判别与处置见 `README.md`「被中断的运行会污染下一轮」；**这轮的红不要改断言**。
* **同一副景象还有第二个来源**（回归 #5 实测）：夹具自己的**建库窗口**也会先崩一个用例、再把后面几个拖成"库被占用"。两者症状一样、根因不同 —— 顺着后面的 `WinError 32` 去清残留进程会治错地方，要先看**最上面那一个**报的是什么。见 `README.md`「『库文件在』不等于『表已建好』」。
* **阳性对照台账**在 `README.md`：每个关键判据都配了突变开关，改坏必须变红。新增判据要一并补对照。
* **断言纪律**：不许放水（改宽断言），只许"基线更新"（改 EXPECT_* 常量并写清理由）。阳性对照的断言只钉**必然结果**，不钉伤害形态。
* 以 `_probe_` 开头的是一次性探针（不是回归项），留档是为了结论可复查。**阶段6 逐条定案：五个全部保留**，理由与清单见 `README.md`「五个探针的去留」。
* **阶段6 已删除的脚手架与残渣**：`T5_CASES` 子集开关、`_checks\` 下 11 个调试残渣与 `__pycache__`、`D:\dcm_test\` 下 9 个阶段 5 测试树。清单与理由见 §7.1。

---

## 6. 已知边界（不是 bug，是**已知且接受**的）

| 边界 | 说明 | 留给 |
|---|---|---|
| 远端 `.part` 回收只在**任务启动时**跑一次 | 不挂在收尾，因为崩溃/强杀时根本没有"收尾"这一步；年龄阈值 7 天远大于一次任务的时长，所以不会误删本窗口刚写的 | 已定（5-3） |
| `.part` 回收只认 `remote_base` 往下、且**读得到 mtime** 的 | 读不到 mtime 的一律跳过并在日志里报数——宁可留着占点空间，不可误删别人的数据 | 已定（5-3） |
| 上传路径续传**只跳过、不校验内容** | 判据与下载侧完全一致（size + mtime + 精度）；核心风险面（同大小不同片）由精度判定兜住 | 已定（5-1） |
| 库维护**只清本地目标的 done 行**，远端一律保留 | 上传任务的 `dst_path` 是 FTP 路径，启动时刻无法核实；为清理去连一次服务器是本末倒置 | 已定（5-4） |
| 库维护与"启动后立刻开始的传输"有**窄窗口重叠** | 行数 >100 万才会触发，VACUUM 期间另一侧若正好调 `claim_task`/`abort_task`，可能撞上 `database is locked`（busy_timeout 5 s 内没等到）→ 弹一次"无法启动状态库任务"或记一条"放弃上次任务失败"的警告。**不会坏数据**，重试即可；停 30 s 后陈旧锁自然释放 | **已裁定**（5-6）：同意现状；后续以独立线程避让机制解决，见 §7.3 技术债 T2 |
| `.part` 回收与库维护都**不设进度条** | 都是后台顺手做的事，只在日志区出一行；出错也只记一行，绝不弹窗打断正在进行的传输 | 已定（5-3/5-4） |
| 扫描期被停止时 `total_seen` = **已派发数** | 不是"扫到的总数"（那个数不存在）；不写 0，因为 0 与"真的一无所有"分不开 | 已定 |
| LIST（非 MLSD）的时间带服务器时区偏移 | 恒定偏移下判定不受影响，但本地 mtime ≠ 远端真实 mtime | 已定（§4.3） |
| 跑马灯期间 `progress["value"]` 在动 | 动画走 Tk 内部 `set`，不经过 Python 层 `configure`；极小的竞态窗口里一条进度消息可能被单调钳制丢掉（无害，心跳会补） | 已定 |
| 同名文件跨目录 | `filename` 主键 → 规划阶段就要处理同名（阶段 1 用例 G4 的朴素扁平化就是踩这个） | 已定 |
| 一次任务多占一条 FTP 连接 | 池外扫描连接（池 size == worker 数 + 1 条扫描连接） | 已定（换掉死锁） |
| `FTP_KNOWN_DIRS_MAX=20000` | 远端目录缓存上限，超过后不再缓存（重复 MKD 无副作用） | 已定 |
| localhost 临时端口天花板 | 被测程序与 mini FTP 同机时一次下载占 ~4 个临时端口，本机 ~3800 个文件即耗尽 → `WinError 10048`。**这是本机 TCP 栈的容量，不是被测代码的问题**（真实环境服务器在对面，一次下载只占 1 个） | 测试环境 |
| 20 万文件测试树常驻 | `D:\dcm_test\perf_200k_ftp`（200 目录 × 1000 个**空**文件）；用例 P 幂等复用，要清直接删目录（下次会重建） | 测试环境 |
| 主模块仍是**单文件 4462 行**的上帝对象 | 第一刀只抽走了常量与纯工具；`transfer_core` 等后续拆分**按用户裁定不做**（§8.2）。这是**已知且接受的结构余额**，不是遗漏 | **已裁定**（2026-09-18 收工） |
| 失败清单的落盘目录按「exe 目录 → 脚本目录 → 当前工作目录」逐级兜底 | 用户跑程序时清单**就该在程序旁边**（这个语义是对的）；但**测试跑时必须重定向**到 `_checks\_artifacts\`，否则每轮回归往项目根堆一批（曾堆到 **149 个**）。测试侧隔离见 §7.4.6 | 已定（2026-09-18） |
| `schtasks /Z` 与 `/SC ONCE` **不兼容**（实测） | 带 `/Z`（"任务结束后自删"的加固参数）注册一次性任务被系统顶回：`错误: 任务 XML 缺少个所需元素或属性。(40,4):EndBoundary:`。**失败发生在建任务之前** —— 系统里不留半成品任务。代码的处置是"先带 `/Z` 试 → 失败退回不带 `/Z` 重试 → 原文记录 → `Z_IS_DOUBLE_INSURANCE=False`"，即回到授权书写的主机制（任务自删），**不是绕过授权**。事后看：自删实测 rc=0、130 秒内任务消失，`/Z` 是冗余不是必需。⚠️ 若将来改用 `/SC DAILY`，`/Z` 是否兼容**没测过**。详见 `_checks\_nightly\28_step_schtasks_selftest.md` | **已裁定**（阶段四，任务3）：记录为已知边界，**不修** |
| `/SC DAILY` / `/SC WEEKLY` **没有实机注册证据** | 只有 `/SC ONCE` 在真实计划任务程序里跑通了"注册 → 唤起 → 自删"全程。DAILY/WEEKLY 走的是 Tab3 注册路径里**同一段代码**，行为验收（`_verify_schedule_tab.py`）覆盖了命令行往返与参数白名单，但"系统真的会在那个时刻唤起"这件事**只有 ONCE 有实机证据**。另：自清理依赖任务**成功被唤起** —— 机器在触发时刻关机/休眠时，任务会留到下次开机（本次实测不涉及该场景） | **已裁定**（阶段四，任务3）：记录为已知边界，**不补实机注册**（那会真的往用户系统里写计划任务，触犯"不注册任何计划任务"） |
| 源路径区滚动条**不可拖时不会变灰**（**做不到，不是没做**） | 裁定② 的验收项里有一条「1~3 个源时滚动条显示为灰色（不可拖）」。**实测证伪**：`tk.Scrollbar` 与 `ttk.Scrollbar` **都没有 `state` 选项**，`configure(state="disabled")` 直接抛 `TclError`。**行为上等价** —— 3 个源时 `yview` 恒为 `(0.0, 1.0)`，拖到底也不动（I7 实测），与"灰掉"对用户是同一件事，**只差一个视觉提示**。要做出提示就得自绘控件 = **改 UI 布局**（硬约束 6），故**没有自己想办法去实现**。详见 §7.11 四 | **已裁定**（2026-09-19）：不做 |
| **P1 预取与"重叠源根"**：同一路径被另一个**重叠**源根最后写过时，按 `src_root` 取数的快照里没有那一行 ⇒ 判「不跳过」（**重传**），而逐文件查库判「跳过」 | 方向**安全**（多传一次；下一次 `mark_done` 会把 `src_root` 改写过来 —— 自愈），但确实是一处**不等价**。已变成可执行判据（`_verify_p1_prefetch.py` **C3**：只许更严、不许更宽）。要精确等价得把取数条件改成**路径前缀匹配** ⇒ 牺牲"按源摊分内存"，**不做**。见 `_checks\_nightly\49_p1_prefetch.md` §九-1 | **已裁定**（2026-09-21 裁定一范围内）：接受，记为已知边界 |
| **P1 的门槛余量只有 13.5 MB（7%）** | 实测进程峰值 186.5 MB / 门槛 200 MB（界面已起 + dict + 两项持有）。字段增多、`dst_path` 变长、并发源变多都会吃掉它 | 真吃掉了就**重跑测量脚本**（`_probe_p1_prefetch.py`）再判，不"感觉还行" |
| **`files` 表没有 `src_root` 索引** ⇒ P1 的预取 SELECT 走**全表扫** | 只影响**建表墙钟**（实测 8 源 20 万行 0.076 s），不影响内存。加索引 = **动 schema**（硬约束 2），本轮不做 | 留待将来 |
| P1 落地的**重传路径不预取** | `_retry_failed` 不过 `_launch_source`，已显式清空快照 ⇒ 重传仍是逐文件查库（正确、稍慢）。预取的收益远小于"拿错源的记录"的风险 | 已定（设计选择） |

---

## 7. 技术债与后续迭代

### 7.1 阶段 6 归档：清理 + 收尾（**已完成**）

| 项 | 处置 |
|---|---|
| `_checks\last_failure\` | 清空（本轮全绿后本就是空的）；**目录保留**，`run_all.py` 每轮开始清空、失败时写入 |
| `D:\dcm_test\` 阶段 5 测试树 | **删除 9 个目录**：`src_5_up` `ftp_5_updst` `src_5_kill` `ftp_5_killdst` `src_5_retry` `dst_5_retry` `src_5_part` `ftp_5_part` `dst_5_maint`（219 个文件）。删前已确认它们**全部只被 `auto_test_stage5.py` 引用**，套件幂等，下次跑会重建 |
| `_checks\` 下的调试残渣 | **删除 11 个**：`_grep2a.py`、`_2c_I.log`、`_3_full.txt`、`_final_counts.log`、`_regress_{2a,2b,2c,final,s1}.log`、`transfer_failed_20260917_{214849,214850}.log`（后两个是**阶段 2d 用例 T 的注入失败日志**，非真故障，且每次跑回归都会重新生成）+ `__pycache__` |
| **保留**：`_design_*.md` / `_transcript_*.md` | 阶段 1~2a 的设计文档与对话记录（约 320 KB）。**属历史资产，不是残渣**，未经用户指示不动 |
| `T5_CASES` 子集开关 | **删除**。它是"边实现边加用例"时期的脚手架，四项落地后存在理由消失；而"可以跳过用例"的开关本身是对断言的威胁。单用例调试用 `--case X`。**现在唯一路径是"跑全部"**，见 `README.md` |
| 一次性探针（6 个） | **全部保留**，去留逐条定案见 `README.md`「六个探针的去留」。留的是"当时为什么这么判断"，不是结论 |

**清理后的三次回归**（都跑在"测试树已被删、由套件幂等重建"的前提下）：

| 轮次 | 覆盖什么 | 结果 |
|---|---|---|
| **#7** | 清理本身（9 个测试树 + 11 个残渣 + `T5_CASES` 移除） | **12/12 PASS**，10.2 分钟，`TIME_WAIT` 5855 |
| **#8** | **权威**：#7 期间改过 6 个套件的报错文案，混合版本不作数 | **12/12 PASS**，11.1 分钟，`TIME_WAIT` 5843 |
| **#9** | **两项前置条件**（静态审计多文件改造 + 注入点迁移与守护），全套件含新增的 `check_injection_points.py` | **12/12 PASS**，11.5 分钟，`TIME_WAIT` 6071 |
| **#10** | 第一刀 apply 之后（13 脚本，含 `_verify_split.py` / `_check_anchor_shift.py`） | **红**：`2a` 与 `2c` 各一处失败。**两处都在测试侧，生产代码零改动** —— 见 §7.4.5 |
| **#11** | 修完 #10 的两处之后 | **红**：`2b-A` 建库窗口守卫漏判（**与第一刀无关的潜伏 flake**，见 §7.4.5 失败三） |
| **#12** | **权威**：三处修完之后 | **15/15 PASS**，11.2 分钟，`TIME_WAIT` **5828**（上限 16384） |
| **#13** | 收工定版第一跑（**无任何代码改动**，纯复跑） | **红**：`stage3-G4` 阳性对照假红。**生产代码零改动、mtime 恒定**；红的是**对照自身的复现能力** —— 见 §7.4.6 失败一 |
| **#14** | 产物隔离 + G4 加固之后 | **红**：两处，**都是这一轮改动自己引入的**，且**都被守护当场拦下**（`check_injection_points` R1、新加的产物污染检查）—— 见 §7.4.6 失败二 |
| **#15** | **定版（收工）**：上两轮修完之后 | **15/15 PASS**，11.1 分钟，`TIME_WAIT` **5925**，**产物污染 PASS**（根目录零残渣，6 个产物全在 `_checks\_artifacts\`） |
| **原始日志已归档** | `_regression10/11/12.txt`（合计 8.3 KB）**已删除** | 浓缩为 `_checks\_regression_history.md`：**六次红**的原因、修法要点、真发现，细节仍指向本文件 §7.4.5 / §7.4.6。**归档不等于抹掉** —— 见下方两段引述 |

> **#10/#11 为什么值得留在表里而不是抹掉** —— 两轮红里**没有一处是生产代码错**，
> 但每一处都真实消耗了一轮 11 分钟，且第二处的根因（`executescript` 逐条 autocommit
> 的中间态）**至少红过第二次**。把"红的这两轮是什么、为什么"写下来，
> 比只留一个 #12 全绿有用得多。详见 §7.4.5。

> **#9 证明什么、不证明什么** —— 这一点必须说清楚，否则容易把"全绿"当成"守护有效"：
> * **它证明的是零差异**：23 处注入点从裸赋值切到 `knobs.inject()` 之后，**行为完全等价**，
>   没有一个用例的表现发生变化。这是替换正确性的证据。
> * **它不能证明守护会拦人** —— 因为守护在正常情况下**本来就不该触发**，全绿是它的
>   预期状态。守护的有效性由另外两处独立证据负责：`check_injection_points.py` 的三条规则
>   各跑过一次阳性对照（临时对照文件，用完即删），`_probe_knobs.py` 五项必然失败的阴性
>   对照 + 一项对照组。**两类证据不能互相替代。**

> 为什么跑两遍：`run_all.py` 用 `subprocess` 逐个起套件，**每个套件在启动时才读脚本文件**。
> #7 跑到一半时我在改另外几个套件的文案，于是它前半段跑旧版、后半段跑新版 —— 改动只是
> 报错字符串、逻辑零影响，但**混合版本不具备权威性**。乱改在跑的东西是纪律问题，
> 代价是重跑一遍，这个代价该付。**自纠的结论：别在回归跑着的时候改文件，哪怕只是文案。**

### 7.2 用户裁定（2026-09-18，阶段 5 简报答复）

* **自主决策 1~6 全部事后追认**，其中 #4（VACUUM 失败不上抛、只记 `vacuum_error`）被明确肯定：不能因为空间回收失败而谎报整体维护失败。
* **T1 阶段 2a 任务锁 UX 缺口 → 暂时不改**。测试侧用 `wait_task_stale()` 绕过是当前唯一稳妥方案，保持阶段 2a 已确认的设计；该项作为技术债，**后续架构解耦后再议**。
* **T2 库维护与启动传输的窄窗口重叠 → 同意现状**（>100 万行才触发、不坏数据、重试即可），进入后续阶段前记录在案，**后续通过独立线程避让机制解决**。
* **重构纪律**：**严禁**现在强行拆分生产代码 —— 有全绿测试护城河，强行重构会引入不可控的时序 Bug。先完成阶段 6 收尾，再专门安排重构迭代。

### 7.3 技术债列表

| # | 债 | 现状 | 触发条件 / 影响面 |
|---|---|---|---|
| **T1** | 阶段 2a 任务锁的 UX 缺口（恢复弹窗选「继续」→ 回填 → 点「开始传输」，距上次崩溃 <30 s 会被陈旧心跳挡下，用户看到一次"已有任务在运行"的警告） | **不改**，测试侧 `wait_task_stale()` 绕过 | 只在"崩溃后 30 秒内立刻恢复"这一窄窗口出现；**不丢数据**，等 30 s 再点即可。**与 T3 合并处理**（同一处时序耦合） |
| **T2** | 库维护 VACUUM 与"启动后立刻开始的传输"的窄窗口重叠（`database is locked`） | **接受现状**：重试即可，不坏数据 | 库 >100 万行才触发。**解法方向已定：独立线程避让机制** |
| **T3** | `file_transfer.py` 单文件 **4922 行**的**上帝对象**结构 —— 当前不少死锁隐患、锁冲突与竞态条件的根源 | **已收口**：第一刀抽走常量与纯工具（**4922 → 4462 行**，见 §7.4.4）后**按用户裁定停下**，第二刀不做。余额**已知且接受** | 见 §7.4 与 §8.2 —— **重启入口在 §8.3** |
| **T4** | **窗口高度超载 —— `Text(height=8)` 从来没兑现过**。`main` 需要 567 px（功能A 之前）而窗口只给 480 px，唯一带 `weight=1` 的日志区承担全部缺口，实测只有 **61 px ≈ 3.5 行** | **已修两次**：①（2026-09-19 裁定选 4）680x520 → **880x620**，日志区 **125 px**；②**功能C1 换肤又把它撬动了**（`main` 需高 603 → **639**，620 会让 L8 变红）→ 加高到 **880x640**，日志区 **151 px**。详见 **§7.7** | **根没拔**：尺寸仍是**人肉量出来的常数**，不是按实际字体算的。C1 就是第四次证明这一点 —— 换主题=换字体=换行高，**余量从 17px 掉到 1px**（§7.7 第五节）。谁再往界面里加一行（或再换一次字体/主题），缺口照样**全部**落在日志区身上 —— 而 `resizable(False, False)` 意味着用户自己拉不动。**量的方法记在** `_checks\_verify_feature_a.py` 的 `check_layout`（注意：`main.winfo_reqheight()` 才是对的，各行 `reqheight` 的算术和会漏掉 pady，方向正好反过来） |
| **T5** | 全套件的 ux 状态文件落点 | **已修**（2026-09-19）：`load_module()` 里按 pid 重定向到 `_artifacts\` 并加载时删除。修之前测试会读写**用户家目录**的 `~\.ftp_transfer_ux.json` | 同类风险：**任何**落点在家目录的新文件，`run_all.py` 的产物污染扫描**都扫不到**（它只扫项目根）。加新文件时要想一遍这件事 |
| **T6** | **续传判定暗含一个从没写下来的前提：「一个任务一个源根 ⇒ 文件名在任务内唯一」。** `get_file_state` 只按**裸文件名**查库（`state_db.py:285`，`src_path` 在库里但查找时不用），`_should_skip` 的五道关全靠这个前提才成立 | **现状无害**：当前架构**确实**是每任务一个源根，所以前提成立。**但它不在代码里、不在 schema 里、也不在任何注释里** | **谁要是造出"一个任务里出现两个同文件名的源"，这里立刻变成静默数据丢失**：两个源目录各有一个 `S001/I000001.dcm` 且大小/mtime 相同（DICOM 场景极常见，代码自己在 `file_transfer.py:871` 写着"同大小文件极常见"），第二个会被判成"已传过"而**跳过**，界面报成功。**功能D（多选源）会直接踩中它** —— 详见 `_checks\_nightly\06_prep_D.md` 第三节。修法要动 schema（撞硬约束 7），**必须先拍板** |

### 7.4 模块解耦重构（**第一刀「抽 config」已完成**；**第二刀同一天先裁定不做、后又重启并完成**，见 §7.4.7 / §7.4.8 / §8.2，2026-09-18）

**目标边界**（五个模块，按用户指定）：

```
config            常量与开关（最底层，谁都能依赖它，它不依赖任何业务模块）
transfer_core     传输主流程
db_state          状态库（TransferStateDB / 任务锁 / 维护）
maintenance_worker 后台线程（扫描 / .part 回收 / 库维护）
app_bootstrapper  FileTransferApp 启动与装配
```

**剥离顺序（用户指定）**：先抽**底层工具与常量** → 再抽 **DB 状态** → 最后抽**后台线程**。

**进度**：① `config` ✅（2026-09-18，见 **§7.4.4** 与 **§7.4.5**；
**验收：回归 #12 = 15/15 PASS，TIME_WAIT 5828**）→ ② 见下面的「计划变更」。

> **计划变更（2026-09-18 当天，用户重新立项）**：新计划是 **7 步**，
> 与本节下面 ②~⑤ 的切法**不是同一套**。新计划第 ① 步 = 抽 `ui_dialogs`
> （**已完成**，记录见 **§7.4.7 / §7.4.8**），之后依次是
> `ftp_client` → `state_db` → 换 ttkbootstrap + 界面美化 → 记住上次路径 + 日志导出按钮
> → 实时速度显示 → 本地源多选。
>
> **下面这行 ②~⑤ 是旧计划，保留作历史，开工时别照着它走。**
> 旧计划对四个模块的**边界定义**（本节上面的「目标边界」「剥离顺序」）仍然有效，
> 被取代的只是顺序与粒度。**`transfer_core` 至今没动。**
>
> 旧进度行（历史）：`② transfer_core ⬜ → ③ db_state ⬜ → ④ maintenance_worker ⬜ → ⑤ app_bootstrapper ⬜`

**第一刀已收口**：#10/#11 两轮红全部查清（**无一例是生产代码错**，全在测试侧与探针侧），
修完后的 #12 全绿。红→绿的完整过程见 **§7.4.5**，别只记结论。

（下面 §7.4.1~§7.4.3 三节的标题都写着"生产代码未动" —— 那是**写下它们那一刻**的状态，
是对前置条件本身的记录，**不是当前状态**。当前状态看 §7.4.4 的进度行。）

**硬约束**：

* **严禁循环依赖**（用户逐字要求）。依赖方向必须是单向的：
  `app_bootstrapper → maintenance_worker → transfer_core → db_state → config`，
  底层模块**永不 import 上层**。装配（谁把谁接起来）全部留在 `app_bootstrapper`。
* **每一步都要全量回归全绿**，不许"拆完再一起验"。参照阶段 5 铁律：跨阶段不变量最容易
  被局部改动打破，而它们不在"当阶段"的视野里。
* 解耦完成后回到 **T1/T2**（两者都是时序耦合，正是这次解耦要处理的那类问题）。

#### 7.4.1 前置条件：静态审计的多文件改造（**已完成**，2026-09-18，生产代码未动）

**问题**：两个静态脚本（`check_stage1_after_audit.py` / `check_stage1_ast_whitelist.py`）
都把**扫描范围硬编码成单个文件**（`DEFAULT_TARGET = file_transfer.py`），而它们断言的是
**全局不变量**（`root.after` 调用点 11 处 / 涉及函数 7 个 / 线程断言引用 7 处）。
一拆分，不变量就散进多个文件，脚本只看得见其中一部分 → 计数变小 → 红。

**最阴险的地方**：红的表现是"11 变 10"，而 `README.md` 恰好**允许**"基线更新"（改
`EXPECT_*` 常量并写清理由，与"放水"相对）。于是最顺手的处置就是把常量改成 10 ——
而这个动作会把那处调用点**永久移出审计视野**。**"基线更新"这条纪律在拆分场景下会反过来咬人。**

**三步方案**：

1. **多文件扫描**：`DEFAULT_TARGETS` 由单个路径改为路径列表，也接受传一个目录
   （扫其下 `*.py`，排除 `_checks`）。**默认值仍只含 `file_transfer.py`** —— 改完必须跑出
   **11 / 7 / 7，零差异**，这一步才算通过（它自己也要能被验证）。
2. **同一步里补上模块级函数**：现在的遍历只有 `ClassDef → 函数`，**模块级函数里的
   `after` 调用点完全不可见**。缺口今天就在：把一处调用点挪进模块级函数，计数 11 → 10，
   而脚本只会说"数字不符"，**看不出少的是哪一处**。补上后统一命名口径 ——
   类内 `Class.method`，模块级 `模块名::func`。
3. **每一刀剥离之后**：把新模块路径加进 `DEFAULT_TARGETS` → 重跑静态 → **数字必须一个字
   不变** → 再跑全量回归 → 全绿才进下一刀。

**冻结纪律**：解耦迭代期间 `EXPECT_AFTER_CALLS` / `EXPECT_AFTER_FUNCS` /
`EXPECT_ASSERT_REFS` **冻结**。任何修改都要先回答"**这个不变量本身该不该变**"，
而不是"拆分让它变了"。**施工尺是数字守恒，不是数字好看。**

**留档锚点**：开工前先跑一次，把 11/7/7 连同**全部调用点的行号清单**存进本文件
（脚本本来就打印行号）。之后每一刀逐行比对，而不是只看总数 —— 总数守恒但**位置对调**
（A 处消失、B 处冒出来）同样是事故。

**实施结果（三步全部落地，零差异）**：

* 两个脚本均改为 `DEFAULT_TARGETS` 列表 + `resolve_targets(argv)`（可传文件或目录，
  目录展开时跳过 `SKIP_DIRS`）+ `iter_functions()` 走模块级函数（限定名 `模块名::func`）。
  白名单查表用 `_method_name(qname)` 从限定名取方法名，**模块级函数必然查不到 → 默认 BAD**
  （有意的从严：真要在模块级函数里调度 `after`，必须回来显式加白名单并说明线程归属）。
* 验证：默认模式 **11/7/7 PASS**（与改造前逐字相同）；目录模式也是 11/7/7（`_checks` 被正确跳过）；
  两个脚本各做了一次**模块级阳性对照** —— 造一个含模块级 `root.after` 的临时文件，
  确认它被扫出、且被判 BAD；对照文件用完即删。
* `check_stage1_after_audit.py` 顶部那串"阶段3 的行号"已整体漂移（阶段4/5 增删过代码），
  已在脚本里就地标注：**判断内容仍成立，但那串数字不能当锚点**。

**解耦迭代的起点锚点（2026-09-18 实测，`RESULT: PASS`）**：

```
root.after / root.after_cancel 调用点（11 处 / 7 个函数）
  2239  FileTransferApp.__init__                 after
  2244  FileTransferApp.__init__                 after
  2251  FileTransferApp.__init__                 after
  4304  FileTransferApp._post_ui                 after
  4343  FileTransferApp._drain_ui_queue          after
  4345  FileTransferApp._drain_ui_queue          after
  4442  FileTransferApp._start_progress_poll     after_cancel
  4446  FileTransferApp._start_progress_poll     after
  4513  FileTransferApp._poll_progress           after
  4542  FileTransferApp._threadsafe_log          after
  4866  FileTransferApp._transfer_finished       after_cancel

_DEBUG_UI_THREAD_ASSERT（常量 1 + 引用 7）
    33  <常量定义>
  4318  FileTransferApp._drain_ui_queue
  4386  FileTransferApp._set_progress_range
  4407  FileTransferApp._set_progress_marquee
  4437  FileTransferApp._start_progress_poll
  4455  FileTransferApp._on_progress_msg
  4508  FileTransferApp._poll_progress
  4521  FileTransferApp._update_log
```

**每一刀之后拿这份清单逐行比对**，不是只看总数。

#### 7.4.2 测试侧最大的工作量：突变注入点要跟着搬家

`auto_test_stage*.py` 的故障注入全是 `mod.XXX = ...`。拆分后 `mod` 指向哪个模块会变，
所有注入点都要重新指向。

**风险形态（既有陷阱的新变种）**：`README.md` 记过"突变打在不存在的属性名上 → 静默失效、
永远绿"。拆分带来的是**属性名对、模块错** —— 给 `mod` 凭空造了个属性，而生产代码读的是
另一个模块里的同名常量。**症状一模一样：突变没生效，测试照样绿。**

**判别方法**：每搬完一个模块，对它相关的每个突变开关验一次"它真的改变了被测行为"
（哪怕只是打印出来看一眼）—— 这就是 README 已有的那条纪律，这里是它的第二个用武之地。

**施工顺序建议**：一次只搬一个模块、并**同步只改那个模块的注入点**，不要攒到最后一起改。

#### 7.4.3 注入点守护方案（**已落地**，2026-09-18，生产代码未动）

**先把失效机制说准** —— "模块错"不止一种错法，而它们**全都让 `hasattr` 为真、
`setattr` 成功、测试照绿**：

1. **`from X import CONST` 的副本绑定**：若 `file_transfer` 里写着
   `from transfer_core import FTP_POOL_ENABLED`，那 `file_transfer.FTP_POOL_ENABLED`
   是**独立的一份绑定**。测试改它，而生产代码读的是 `transfer_core.FTP_POOL_ENABLED`
   —— **改了个寂寞**。
2. **测试自己的 import 目标过时**：`import file_transfer as mod` 在拆分后可能指向一个
   只剩装配代码的壳，开关已经不在那里。
3. **同名属性在多处各有一份**：两边各自定义了默认值，谁也没错，就是改错了那一份。

**守护三件套**（前两件在测试进程内，第三件才端到端）：

**① 统一注入入口 `_inject(mod, name, value)`，fail-fast**
`hasattr` 为假 → 当场抛错。挡住"属性名拼错"**这一现在就存在的**旧形态
（README 记的第二种形态）。

**② 开关归属登记表**
每个突变开关登记它**定义在哪个模块**；注入时按登记表解析模块，而不是沿用测试文件顶部
那句 `import file_transfer as mod`。价值：**搬家从此是一个必须显式回答的问题** ——
把开关挪进 `db_state` 而登记表没改，注入立刻 `hasattr` 失败、当场红，而不是静默绿。

**③ runner 回吐"我实际读到的值"（端到端双验证）** —— **唯一能挡住上面第 1、3 条**的机制。
理由：那两条都发生在**测试进程**里，只有让**生产代码自己在运行时**把读到的值报回来，
才能证明注入真的走到了生产路径上。

套件已经有现成的地基（`_dump()` → `JSON_BEGIN {...} JSON_END` → 父进程正则提取），
所以追加一段即可：runner 启动后往观测块里加
`"knobs": {名字: getattr(m, 名字) …}`，父进程断言**「我注入的每个开关，回吐值必须等于
我注入的值」**。不等 → 注入没生效 → 当场红。

**④ 把"阳性对照台账"变成可执行的元测试**
`README.md` 那张台账（17 个开关 → 应红的用例）目前**只是文档**，没有任何机制保证它今天
仍然成立。建议：解耦期间每搬完一个模块，对**涉及该模块的开关**跑一次"改坏 → 确认该用例
真的红"的元测试。**不进每轮回归**（成本 ≈ 17 × 单个用例时长），只在解耦迭代的验收节点跑。

---

**实际落地形态**（`_checks/_knobs.py`，与上面方案的对应关系）：

| 方案项 | 落地物 | 与计划的差异 |
|---|---|---|
| ① 统一入口 fail-fast | `knobs.inject(名字, 值, mod=mod)` | **多了一道 `mod` 一致性校验**：`load_module()` 每次都重建模块对象，同一进程里先后加载两次会让先注入的落空 —— 又一个静默绿，计划时没预见到 |
| ② 开关归属登记表 | `KNOB_HOME`（16 项） | 拆成三张表：`KNOB_HOME`（注入点）/ `ATTR_HOME`（类与库模块引用）/ `READONLY_NAMES`（只读引用）—— 后两类是施工时才发现也要登记的 |
| ③ runner 回吐（端到端） | `knobs.report()` → 观测块 `knobs` + `ledger` 两个键；父进程 `assert_effective(rep)` | **比计划更省**：台账由 `inject()` 自动记，父进程因此**不需要知道任何业务语义**，只断言"你说注入了 X=v，读到的 X 是不是 v" |
| ④ 元测试（改坏→确认变红） | **未实施**，见下 | — |
| —（计划外新增） | `knobs.require(mod)`，挂在 `auto_test_stage1.load_module()` 上 | 所有套件、所有 runner 子进程**每次加载**都过一次冒烟检查。一处改动全覆盖 |
| —（计划外新增） | `check_injection_points.py`（静态） | 运行时守护只在**有人调用它**时生效；新加一处裸赋值就绕过去了。静态这层兜住"绕过守护"本身 |
| —（计划外新增） | `_probe_knobs.py`（五项 + 一项对照） | 守护最危险的失败形态是"看起来在检查、其实恒过"，故每一项都配必然失败的对照 |

**改造实测**（全量回归前先跑静态与探针，均 PASS）：

* 7 个套件共 **23 处模块级裸赋值**全部切到 `knobs.inject()`；`check_injection_points.py`
  的 R1（模块级裸赋值）现在恒为 **0 处**。
* **34 处类属性 / 库模块属性替换**（`mod.FileTransferApp._copy_with_retry = ...` 这类）
  **保留裸写**，只用 `ATTR_HOME` 登记 + 静态扫描兜住。**这是一处有意的偏离**：这类注入
  指向的是类对象和标准库模块本身，全局只有一份，改了一定生效；失效形式只有"取不到"→
  AttributeError，**响亮的红，不会骗人**。硬包一层 `inject_attr` 只是把同样的 `setattr`
  挪个地方，治理不了任何真问题，却要动 34 处、徒增机械替换的风险。
* R3（`mod.<H>` 取用完备性）实测 **12 个名字 / 87 处出现**，全部已登记。

**偏离说明（留给下一轮）**：

* 原计划的 ④（把 README 的阳性对照台账变成可执行的元测试）**没有实施**。理由：它验证的是
  "那条断言还有没有判别力"，与"注入点搬家后还生不生效"是两件事，成本是 17 × 单个用例时长。
  本次只做了秒级的守护自检（`_probe_knobs.py`）。**元测试仍在待办里**，属于解耦迭代的验收节点。
* `inject_attr` 这个接口**没有实现**（见上表第 2 条的理由）。若将来发现某处类替换确实需要
  按归属模块解析，再补。

**不立项**（用户 Q1 答复，仍然有效）：ETA / 剩余时间 / 速度显示；多任务队列；限速。

#### 7.4.4 第一刀：抽 `config`（**已完成**，2026-09-18）

**结果**：新建 `config.py`（**545 行**，50 个常量 + 12 个纯工具函数）；
（行数口径：按 `splitlines()` 计，与主模块 4462 同一口径。§7.4.4 初稿写的 546 是
**把两种口径混用了** —— `file_transfer.py` 结尾无换行、`config.py` 结尾有换行，
按"newline 数 +1"去量两者会各差一行。回归 #12 收口时校准。）
`file_transfer.py` **4922 → 4462 行**（少 460 行），**131 处引用**改写成 `config.XXX`。

搬走的是"**它被引用，但它自己不引用任何有状态的东西**"那一层：
`CONFIG_FILE`/`DB_MAINT_ENABLED`/`FTP_*` 等开关常量、schema DDL、LIST/MLSD 的
正则与月份表，以及 `_now_text` / `_parse_list_mtime` / `_mk_epoch` / `_walk_remote_files`
等纯函数。依赖方向**单向**：`file_transfer → config`，永不反向。

##### 架构决策：主模块**不 re-export**（用户裁定）

`file_transfer.py` 只写 `import config`，**不写** `from config import XXX`。三条理由：

1. **自我打脸风险**：`from config import DB_MAINT_ENABLED` 会**在 file_transfer 里造出一份
   独立副本**，而那正是 §7.4.3 刚造好的守护要挡的"副本绑定"。刚立完规矩第一刀就违反它。
2. **净化依赖**：不 re-export 会**强制**所有外部引用显式去 `import config`，把隐式依赖
   摊开 —— 搬迁因此"有据可查"。
3. **KNOB_HOME 的诚实性**：登记表必须如实反映物理位置，不能为图省事留在主模块。

**这条决策不能只写在文档里** —— 见下面第 4 条发现：运行时守护对它**完全无能为力**。

##### `_DEBUG_UI_THREAD_ASSERT` **显式留在原地**（有意，非遗漏）

它是 `root.after` 审计脚本按 `ast.Name`（**裸名**）扫描的 8 个引用点之一。
一旦改成 `config._DEBUG_UI_THREAD_ASSERT`，AST 节点类型变成 `Attribute`，**7 → 0**。
它属于"使用它的那个模块（UI 层）的内部安全网"，不是跨模块共享的配置
（其注释也写着"【常驻】永不移除"）。已在 `_split_to_config.py` 的 `STAY` 集合里显式记名，
免得下一刀手滑。

##### 证据链（四层，**互不共享假设**）

| 层 | 手段 | 结果 |
|---|---|---|
| ① 迁移工具自带三闸 | 函数内同名局部 / 搬走函数的外部依赖 / 每行替换可逆 | 全绿（**第 1 闸曾抓到真问题，见下**） |
| ② **独立** AST 等价 | `_verify_split.py`：产物还原 `config.X`→`X`、搬回 config 定义，与拆分前逐节点比 `ast.dump` | **75/75 顶层定义逐个相同**，19 条模块级语句顺序相同 |
| ③ 不变量守恒 | `check_stage1_after_audit.py`（已扩到 config.py）+ `_check_anchor_shift.py` | **11 / 7 / 7 逐字守恒**；19 个锚点**逐点保真**，位移整齐 **−444** |
| ④ 全量回归 | `run_all.py`（13 脚本，py_compile 两个文件） | **#12：15/15 PASS**，`TIME_WAIT` 5828。中途 #10/#11 两轮红见 §7.1 与 §7.4.5 |

②存在的理由：①的三闸**都在同一个前提里打转** —— 都相信"按 `col_offset` 切是对的"。
前提错了，三道闸会**一起错**。这不是假想：施工时确实发生了（见下）。

##### 施工中发现的四个问题（全部记录，两个是**守护自身的缺陷**）

1. **`ast` 的 `col_offset` 是 UTF-8 字节偏移，而 Python 字符串切片是字符偏移。**
   文件里大量行含中文（一个汉字 3 字节），按字符切会**整体错位** —— 而且**只在含中文的行上错**，
   纯 ASCII 行完全看不出来。第一版产物的 `config.` 被插进了 f-string 的**字符串体里**，
   而它照样能 `ast.parse` 通过。→ 改成按 bytes 切片，并补**安全闸 3**（把插入片段删掉
   必须逐字节还原原文）。含非 ASCII 的行占 6/127，正是最危险的那批。
2. **"能 parse" 不等于 "没改坏"。** 上面那次错位产出的仍是合法 Python。
   闸 3 的写法也踩了同样的坑（还原时忘了把原名字放回去、多编辑行的还原顺序反了），
   修了两次才绿 —— 这直接说明为什么必须补第 ② 层独立证据。
3. **`inject()` 的 `mod` 一致性校验口径从一开始就是错的。**
   它比的是"调用方手里的 mod"与"**归属模块**"，拆分前所有 home 都是主模块，
   `mod is m` 恰好恒成立，于是没人发现。拆分后 15 个名字的 home 变成 `config`，
   这个判断会让**每一处注入都抛错**。正确语义是"调用方手里的模块对象还是不是
   `sys.modules[MAIN]` 里当前那一个"—— 问的是**主模块的新旧**，与开关住哪儿无关。
4. **端到端对账有一个天生的盲区，而且盲的正是它要挡的东西。**
   `assert_effective()` 按**归属模块**对账，因此**看不见"调用方手里的副本"**：
   若主模块写了 `from config import DB_MAINT_ENABLED`，注入改 config、快照读 config、
   对账一致放行，而生产代码读的是主模块那份副本 —— **静默绿**。
   由 `_probe_reexport.py` 实测钉死（生产读 `True`／config 读 `False`／对账**放行**）。
   → 唯一挡得住的是**静态规则 R5**（生产文件里禁止 `from config import` 与 `X = config.X`），
   外加测试侧的 **R4**（登记在别处的名字不许从 `mod` 取）。
   **这两条是第一刀发现盲区之后才补的，不是事前设计出来的。**

##### 测试侧同步改造

* `KNOB_HOME` 15 项的 home 改为 `config`；`READONLY_NAMES` 从"裸名集合"改成
  **`模块.名字` 字典**（搬家后"测试读的是哪一个模块的"有了歧义，必须写全）。
* 新增 `knobs.get(名字)` 作为只读引用的统一入口 —— 不让测试自己写 `config.XXX`，
  否则就是**第二份副本**，下一刀搬家时改表不改测试又是一次静默失效。
* `load_module()` 往 `sys.path` 前置**两个**目录：被测文件所在目录（否则 `import config`
  直接 ImportError，全套件全灭）+ 正品目录（保证 `T2C_TARGET` 指向"改坏的副本"时
  副本仍能 import 到正版 config）。
* `check_stage1_after_audit.py` / `check_stage1_ast_whitelist.py` 的默认扫描范围加入
  `config.py` —— 把"config 里不许有 UI/线程代码"从约定变成**会红的规则**。
* `run_all.py`：py_compile 编两个文件；新增 `_verify_split.py` 与 `_check_anchor_shift.py`
  两个静态项（**无 `.bak` 基线时打 SKIP 横幅并以 0 退出** —— 没有基线是"这次没得比"，
  不是"代码有问题"，不该在回归里挂一个假红）。

##### 已知边界（不是缺陷，写下来免得下次从零推）

`mod.time = 假time` 拆分前是**全局唯一**的时间入口；现在 config.py 也 import time，
而搬过去的 12 个纯函数里有 3 个在用（`_parse_mlsd_mtime`/`_parse_list_mtime`/`_mk_epoch`）。
**替换 `mod.time` 够不着它们，替换 `config.time` 也够不着主模块。** 今天没有用例需要
跨这两边统一改时间（2c 的 mtime 用例走显式传 `now` 参数），所以不动它；将来若要写
"注入假时间让整个程序时间倒流"的用例，**必须两处都注入**。

##### 待办（**两项均已按裁定了结 —— 见 §8.2**）

* ~~**元测试**：把 `README.md` 的阳性对照台账（17 个开关 → 应红的用例）变成可执行的
  "改坏 → 确认该用例真的红"。**不进每轮回归**（成本 ≈ 17 × 单个用例时长），
  只在解耦迭代的验收节点跑。**第一刀未做，追认理由见 §7.4.3 偏离说明。**~~
  → **2026-09-18 收工裁定：取消**（收益是"更强的测试"，与收工目标不符）。
* ~~`inject_attr` 未实现（34 处类属性替换保留裸写，追认理由同上）。~~
  → **2026-09-18 收工裁定：取消**（类属性裸替换会**响亮报错**，不像模块级那样静默失效，风险可接受）。

#### 7.4.5 回归 #10 的两处失败 + 一个守护漏洞（2026-09-18）

第一刀 apply 之后第一次全量回归（#10）**红了**，两处，**全部是测试侧**，
生产代码零改动。按红线要求逐条查根因，没有绕过。**两处都是"第一刀的后果"，
只是暴露在测试里** —— 值得单独记一笔。

##### 失败一：`2a-D` 耦合开关检查（假红，测试写了过期假设）

`case_coupling()` 用**源码文本替换**造出"开发者把开关改错"的现场：

```python
needle = "_ATOMIC_WRITE_ENABLED = True"
if src.count(needle) != 1:  print("NEEDLE_COUNT=%d" % ...); sys.exit(2)
```

该字面量已随第一刀搬到 `config.py`，替换**找不到目标** → 子进程 `rc=2`、打印
`NEEDLE_COUNT=0` → `D7`/`D8` 双红。**这条是假红**：被测的耦合检查
（`__main__` 里 `if config._STATE_DB_ENABLED and not config._ATOMIC_WRITE_ENABLED`）
原封未动、依然正确。

**顺带暴露一个更隐蔽的问题：`D9` 一直是"被骗着通过"的。**
`D9` 断言 `"MAINLOOP_REACHED" not in out` —— 一个**在守卫处就早退**的子进程
当然没进主循环，于是这条**对任何崩溃都恒为真**。修复前它不是判别，是装饰。

→ 改成**运行时注入 `config` 模块对象**（等价于"改了常量再重启"，且常量以后再搬家也不失效），
并补两条守卫：①常量必须存在；②写回后必须读得到 `False`。任一不成立即 `rc=2` 并打印
专属标记（`NEEDLE_MISSING` / `NEEDLE_INJECT_FAILED`）—— **不允许空转通过**。
另：被测文件现在会 `import config`，子进程须自己把工程目录放进 `sys.path`。

##### 失败二：`2c-I` 从主模块取已搬家的名字（真后果，架构决策的直接代价）

```
AttributeError: module 'ft_under_test' has no attribute '_is_remote_path'
   at auto_test_stage2c.py:971:  is_remote = s1.load_module()._is_remote_path
```

`_is_remote_path` 是搬去 `config` 的 12 个纯函数之一。这一处正是"**主模块不 re-export**"
决策要挡的写法 —— 决策本身正确，**测试过期了**。

→ 登记 `config._is_remote_path` 到 `READONLY_NAMES`，调用点改走 `knobs.get("_is_remote_path")`
（保持原意图：判据取生产那一份，不让测试另写一套；且搬家只改登记表一处）。

**全量排查**（不是只修眼前这一处）：对 config 的 **62 个顶层名字**做 AST 扫描，
找出经由**非 config 基座**的属性取用 —— 全 `_checks` **仅此 1 处**。
另查 `getattr`/`hasattr`/`from file_transfer import` 三条动态逃逸路径，命中的全是
stdlib、没搬家的类，以及 `_probe_reexport.py` 里**故意**断言"取不到"的那一处。

##### 守护漏洞（本次最重要的发现）：R3/R4 只认字面量 `mod`

失败二那一行，**R3 和 R4 本来就该拦下**（`_is_remote_path` 归属 config，不许从主模块取），
却双双放行 —— 因为两条规则都写死成：

```python
isinstance(node.value, ast.Name) and node.value.id == "mod"
```

**接收者不是变量名 `mod`，而是 `s1.load_module()`。** 于是同一个意思换个拼法就**整类逃逸**：
`s1.load_module().X`、`load_module().X` 全都绕过 R1~R4。R4 自述是
"不 re-export 这条决策在静态层的执法者"—— **执法者只认一种拼法，等于不执法**。

→ 抽出 `_is_under_test()`，把"被测主模块"识别为两种写法（`mod`、`*.load_module()`），
R3/R4 共用。**只做语法层识别，不追别名**（`mm = s1.load_module(); mm.X` 仍认不出）：
那要数据流分析，误报风险远大于收益，套件里目前也只用这两种拼法（已实测确认）。

**阳性对照（用真 bug 本身做，不是编的）**：先只加加固、不改调用点 → R3 **当场点到**
`BAD _is_remote_path **未登记** auto_test_stage2c.py:971`，正是此前逃逸的那一行；
再改调用点 → 复归干净。**加固前后 `R2 = 34`、`R3 = 8 个名字 / 83 处出现` 逐个相同** ——
加固没有顺手改动任何既有口径。

##### 失败三：`2b-A` 建库窗口的守卫少判了一段（**与第一刀无关的潜伏 flake**）

回归 #11 里 `2b` 翻红，而 `#10` 是绿的 —— **先确认这是不是第一刀造成的：不是。**

* 生产逻辑没动：`ensure_schema()` / `q()` 的行为都在 `_verify_split.py` 的 AST 等价
  与 19 锚点里逐点保真（§7.4.4 证据链 ②③）。
* 改动面也对不上：#11 只动了 `_knobs.py` 的一个字典条目、静态脚本、以及 2a/2c 两个
  **别的**脚本；2b 的运行时行为完全没被碰过。
* 真实原因是**竞态**：#10 撞不上、#11 撞上了而已。

**根因**：`ensure_schema()` 用的是

```python
conn.executescript(config._SCHEMA_DDL)
```

而 **`executescript` 不把整段脚本包进一个事务** —— 先隐式 COMMIT，再逐条执行，
每条 `CREATE TABLE` 各自 autocommit。DDL 顺序是 `meta → tasks → files`，于是存在一个
**"meta、tasks 已落盘、files 还没轮到"** 的真实窗口。而 2b 的守卫写的是：

```python
def _in_build_window(conn):
    return n == 0        # n = sqlite_master 里的表数
```

**"窗口"被定义成"一张表都没有"，可它实际上有 1..N−1 张表。** 于是窗口内
`_no_table` 命中、`_in_build_window` 却返回 False → `q()` 照抛
→ `run_to_kill` 崩 → 用例 A 红。

`_no_table` 的注释里已经写着"窗口通常 <1ms（轮询间隔 50ms，平时撞不上），
机器一忙就会被拉长到撞上：**回归 #5 的 stage2b 就是这么红的**"——
**同一个 flake 至少红过第二次，而上次的修法只补了 n==0 那一段。**

**修法（关键是别把判别力一起修没了）**：不能简单放宽成"有几张表都算窗口"，
因为 `_probe_2b_window.py` 的**丙2 负对照**恰恰是"库里有别的表、就是没有 files →
必须照抛"（防的是"一次结构故障被静默成暂无记录"）。所以改用**持续时间**来判 ——
这才是两种情形的物理差别：

* `n == 0` → 立刻按"暂无"返回（原语义不动，不加延迟）；
* 否则**重试到 1.0s 宽限**：建库窗口是瞬时的，一拍就过去了；
  真结构故障等再久也不出现 → **照抛**。

**确定性验证**（把间歇 flake 变成每次都跑的对照，写进探针丙3）：

| 对照 | 构造 | 期望 | 实测 |
|---|---|---|---|
| 丙1 | 一张表都没有 | 按"暂无"返回 | `None` / `[]` ✓ |
| **丙2** | 有别的表、永久没有 files | **必须照抛** | 照抛 ✓（判别力未丢） |
| **丙3a** | meta/tasks 已在、files 150ms 后才建 | 等出来，不许抛 | 得到 `(1,)` ✓ |
| 丙3b | files 始终不建 | 等满宽限后照抛 | 照抛，耗时 **1.00s** ✓ |

##### 下一刀

按 §7.4 的剥离顺序：**抽 `transfer_core`**。开工前先存一次锚点清单
（`_check_anchor_shift.py` 的 `ANCHORS` 直接追加），并确认 `_verify_split.py` 的基线
换成本刀之后的状态 —— **每刀都要留自己的 `.bak`，基线不能一直是第一刀前那份**。

> **【2026-09-18 收工裁定：第二刀不做】** 理由见 §8「项目状态：完成」。
> 上面这段留作**将来若重启时的入口**，不是待办。

#### 7.4.6 收工收尾的两轮红 + 产物隔离（2026-09-18）

##### 失败一：G4 阳性对照假红（回归 #13，**无任何代码改动的纯复跑**）

* **现象**：全套件连跑时 `stage3-G4` FAIL，实测 `落盘=['dup.dcm','dup_1.dcm'] 完成计数=2`
  —— 变异体**一点伤害都没造成**。
* **关键区分**：同一轮里 **G1/G2/G3 全绿**（修复版规划正确：两个文件各自落盘、名字唯一、
  内容完整），且生产文件 mtime 全程恒定在 apply 时刻。
  **红的是对照自身的"复现伤害"能力，不是生产逻辑。**
* **根因**：`T3_NAIVE_FLATTEN` 变异体是个**惰性生成器**，`_unique_path` 挂在每次 yield 上 ——
  "规划第二个文件时第一个落盘了没有"变成一场**调度竞态**。生产者只要被抢占一下，
  第一个文件就落盘了，第二个查到磁盘上已有 `dup.dcm`、拿到 `dup_1.dcm`，伤害消失。
* **实测**：**空载 6/6 绿；加 4 路 CPU 负载后 6 次里红 2 次（33%）**。
  这就是"只在连跑时偶发"的物理解释 —— 连跑时机器本来就更忙（同一轮里我还在跑文件清点）。
* **修法**：变异体改成**先把全部文件的路径一次规划完，再开始交付** —— 这正是它要模拟的行为
  （"并发下生产者会提前上千个文件规划路径"）。**判重逻辑一行没改**，仍是"只看磁盘"。
  修后**负载下 8/8 绿**，且两种伤害形态（静默覆盖 / 抢同名 `.part`）都还在。
* **为什么不能只改断言**：断言已经退到两种形态的**共同必然结果**（`n_dst == 1`），
  再退就没有判别力了。要保住判别力，只能消除时序依赖 —— 与 2b 丙3 是同一套做法。

##### 失败二：守护当场拦下写它们的人（回归 #14）

这一轮红的两处**都是做产物隔离时自己引入的**，且**都被既有守护立刻拦下**：

| 我做的事 | 谁拦下的 | 怎么拦的 |
|---|---|---|
| 夹具里直接写 `mod.__file__ = ...` 来重定向失败清单 | `check_injection_points.py` **R1** | "模块级注入必须写成 `knobs.inject(...)`" —— **夹具没有豁免权** |
| `run_all.py` 用 `-m py_compile` 做语法检查 | **本轮新加的产物污染检查** | 14 个套件全绿，根目录却冒出 `__pycache__` |

* 第一处的价值：`__file__` 必须登记进 `KNOB_HOME`，而 `inject()` 只认那张表、`where()` 也只从
  三张表里找 —— **规则本身把正确写法唯一确定了**，没有第二种选择可钻。
* 第二处的价值：`sys.dont_write_bytecode` **管不到 `py_compile`** —— 那是**显式编译**，
  不受"要不要写字节码"这个开关约束。这条在写隔离方案时完全没想到，
  是**新加的检查第一次运行就抓出来的**；如果只删文件不加检查，下一轮回归照样再堆一个。
* 同时也**否决了一个更省事的方案**：`PYTHONPYCACHEPREFIX` 一把梭。它确实能重定向，
  但会把**整个标准库**的 pyc 也重缓存进 `_artifacts`（60+ 个文件），而 `_artifacts` 每轮清空
  → 每轮重写一遍，这点平白加的 I/O 会给时序敏感的用例添噪声 —— **G4 正是一个**。

##### 产物隔离（治本，不是只删文件）

根目录曾堆 **149 个 `transfer_failed_*.log`（805 KB）**，且**每跑一轮回归就再添一批**。
实测确认根目录产物**只有 2 类**：失败清单 + `__pycache__`（无第三类）。

| 产物 | 隔离方式（**生产代码零改动**） |
|---|---|
| `transfer_failed_*.log` | `auto_test_stage1.redirect_failure_logs()` 把**加载出来的那份模块实例**的 `__file__` 指向 `_checks\_artifacts\` —— `_save_failed_list` 的落点正是从 `__file__` 推出来的 |
| 套件跑出来的 `__pycache__` | `sys.dont_write_bytecode = True` + `PYTHONDONTWRITEBYTECODE=1`（子进程继承） |
| `py_compile` 的 `.pyc` | `py_compile.compile(..., cfile=...)` 显式指定落点 |

**为什么改 `__file__` 而不是重写 `_save_failed_list`**：重写等于把清单格式抄第二份副本，
被测代码改了格式测试这份不会跟着变 —— 正是 `_knobs.get()` 注释里点名要避免的走偏。
**为什么隔离要在测试侧做**：生产代码那个语义**对用户是对的**（真跑程序时清单就该在程序旁边），
错的只是"测试跑的时候主模块恰好在项目根"。

**收尾守护**：`run_all.py` 跑完扫一遍项目根，命中 `transfer_failed_*.log` / `__pycache__` /
`*.pyc` / `*.part` 就报 `产物污染: FAIL` 并计入总结果。**只认这些已知形态**，
不比对"根目录应该有哪些文件" —— 后者会在随手放个说明文件时假红，
而假红会让人开始无视这条检查，比没有检查更糟。

规则与实现见 `_checks\README.md`「产物隔离」。**回归 #15 实测：产物污染 PASS，根目录零残渣。**

---

#### 7.4.7 P0 bug：FTP 设置**从来没有保存成功过**（2026-09-18 修复）

> 第一刀收尾时被新写的 `_shadow_audit.py` 抓到，但当时第二刀已裁定不做，
> 它就被**刻意留在 `run_all.py` 的 SUITES 之外** —— 带红进回归 = 常驻红 = 久了没人再看红。
> 于是它**带着红的状态过了一整轮收工**，直到 2026-09-18 第二刀开工才处理。

##### 症状

FTP 连接设置**每次保存都"成功"**：对话框正常关闭，本次会话内连接、浏览一切正常。
但配置文件**一个字节都没写进去**。重开程序 → 服务器地址 / 账号 / 远程目录**全空**。

**现场证据**（`C:\Users\32162\.ftp_transfer_config.json`）：

| 项 | 值 |
|---|---|
| 大小 | 139 字节 |
| **最后写入** | **2026-05-27 14:44:47** |
| 第一刀 apply 的日期 | 2026-09-18 |

**文件在磁盘上冻了将近四个月。** 第一刀之后 `save_config` 一次都没成功过。

##### 根因：一次机械改写 × 一个作用域同名 × 一个裸 `except`

```python
import config                                    # 第一刀加进来的
...
def save_config(config):                         # ← 形参也叫 config，把模块名**遮住了**
    try:
        with open(config.CONFIG_FILE, 'w', encoding='utf-8') as f:   # ← 第一刀机械改写的结果
            json.dump(config, f, indent=2)
    except:                                      # ← 放大器
        pass
```

第一刀的改写规则是"把裸名 `CONFIG_FILE` 换成 `config.CONFIG_FILE`"，逐行机械执行 ——
**规则本身没有错**。错的是这条规则在**一个形参恰好叫 `config` 的作用域**里不成立。
于是那一行变成"对 dict 取属性" → `AttributeError` → 被裸 `except:` **吃掉** →
函数**正常返回**，调用方看到的是"保存成功"。

**为什么 `load_last_config` 没事**：它没有叫 `config` 的形参，
函数体里的 `config.CONFIG_FILE` 老老实实解析到模块 → **读取一直是好的**。
于是症状更阴：老配置文件还在，打开对话框还显示着旧值，看起来一切正常 ——
直到旧文件被删掉、或者换台机器，才发现在这之后**一次都没存进去**。

##### 为什么三道防线一道都没拦住

| 防线 | 为什么看不见 |
|---|---|
| 迁移脚本自带的三道闸 | 它们查的是"有没有同名局部 / 有没有没搬走的外部依赖 / 每行能否原地还原"。这一处**三道闸全绿** —— `config` 是模块、`CONFIG_FILE` 也是模块的，逐行确实还原得回去 |
| `_verify_split.py`（AST 等价） | 它证明的是**树同构**，不是"每个名字解析到同一个对象"。`Normalize` 会忠实地把 `config.CONFIG_FILE` 还原成裸名 `CONFIG_FILE`，与基线**逐字相同** → 放行。这正是该文件头「它抓不到什么」写的那一段 |
| 全量回归 15/15 | 没有一条用例走过"点保存 → 重开程序 → 看配置还在不在"。**测试只能测到它被测的东西** |

> **结论：改坏之后既不抛错、也不改变 AST 形状、还被一个裸 `except` 兜住。**
> 三道防线全是"看不见"，只有"**按作用域重新解析一遍名字**"能看见它 —— 那就是 `_shadow_audit.py`。

##### 修法：不是改那一行，是让那一行**在词法上不可能错**

把 `load_last_config` / `save_config` **整个搬进 `config.py`**。
搬过去之后 `CONFIG_FILE` 是**同一个模块的全局名**，词法上不可能再解析到别的对象 ——
这个 bug **形态被结构性消灭**，而不是"这次恰好改对了"。

| | 修复前 | 修复后 |
|---|---|---|
| 函数住在 | `file_transfer.py`（`import config` 的同居者） | `config.py`（`CONFIG_FILE` 的家乡） |
| 那一行 | `open(config.CONFIG_FILE, ...)` ← 撞上形参 | `open(CONFIG_FILE, ...)` |
| `_shadow_audit.py` | **命中 1 处**（第 522 行） | **命中 0 处** |

##### 被否决的方案：给形参改名 `config` → `cfg`

看着最直接，**但它买不到任何东西，还要付一笔账**：

* **买不到**：`config.py` 里根本没有 `import config`，遮蔽威胁不存在。
  真正消灭 bug 的是"裸名 `CONFIG_FILE` 落在它自己的家乡模块"，**形参叫什么无关**。
* **要付的账**：`_check_anchor_shift.py` 的 `replace` 分支只有一条判据 ——
  **还原前缀后与原行逐字相等**（`check_moved`，**没有"有意改动"这条通道**）。
  `def save_config(cfg):` **永远不可能**等于基线里的 `def save_config(config):`，
  520 号锚点会永久对不上；唯一的出路是给它开一个"有意改动"豁免 ——
  那就是**放宽断言**，`_checks\README.md` 明令禁止。

→ **形参逐字保真，不动。**

##### 证据（三份，互不替代）

1. **静态**：`_shadow_audit.py` 对**修复前**的文件报出 1 处（第 522 行
   `save_config()` 里的 `config.CONFIG_FILE`）；对修复后的三个生产文件报 **0 处**。
2. **实证探针**：同一份输入喂给修复前 / 修复后两版 `save_config` ——
   修复后**文件真的出现**（116 字节，逐键相同，能 `load_last_config()` 读回）；
   修复前**文件不出现，且不抛任何异常**。
   没有第二组，第一组只能证明"这段代码会写文件"，证明不了"它修的是那个 bug"。
3. **AST**：`_verify_split.py` 对**第一刀基线（原始单文件）**判定
   `75 个顶层定义逐个 dump 完全相同` —— `save_config` 现在的 AST
   与**第一刀改写之前**的原始版本**逐节点相同**。

##### 留作技术债（**本次刻意不改**）

`except:` → `except Exception:` **不做**：它属于"改逻辑"，超出"只搬不改"的边界。
但它必须被记下来，因为：

> **`except:` 是这个 P0 bug 藏了将近四个月的放大器。**
> 三道防线都只是"看不见"，只有它是**主动把证据擦掉** ——
> 没有它，`AttributeError` 会当场炸出来，第一刀 apply 的当天就会被发现。

搬过去的两个对话框里还有若干处同类裸 `except`（如 `ftp.voidcmd('OPTS UTF8 ON')`），
那些是**真的可以忽略**的场景，本次一律**逐字保留**。
将来若要清理，判据不是"有没有 `except:`"，而是"**这一处被吞掉的异常里，
有没有一种是"我把东西改坏了"**"。

---

#### 7.4.8 第二刀：抽 `ui_dialogs`（**已完成**，2026-09-18）

##### 搬了什么 / 留下什么

| 去处 | 内容 |
|---|---|
| → `ui_dialogs.py`（新建） | `FTPSettingsDialog`（原 1370~1464）、`FTPBrowserDialog`（原 1466~1697），**类体逐字未改** |
| → `config.py` | `load_last_config` / `save_config`（原 511~525）—— 去留的理由与 P0 修复见 **§7.4.7** |
| 留在 `file_transfer.py` | `FileTransferApp` 及其全部方法、11 个 `root.after` 调用点、`_DEBUG_UI_THREAD_ASSERT`、四个入口方法 |

**依赖方向**：`file_transfer → ui_dialogs → config`，单向，无环。
`ui_dialogs.py` **绝不 import `file_transfer`**（否则就是环）。

##### 两处 import 风格，都不是习惯问题

* **主模块写 `import ui_dialogs` + 前缀调用**（与第一刀 `import config` 一致），
  因为 `check_injection_points.py` 的 **R5（scan_reexport）无条件拦截任何生产文件里的
  `from config import X`** —— 它是"不 re-export"这条架构决策的**可执行守卫**，
  不是偏好。
* **`ui_dialogs.py` 里写 `import config as app_config`** —— 该文件里 `config` 这个名字
  **已被局部变量占用**（`_test_connection` / `_on_save` 各有一个 `config` = FTP 配置字典，
  随类一起搬来、逐字未改）。若写 `import config` 再在 `_on_save` 里写
  `config.save_config(...)`，那就是**同一个 P0 bug 形态的第二次复现**。
  别名让"模块引用"与"局部名"在词法上不可能再撞车。

##### 三处工具升级（**都是这次实测才暴露的，不是预先想到的**）

| 工具 | 改了什么 | 为什么非改不可 |
|---|---|---|
| `run_all.py` | `COMPILE_TARGETS` 加 `ui_dialogs.py`；`SUITES` 加 `_shadow_audit.py`，**排在 `_verify_split.py` 之前** | 遮蔽一旦发生，`_verify_split.py` 的判别力就被废掉（它会忠实放行），必须在跑那条证据链**之前**拦下 |
| `_check_anchor_shift.py` | ① 前缀还原 `l.replace("config.","")` → 正则 `\b(config\|ui_dialogs\|app_config)\.`；② 新增**"按内容找行"**回退；③ `config.py` 进 `targets` | ① 见下面「工具 bug 甲」；② 见「工具 bug 乙」；③ 不加会在"锚点申报的 dest 不在 targets 里"处报红 |
| `_verify_split.py` | ① 2 路合并 → **3 路合并**（ft ∪ config ∪ ui_dialogs）；② `NORMALIZE_HEADS` 加 `ui_dialogs` / `app_config`；③ **归一化改为对称**（基线侧也还原）；④ 两份基线各一节 + 每节声明 **coverage** | 见「工具 bug 乙/丙」 |

##### 三个工具 bug —— 判据**一个都没放宽**

* **甲：`str.replace("config.", "")` 会把 `app_config.` 一并吃掉**
  （变成 `app_` + `load_last_config()`）。→ 改成正则 `\b` 词首匹配：
  `app_config` 里 `config` 前面是 `_`，不是词边界，不会误伤。
* **乙：`config.py` 与"被搬空的主模块"几乎没有公共行**（4462 行 vs 590 行，只有 21 行能对齐），
  difflib 把整片判成 delete/replace，**映射表里根本没有搬过去的那几行** ——
  真搬对了的行被误报成"哪里都找不到"。
  → 加**"按内容找行"回退**：还原前缀后逐字相等才算，**0 处候选照样报红、多处候选也报红**，
  并且**显式打印"本文件靠按内容定位 N 处"** —— 静默兜底会让"对齐其实已经全废"藏起来。
  **阳性对照**：把搬过去的那一行改一个字符 → 必须红（实测红）；原样 → 绿（实测绿）。
* **丙：只归一化了产物侧，没归一化基线侧** —— 基线里写 `config.UI_DRAIN_INTERVAL_MS`、
  产物侧被还原成 `UI_DRAIN_INTERVAL_MS`，于是 7 个定义被误报成"内容被改动了"。
  另外第二刀基线**只有 13 个顶层定义**（64 个常量早已在第一刀搬进 `config.py`），
  不分覆盖面就会把 64 个名字整批报成"多出来的"——**一屏假红**。

> **这一节的教训**：第一刀的经验是"树同构 ≠ 每个名字解析到同一个对象"，
> 第二刀又添一条 —— **"锚点对不上"和"语义不等同"都可能是尺子坏了**。
> 尺子坏了的表现是**假红**；而假红会让人开始无视红色，比没有检查更糟。
> 所以每次动尺子，都要同时给它配一个**阳性对照**（见上）。

##### 验收（**四步，全绿**）

| # | 检查 | 结果 |
|---|---|---|
| 1 | `_shadow_audit.py` | **命中 0 处**（修复前同一脚本对旧文件命中 1 处 —— 第 522 行） |
| 2 | `_check_anchor_shift.py --cut 2` | **52 条锚点逐点保真**（对齐 45 / 改写 6 / 按内容 1） |
| 3 | `_verify_split.py` | **两份基线全绿**：对原始单文件 `75 个顶层定义逐个 dump 完全相同`；对第一刀产物 `13 个逐个 dump 完全相同` + 「多出来的 62 个名字全部来自 config.py」 |
| 4 | `run_all.py` | **17/17 PASS**，10.0 分钟，`TIME_WAIT` **5850**（上限 16384），产物污染 PASS（本轮 7 个产物全在 `_checks\_artifacts\`） |

> **轮次编号**：本节**不给这一轮编号**。`#10`~`#15` 是收工前手工维护的序号，
> 第二刀这几轮**没有任何编号记录** —— **宁可空着，也不要凭猜补一个号**。
> 引用这一轮时写"第二刀验收轮（17/17 PASS）"就够唯一了。

##### 行数守恒

| 文件 | 前 | 后 | 变化 |
|---|---|---|---|
| `file_transfer.py` | 4462 | **4119** | **−343** = −15（两个配置函数）−329（对话框区段）+1（`import ui_dialogs`）—— apply 脚本**事前断言的就是这个数** |
| `ui_dialogs.py` | — | **363** | = 34 行新文件头 + 328 行搬来的正文 + 1 行尾随空行 |
| `config.py` | 546 | **590** | = 1 行 `import json` + 43 行文件末尾追加（说明注释 + 两个函数） |

**出去 344 行**（329 对话框区段 + 15 配置函数），**进来 344 行**（328 → `ui_dialogs.py`，
16 → `config.py`）—— **搬动本身净增 0 行**；多出来的 64 行**全部是新增的说明文字**。

---

#### 7.4.9 第三刀：抽 `ftp_client`（**已完成**，2026-09-18 夜）

> 本轮是**夜间自主执行模式**的第一阶段。四项裁定开工前给定：
> **①B1**（`time` 保持登记在主模块 + 更新注释 + 记债）、**②A1**（改夹具 + 补 R6）、
> **③不动**（死导入留给单独一刀）、**④加**（`ftp_client.py` 进 `DEFAULT_TARGETS`）。
> 下面每条都标了它落在哪。

##### 搬了什么 / 留下什么

| 去处 | 内容 |
|---|---|
| → `ftp_client.py`（新建） | `_WatchdogFTP` / `FTPHelper` / `FTPPooledConn` / `FTPConnectionPool`（原 **522~1354**，833 行）—— **连注释一起，逐字未改** |
| 留在 `file_transfer.py` | `DiskFullError`、`TaskLockedError`、`TransferStateDB`、`FileTransferApp` 及其全部方法、11 个 `root.after`、`_DEBUG_UI_THREAD_ASSERT` |

**依赖方向**：`file_transfer → ftp_client → config`，单向，无环。
`ftp_client.py` **绝不 import `file_transfer`**（侦察实证：区块内对主模块顶层名的引用 **0 处**）。

##### 与第二刀的形态差别 —— 决定了这一刀的做法

* 第二刀搬的是**零散的两类东西**，而且搬完**必须改写**（`load_last_config()` → `app_config.load_last_config()`）。
* 第三刀搬的是**一整段连续区块**，而且**一行都没改写** —— 被搬的代码本来访问的就是 `config.X`，
  加一条 `import config` 就够。所以本刀的判据更纯：**逐字相同**。

##### 四项裁定各自落在哪

| 裁定 | 落点 | 说明 |
|---|---|---|
| **①B1** `time` 保持 `MAIN` | `_knobs.py` 的注释块 | 副本数**从 3 增到 4**（`ft_under_test` / `config` / `ftp_client` / **`state_db`（第四刀预留）**）。登记值一个字符没动 —— 这是**故意的**：改它就要同时改 `home_of`/`module_of`/`inject`/`snapshot`/`assert_effective` 五处（一名多宅），那是独立工具改造，**不塞进任何一刀** |
| **②A1** 改夹具 + 补 R6 | 19 处夹具 + `check_injection_points.py` | 见下两节 |
| **③不动** 死导入 | 无改动 | 第三刀后 `socket` / `calendar` / `re` / `json` 在主模块**无人引用**（`socket` 随看门狗搬走，另三个是第一刀之前就有的旧债）。**按裁定不动**，与**第四刀将新增的 `sqlite3`** 合并成一次"死导入清理" |
| **④加** `DEFAULT_TARGETS` | `check_stage1_ast_whitelist.py` / `check_stage1_after_audit.py` | 两个都加了 `ftp_client.py`。**并且顺手补了 `ui_dialogs.py`** —— 见下面「超出裁定的一处」 |

##### 19 处夹具搬迁 + R6（裁定 ②A1）

`FTPHelper` / `FTPConnectionPool` / `FTPPooledConn` 的 `ATTR_HOME` 从 `MAIN` 改成 `FTP_CLIENT` 之后，
测试里每一处 `mod.FTPHelper` 都会被 **R4**（登记在别处的名字不许从主模块取）判 BAD。所以 19 处全改成
`knobs.get("FTPHelper")`。其中：

* **11 处是"写"**（`knobs.get("H").attr = …` 与 `setattr(knobs.get("H"), …)`）→ 由新规则 **R6** 守；
* **8 处是"读"**（`orig = knobs.get(...).upload_file`、`h = knobs.get("FTPHelper")(...)`）→ 不改全局状态，不需要归属校验。

> **R6 为什么非加不可**：R2 只认 `mod.<H>.<…> = …` 一种拼法。搬家之后那个拼法**用不了了**
> （`mod.FTPHelper` 已经取不到），于是"替换了未登记的类属性"这件事**没有任何规则看得见** ——
> 新写法一出现，守护就出现了盲区。而且 R2 **从来也没认过 `setattr`**（那是第三刀之前就存在的盲区），
> 所以 R6 两种形态都认。**守护的漏洞比它要守的 bug 更严重**（§7.4.6）。
>
> 数字对账：R6 实测 **11 处**。我在脚本注释里先写的是"≥19"（把 19 处夹具全算上了），
> **实测后改成了 11 并写明另外 8 处是读** —— 注释里的数字必须是跑出来的，不是推出来的。

##### 工具升级（三处）

| 工具 | 改了什么 |
|---|---|
| `check_injection_points.py` | 新增 **R6**（`knobs.get("H").<…> = …` 与 `setattr(knobs.get("H"), …)` 的 H 归属校验）+ 辅助函数 `_knob_head_of()` |
| `_verify_split.py` | 新增**第三份基线**（= 第二刀产物，4119 行，只含 9 个顶层定义）；`NORMALIZE_HEADS`/`FT_ALLOWED_IMPORTS` 加 `ftp_client`；新增 `ftp_client.py` 的纯洁性检查；`prior_modules` 泛化 |
| `_check_anchor_shift.py` | 新增 `ANCHORS_CUT3`（**12 条搬走 + 28 条留下**）+ `CUTS` 一节，baseline = `file_transfer.py.bak_before_ftp_client_split` |
| `run_all.py` | `COMPILE_TARGETS` 加 `ftp_client.py` —— 回归条目 **17 → 18** |

**`_verify_split.py` 的一个 bug（本轮实测暴露）**：第三份基线那一节报
「多出来的名字里有 2 个不在 config.py：`['FTPBrowserDialog', 'FTPSettingsDialog']`」。
原因是 `coverage="baseline"` 那一支**写死了** `set(extra) - set(cfg_named)` —— 只有一份前序产物时是对的，
现在 `ui_dialogs.py` 也是前序产物，就漏了。**判据没放宽**：改成每节声明 `prior_modules`，
用**并集**做覆盖面，报错口径不变。

##### 超出裁定的一处（**必须知道，是我加的**）

裁定 ④ 只说了加 `ftp_client.py`。我**同时把 `ui_dialogs.py` 补进了两个 `DEFAULT_TARGETS`** ——
它是**第二刀就该加而漏掉的**（第二刀只加了 `config.py`）。理由与实测：

* 它对本脚本断言贡献 **0 条**（after 调用点 0、`_DEBUG_UI_THREAD_ASSERT` 常量 0 / 引用 0），
  所以 `EXPECT_AFTER_CALLS=11` / `EXPECT_ASSERT_CONST=1` / `EXPECT_ASSERT_REFS=7` **一个数都没变**；
* 单文件跑白名单检查 **PASS**（无重复方法、无白名单外 `after`）；
* 方向上**只收紧、不放宽**。

> 之所以要单独写出来：**"我替你多做了一个决定"和"裁定只说了一半"必须能分开看**。
> 若认为不该加，删掉两行即可，不影响任何其它结论。

##### 验收（**四步，全绿**）

| # | 检查 | 结果 |
|---|---|---|
| 1 | `_shadow_audit.py` | **命中 0 处**（4 个生产文件全覆盖） |
| 2 | `check_injection_points.py` | **PASS** —— R6 命中 **11 处**全 OK；R4「无」（`mod.FTP*` 已绝迹）；R5 扫 3 个生产文件无 re-export |
| 3 | `_check_anchor_shift.py --cut 3` | **40 条锚点逐点保真**（file_transfer 28 条：对齐 22 / 改写 6 / 按内容兜底 0；ftp_client 12 条：对齐 12） |
| 4 | `_verify_split.py` | **三份基线全绿**：75 个顶层定义 = ft 5 + config 64 + ui_dialogs 2 + **ftp_client 4**，逐个 dump 相同 |
| 5 | `run_all.py` | **18/18 PASS**，9.8 分钟，`TIME_WAIT` **5959**（上限 16384），产物污染 PASS（本轮 8 个产物全在 `_checks\_artifacts\`） |

##### 行数守恒（口径：`splitlines()`）

| 文件 | 前 | 后 | 变化 |
|---|---|---|---|
| `file_transfer.py` | 4119 | **3287** | **−832** = −833（整个区块）+1（`import ftp_client`） |
| `ftp_client.py` | — | **858** | = 26 行新文件头 + **832 行搬来的正文** |
| `config.py` | 589 | 589 | **0（本刀一个字节没动）** |
| `ui_dialogs.py` | 362 | 362 | **0（同上）** |

**出去 833 行**（区块 = 522~1354 闭区间，实际 833 行），**进来 832 行**（833 行里最后一行是区块尾的空行，
并入新文件头的分隔）。锚点工具独立报的是「删除 839 行 / 插入 7 行」——
839 = 833 区块 + 6 个改写过的调用点（各算一删一插），7 = 6 个调用点 + 1 条 import。**两边对得上。**

##### 定版 exe

| 项 | 值 |
|---|---|
| 根目录 `文件传输工具.exe` | **13,043,122 字节**，SHA256 `1F431F48AE8541F53F38D25DDA1A0621AA7C2646B5DD8D61F0C1D8784B554666` |
| 旧 exe 存档 | `旧版备份\文件传输工具_20260918_第三刀前.exe`（13,042,278 字节，SHA256 `33BB3D59…` —— 与开工前记录一致，确认存的就是第三刀前那份） |
| 启动验证 | **通过** —— 窗口标题 `文件传输工具 v2.4`，常驻 41 MB。**这条同时证明 `ftp_client` 真进了包**：若没打进去，模块导入期就崩，根本起不来窗口 |

##### 一条观察：搬运留下的空行残迹（**本刀没修，记债**）

实测四个版本里「≥8 连续空行」的段：

| 版本 | 行数 | ≥8 连空段 |
|---|---|---|
| 第一刀前的原始单文件 | 4922 | **无** |
| 第二刀前 | 4462 | 第 30 行起 19 个、第 526 行起 10 个 |
| 第三刀前 | 4119 | 第 31 行起 19 个、第 511 行起 11 个 |
| **当前** | 3287 | 第 32 行起 19 个、第 512 行起 12 个 |

结论：**原始文件一处都没有，是第一刀开始出现的**，且第二段每刀 +1 行。
成因是"删除区块时把区块周边的空行留下了"。**纯空白、不影响语义**（AST、锚点、回归三条链都不看它）。

**本刀不修**，理由：空白整理是一次独立的整理，塞进任何一刀都会让"行数守恒"这张表变得说不清。
第四刀的迁移脚本里**显式写明了"只保证不新增"**（把区块尾部的空行并入删除区间），
并断言那 12 行必须全是空行。**要不要专门做一次"空白整理"，等裁定。**

---

#### 7.4.10 第四刀：抽 `state_db`（**已完成**，2026-09-18 夜）

> 夜间自主执行模式的第二阶段。进入条件满足：**第三刀全绿（18/18）**。
> 沿用第三刀开工前给的四项裁定里仍然生效的两条：**③死导入不动**（`sqlite3` 本刀才变死，
> 与前三个旧债合并成一次清理）、**①`time` 保持 `MAIN`**（注释块的副本数从 4 变成"4 已落实"）。

##### 搬了什么 / 留下什么

| 去处 | 内容 |
|---|---|
| → `state_db.py`（新建） | `TaskLockedError` + `TransferStateDB`（基线 **51~511**，461 行）—— **连注释一起，逐字未改** |
| 留在 `file_transfer.py` | `DiskFullError`（30~31）、`FileTransferApp` 及其全部方法、11 个 `root.after`、`_DEBUG_UI_THREAD_ASSERT` |

**依赖方向**：`file_transfer → state_db → config`，单向，无环。
`state_db.py` **绝不 import `file_transfer`**，也**绝不 import tkinter** ——
一个 `root.after` 都没有（由 `check_stage1_ast_whitelist.py` / `check_stage1_after_audit.py`
在 `DEFAULT_TARGETS` 里守着）。

##### 两个"搬不搬"的判据（都是 AST 数出来的，不是看名字猜的）

| 名字 | 判据 | 结论 |
|---|---|---|
| `TaskLockedError` | `TransferStateDB.claim_task` 第 133 行 `raise TaskLockedError({...})` —— **类体里真实引用了它** | **必须跟着搬**。留下它 = `state_db` 反向 import 主模块 = **循环依赖** |
| `DiskFullError` | 在 `TransferStateDB` 类体里出现 **0 次** | **必须留下**。搬过去就是"搬了没人用的东西" |

> 这条是第四刀**唯一**可能出错的地方：两个异常类紧挨着住在一起（`DiskFullError` 在 30~31，
> `TaskLockedError` 在 53），看上去是一对。**实测不是。** 只看名字会把它们一起搬走，
> 那样 `DiskFullError` 在 `state_db.py` 里就是死代码，而主模块的 `except DiskFullError`
> 会变成 NameError。

##### Schema 一个字节都没动（硬约束 7）

`config._SCHEMA_DDL` 与 `config.DB_SCHEMA_VERSION` **仍是唯一来源**。
`state_db.py` 只是**读**它们 —— 25 处 `config.X` 访问里包含这 4 处，
`state_db.py` 自己**不定义、不复制**任何 DDL 或版本号。
所以"改 schema"这件事在本刀里**没有发生，也不可能悄悄发生**：改它必须去改 `config.py`。

##### 夹具搬迁（6 处）+ 一个工具 bug 实录

6 处夹具从 `mod.TransferStateDB` / `mod.TaskLockedError` 改成 `knobs.get(...)`：
`auto_test_stage2a.py` **5 处**（290 / 327 / 469 / 483 是"读构造"，330 是 `except`）+ `auto_test_stage5.py` **1 处**（716）。

**迁移脚本第一版在"调用点"上判错了**：`CALL_SITES` 第二条是基线**第 2431 行**，
我的匹配式写的是 `name + "("` —— 判"出现 0 次"。原因是那一行是
`except TaskLockedError as e:`，**是个 except 子句，不是构造调用**。

> **教训写在这里，不写在脚本注释里**：`类名` 有多种**合法引用形态** —— 构造 `C()`
> 、`except C as e`、`isinstance(x, C)`、类型注解。我用的词是"调用点"，而**那个词本身就是错的**。
> 修法是换成词边界正则 `(?<![\w.])name\b` 并断言**恰好命中 1 次** ——
> 判据从"我猜它长什么样"变成"这一行上它只出现一次"，形态问题自动消失。

##### 工具升级（五处）

| 工具 | 改了什么 |
|---|---|
| `_knobs.py` | 新增 `STATE_DB = "state_db"`；`READONLY_NAMES` 两条改指 `state_db.*`；`"time": MAIN` 的注释块改成**四副本**说明 |
| `_verify_split.py` | 新增**第四份基线**（= 第三刀产物，3287 行，5 个顶层定义）；`NORMALIZE_HEADS` / `FT_ALLOWED_IMPORTS` / `EXPECT_FT_ALLOWED` 加 `state_db`；新增 `SDB_REQUIRED_IMPORT` 与 `state_db.py` 纯洁性检查 |
| `_check_anchor_shift.py` | 新增 `ANCHORS_CUT4`（**13 条搬走 + 10 条留下**）+ `CUTS` 一节，baseline = `file_transfer.py.bak_before_state_db_split` |
| `run_all.py` | `COMPILE_TARGETS` 加 `state_db.py` —— 回归条目 **18 → 19** |
| `check_stage1_ast_whitelist.py` / `check_stage1_after_audit.py` | 两个 `DEFAULT_TARGETS` 各加 `state_db.py`（实测贡献 **0** 条，`11 / 7 / 7` 三个数一个没变） |

**两处"写出来的数字被实测推翻"**（同一类错误，第二刀也犯过一次）：

* 第四份基线的标签我先写成"只含 **8** 个顶层定义"，实测是 **5**（4 类 + 1 模块级名 `_DEBUG_UI_THREAD_ASSERT`）。
* 简报 01 里我把本刀写成"搬 482 行"（那是 30~511 的跨度），实际搬的是 **461 行**（51~511）。

> 两次都是**先把范围当成数量**。文件里的每个数字都必须跑出来，这一条已经栽过三次了。

##### 验收（**五步，全绿**）

| # | 检查 | 结果 |
|---|---|---|
| 1 | `_shadow_audit.py` | **命中 0 处**（5 个生产文件全覆盖） |
| 2 | `check_injection_points.py` | **PASS** —— R3 共 **3 个名字 / 61 处**；R5 扫 **4 个生产文件**无 re-export；R6 命中 **11 处**全 OK |
| 3 | `_check_anchor_shift.py --cut 4` | **23 条锚点逐点保真**（`state_db.py` 13 条：对齐 13；`file_transfer.py` 10 条：对齐 8 / 改写 2 / 按内容兜底 0） |
| 4 | `_verify_split.py` | **四份基线全绿**：75 个顶层定义 = ft **3** + config 64 + ui_dialogs 2 + ftp_client 4 + **state_db 2**，逐个 dump 相同 |
| 5 | `run_all.py` | **19/19 PASS**，**10.0 分钟**，`TIME_WAIT` **5876**（上限 16384），产物污染 PASS（本轮 7 个产物全在 `_checks\_artifacts\`） |

##### 行数守恒（口径：`splitlines()`）

| 文件 | 前 | 后 | 变化 |
|---|---|---|---|
| `file_transfer.py` | 3287 | **2815** | **−472** = −473（基线 51~523，多含 12 行尾部空行）+1（`import state_db`） |
| `state_db.py` | — | **491** | = 30 行新文件头 + **461 行搬来的正文**（1~30 是头，31~491 是正文） |
| `config.py` | 589 | 589 | **0（本刀一个字节没动）** |
| `ui_dialogs.py` | 362 | 362 | **0（同上）** |
| `ftp_client.py` | 858 | 858 | **0（同上）** |

**出去 473 行 / 进来 461 行**，差 12 行——**这 12 行是有意吸收掉的**。
第三刀留下的空行残迹里，第 512 行起有 12 个连续空行；如果删除区间只切到 511，
这 12 行会和它上面的空行连成一片、把残迹从 12 撑到 24。
迁移脚本因此把删除区间放到 **523**，并在 apply 前**断言 512~523 这 12 行全是空行**。

**实测结果（超预期，但不是"额外做的事"）**：

| 文件 | ≥8 连续空行段 |
|---|---|
| `file_transfer.py.bak_before_state_db_split`（3287 行） | 第 32 行起 **19** 个、第 512 行起 **12** 个 |
| `file_transfer.py`（2815 行） | 第 33 行起 **19** 个 —— **第二段没了** |
| `state_db.py`（491 行） | **无** |

那 12 个空行正好落在删除区间里，**随区块一起出去了**；剩下那 19 个只是行号 +1
（`import state_db` 插在它上面），**长度一个字没变**。
所以残迹从 **2 段降到 1 段** —— 这是"吸收尾部空行"这个动作的**副产品**，
不是一次空白整理。**要不要把最后这 19 个也清掉，仍等裁定**（见 §7.4.9 末节）。

##### 定版 exe

| 项 | 值 |
|---|---|
| 根目录 `文件传输工具.exe` | **13,044,438 字节**，SHA256 `A574A7B0…`，2026-09-18 打包 |
| 旧 exe 存档 | `旧版备份\文件传输工具_20260918_第四刀前.exe`（13,043,122 字节，SHA256 `1F431F48…` —— **与第三刀定版记录逐字符相同**，确认存下的就是第三刀产物） |
| 启动验证 | **通过** —— 窗口标题 `文件传输工具 v2.4`，常驻 41.4 MB。**这条同时证明 `state_db` 真进了包**：缺模块会在导入期崩，窗口根本起不来 |

> **打包落点的一处更正**：`pyinstaller 文件传输工具.spec` 的产物落 `dist\`，
> **不会**覆盖项目根的那一份。第一次做的时候我差点把"根目录 exe 时间戳没变"当成打包失败。
> 正确动作是 `Copy-Item dist\文件传输工具.exe .`，然后再删掉 `dist\` 与 `build\`
> —— 项目根只留 `_checks\` 与 `旧版备份\` 两个目录。

##### ⚠️ 一条**必须知道**的发现：`_verify_split.py` 会拦住接下来所有的功能开发

本刀收尾时实测（**探针跑出来的，不是推的**）：给 `FileTransferApp` 加**一个 2 行的空方法**，
`_verify_split.py` 立刻报

```
!! 名字相同但 AST 不同（内容被改动了）：['FileTransferApp']
```

原因是它把每个顶层定义**整棵 `ast.dump` 当整体比**，类体里动一个字符就整体不等。
而功能 A/B/C/D **每一个都必须往 `FileTransferApp` 里加方法**。

→ **这不是 bug，是它被设计成只回答"这一刀搬得干不干净"。**
但它的后果是硬的：**功能阶段的每一步都会让全量回归变红**，
而硬约束 1 要求"每步之间必须跑全量回归 PASS"。
**两条同时成立时无法推进** —— 已按 STOP 条件 2 停下，写进 `_checks\_nightly\STOP.md`，等裁定。

> **裁定结果（2026-09-19 收到）**：选**选项 1** —— `_verify_split.py` **退出常驻回归**
> （19 → 18），脚本保留、判据不放宽，复核时按独立命令跑。
> 落地内容见 `run_all.py` 的 `SUITES` 注释与 `_checks\README.md` 的
> 《`_verify_split.py` 定位》一节。那份 STOP.md 已存档为
> `_checks\_nightly\00_STOP_verify_split_已裁定.md`。
>
> ⚠️ **裁定原文里写的 `python _verify_split.py --cut N` 是记错了命令** ——
> `--cut N` 是 `_check_anchor_shift.py` 的参数，`_verify_split.py` 没有这个开关
> （它只有无参形式；带 `--cut N` 会走 CLI 分支并**写死 `coverage="full"`**，
> 拿去比阶段性基线会伪造一整屏红）。README 里写的是**正确**的两条命令，
> 并带一段 ⚠️ 说明这件事 —— 没有把错的命令抄进去。

---

## 7.5 功能阶段（**功能 A + B 已全部落盘并验收通过**）

### 7.5.1 功能A 落地清单（2026-09-19 凌晨）

| 文件 | 改了什么 |
|---|---|
| `config.py`（589 → 636 行） | `UX_STATE_FILE` = `~\.ftp_transfer_ux.json`；`load_ux_state()` / `save_ux_state()`，两个都是**裸 `except:` 静默**（口径与既有的 `load_last_config`/`save_config` 一致；理由与代价写在该节注释里） |
| `file_transfer.py`（2815 → 2960 行） | ① `__init__` 里 `self._log_truncated = False`；② `_build_ui()` 后调 `_restore_ux_state()`；③ `_build_ui` 末尾新增 row 13（`log_op_frame` + `export_log_btn`）；④ `_start_transfer` 里**校验全过、任务锁抢占、UI 切运行态之后**调 `config.save_ux_state(...)`；⑤ `_update_log` 截断分支里置 `_log_truncated = True`；⑥ 三个新方法 `_collect_ux_state` / `_restore_ux_state` / `_export_log` |
| `_checks\_knobs.py` | `"UX_STATE_FILE": CONFIG` 登记进 `KNOB_HOME` —— 测试要重定向它就**必须**走 `inject()`（R1），登记是规则推出来的 |
| `_checks\_verify_feature_a.py` | **新增**独立验收脚本（27 条）。**故意不进 `run_all.py`**：那会把条目数从裁定的 18 改成 19，属另一个要单独拍板的决定 |
| `_checks\auto_test_stage1.py` | **新增 `redirect_ux_state()`**，见 §7.5.3 |

**两个关键判断**（都已落成注释）：

1. **写入时机**在"真的开始传输之后"，不在函数开头。验收里有一条"传一个空源 → 路径不应该被记住"，
   而空源/路径不存在/目标在源内部都在**上面**被挡下并 `return`，走不到那一行。
2. **FTP 那一侧永远存空串**。FTP 连接配置（含口令）不入盘是阶段2d 就定下的规矩，
   而一个 `ftp://host/dir` 在重启后没有连接配置就是**不可用的** ——
   回填它只会造出"界面上看着填好了、点开始却撞上『请先设置 FTP 源』"。
   代价写明：**常用 FTP 源的用户，这一侧永远记不住东西。**

### 7.5.2 ✅ 已裁定：窗口尺寸缺陷修复（680x520 → **880x620**）

**裁定原文（用户）**：
> **授权你改窗口尺寸。这不叫『改 UI 布局』，叫『修 UI 缺陷』。**
> 判断标准：如果改动让用户"看到的东西变了"（加高加宽、字体、颜色），是缺陷修复；
> 如果让用户"操作方式变了"（按钮位置、控件增删），是布局变更。

这条落地成**硬约束 9**（§7.2）。本次改动**只动了 `geometry()` 的两个参数**：
控件结构、位置、顺序、名称一字未动，`resizable(False, False)` 保持。

**尺寸是量出来的，不是拍的**：

| 量 | 旧 | 新 |
|---|---|---|
| 窗口 | 680x520 | **880x620** |
| `main` 需要的高度（含每行 pady，`winfo_reqheight()` 实测） | 603 px | 603 px |
| 窗口给的 | 480 px | 580 px |
| 日志区实测高（`Text` 声明 `height=8` = 108px） | **25 px** | **125 px** |
| 宽度余量 | 只剩 19 px | 速度标签 198px 之后**进度条仍有 426px** |

**两个量测的坑（记下来）**：
1. `main.winfo_reqheight()` **已经含了 `padx/pady=20`**（603 = 563 + 40）。
   把每行 `winfo_reqheight()` 加起来会**漏掉每行的 pady**（116 px），照那个数改窗口仍然不够。
2. **经验关系：日志区高度 = 窗口高度 − 495。** 14 行里**只有日志区带 `weight=1`**，
   所以高度缺口**全部由它承担**。

**"一次定宽度"是对的**：功能B 的速度标签最后只从进度条身上咬了 **2px**（424 → 426）。

#### 原始卡点记录（保留，供复查）

触发 STOP 条件 **4（需要改 UI 布局）**+ **2（需要拍板）**。

| 量 | 功能A 之前 | 功能A 之后 |
|---|---|---|
| `main` 需要的高度（含各行 pady） | 567 px | **603 px** |
| 窗口实际给的高度 | 480 px | 480 px |
| 缺口 | 47 px | **83 px** |
| 日志区实测高（`Text` 声明 `height=8` = **108 px**） | 61 px | **25 px** |

- 窗口 `680x520 + resizable(False, False)`，14 行 grid 里**只有日志区带 `weight=1`**，
  所以缺口**全部由它承担**；新增那行占 36 px。
- **缺口是既有的**（A 之前就超载 47 px，`height=8` 从来没兑现过），
  **但 61 → 25 是这一刀造成的**。
- 修法只有"窗口加高"或"按钮挪行"——**两条都是改 UI 布局**，撞硬约束 6，所以停下等裁定。
- 顺带量到：**宽度只剩 19 px 余量**（`main` 需 621 / 窗口给 640），
  功能B 的"速度 · ETA"会从进度条身上咬宽度 —— 建议与本次一并定。
- **既有的 `height=8` 从未兑现**这件事本身是一条**新发现的布局缺陷**，
  与功能A 无关，已作为 **T4** 进技术债表（§7.3）。

### 7.5.3 功能A 顺带修掉的一个夹具漏洞（**判据没动**）

首次全量回归 **17/18**：`auto_test_stage2d` 的 R3b/R4b 红，
实测拿到 `'D:\dcm_test\src_ftp_i'` —— **本套件上一个用例**留下的路径。

**根因**：功能A 之后每次 `_start_transfer` 都写 `~\.ftp_transfer_ux.json`、
每次构造 `FileTransferApp` 都读它。测试没改落点，于是跑一轮回归就会
**改掉真人"上次用的路径"**，且回归结果**取决于这台机器上一次跑过什么**。
`run_all.py` 的产物污染扫描**扫不到它**（只扫项目根，这个文件在家目录）。

**修法**：唯一入口 `auto_test_stage1.load_module()` 里按 **pid** 重定向
（`_artifacts\ux_state_<pid>.json`）并**在加载时删掉** —— 每个进程
（含每个 runner 子进程）都从"首次启动"开始，**那正是 R3b/R4b 断言的前提**。

**断言一个字没改**（仍是 `source_path == "" and dest_path == ""`）：修的是前提，不是结论。
修完重跑全量 **18/18 PASS**（10.0 分钟，TIME_WAIT 峰值 5885）。

---

## 7.6 功能B：实时速度 / ETA（2026-09-19 上午）

**状态**：✅ 落盘 + 验收（51/51）+ 冒烟（17/17）+ 全量回归 **18/18 PASS**（10.5 分钟）。

### 7.6.1 规格与落地（**工作令第四节，逐条对照**）

| 规格 | 落地 |
|---|---|
| 按**字节**加权，不是文件数 | 5 处 `_note_bytes(<该文件的字节数>)`，全在"文件真的落到目标上了"之后 |
| 10 秒滑窗 `(monotonic_time, bytes)` | `self._speed_window`（list，每 500ms 至多追加一条） |
| 瞬时速度 = 窗口字节 / 窗口时间 | 分母是**窗口的实际跨度**，不是常量 10.0（见 §7.6.3） |
| EMA `0.3*instant + 0.7*old` | `config.SPEED_EMA_ALPHA = 0.3`，首值直接用瞬时值 |
| **每 500ms** 刷一次，主线程定时器 | `_start_speed_poll` / `_poll_speed`，`SPEED_POLL_INTERVAL_MS = 500` |
| 与进度条独立 | 是**两条独立的 `after` 链**；进度条那条 150ms 且在本地路径上根本不启动 |
| <1MB/s → KB/s；≥1MB/s → MB/s | `_fmt_speed` |
| ETA 仅在（已传字节>0 且 已传时长>10s）时显示 | `_eta_text`，`SPEED_ETA_MIN_S = 10.0` |
| ETA 格式 秒 / 分秒 / 小时分 | `_fmt_eta` |
| 分隔符 `" · "` | `" · ".join(parts)` |
| 放在进度条右侧 | 是。**定宽**（按最长可能文案量出像素宽 + `pack_propagate(False)`） |
| 扫描期"扫描中…" / 传输期"速度 · 剩余" / 完成后"完成" | `_speed_text` 四种状态互斥穷尽；完成后选"完成"而不是清空（**清空后"传完了"和"从没跑过"长得一模一样**） |

### 7.6.2 ⚠️ **一处刻意偏离**：没有投递 `_post_ui("speed", ...)`

工作令写的是"每次 `_transfer_one` 成功 → **投递 `_post_ui("speed", file_bytes, 1)`**"。
**实现改成了锁保护的累加器**（`_speed_pending_bytes/Files`），由主线程轮询时取走。

**理由**：项目自己的 `FTP_PROGRESS_MAX_MSGS` 注释白纸黑字拒绝过这个写法 ——
"worker 每完成一个文件都投递会让 **20 万文件产生 20 万条 UI 消息**，
把消息泵和内存都压在无谓的进度刷新上"。本工具的主要场景就是几十万文件的 DICOM 批传。

**对外可观察的行为一个字都没变**（上表每一条都照做），变的只是 worker→主线程的搬运方式。
代价：`_speed_task_bytes` 只在 500ms 刻度上推进，不是实时的 —— 而它本来就只喂给 ETA。

### 7.6.3 三处**必须说清楚**的设计事实

**① 本地传输永远不会显示 ETA。**
ETA 只在**总数已知**（`self._total > 0`）时才算得出，而本地→本地/上传路径的
`_total` **按设计恒为 0**（阶段4 改成流式扫描，总数是"扫完才知道"）。
→ 本地：**只有速度**；FTP：**扫描结束后才有 ETA**。

**② ETA 是外推的，不是量出来的。**
本项目**从不统计"待传总字节"**，剩余字节只能估：
`(总文件数 − 已处理文件数) × 已传文件的平均大小`。
DICOM 常见的大小悬殊分布下这个估计会很粗。**宁可它粗，也不假装它准** ——
所以阈值卡得紧，且**不显示信心区间**。

**③ 大文件在传时速度会往下衰减。**
字节只在**文件完成**时记账，一个 200MB 的文件传到一半时它已搬的字节**一个都没计**。
这是工作令的规格直接推出来的（"每次成功 → 记账"），不是实现偷懒。

### 7.6.4 三个**真缺陷**（全部由本次新写的测试抓出）

| # | 缺陷 | 症状 | 是谁抓到的 |
|---|---|---|---|
| 1 | 窗口清空后 EMA **原地挂着旧速度** | 十秒没动静时界面**一直显示十分钟前那个速度** —— 最坏的一种显示：数字看着正常，但它描述的是过去 | 验收脚本 **S5** |
| 2 | 修完①后**合并了两种"窗口空"** | 任务**开局第一毫秒**就显示 `0.0 KB/s`，而此刻很可能正有一个 200MB 的文件传到一半 | 验收脚本 **T6** |
| 3 | 终态**漏取走累加器里最后那批字节** | 2000 个文件真传完，计数器里只有 **1942 个 / 1942000 字节** | 冒烟脚本 **B3/B4** |

**缺陷 3 是"两个脚本都要有"的实证**：验收脚本 51 条**一条都没抓到它** ——
它从来不经过累加器那一环（都是往窗口里塞样本）；反过来 S5/T6 那两条冒烟也碰不到。
一句话：**验收管算得对不对，冒烟管接没接上。**

### 7.6.5 ⚠️ **被抬高的审计基线**（最容易把回归改瞎的地方，逐条列出来）

功能B 新增了 `root.after` 调用点与两个方法，两个静态审计的**硬编码基线**必须跟着走：

| 脚本 | 常量 | 旧 → 新 | 依据 |
|---|---|---|---|
| `check_stage1_after_audit.py` | `EXPECT_AFTER_CALLS` | 11 → **15** | 新增 4 处：行号 **2730 / 2733 / 2747 / 3266**，**逐处写明了线程归属** |
| 同上 | `EXPECT_AFTER_FUNCS` | 7 → **9** | `_start_speed_poll` / `_poll_speed` |
| 同上 | `EXPECT_ASSERT_REFS` | 7 → **8** | `_poll_speed` 自带线程断言 |
| `check_stage1_ast_whitelist.py` | `WHITELIST` | **+2 个名字** | `_start_speed_poll` / `_poll_speed`，各自注明"主线程" |

**做法**：先跑工具拿到它自己列出的**新增调用点原始清单**（阳性对照的做法），
**逐处确认在主线程**，再改数字并写明理由 —— 那是这两个脚本 docstring 里写的既定流程，
阶段5 有先例（10 → 11）。**判据一个字没放宽**：改的是"现在有几处"，不是"几处算合格"。

### 7.6.6 `STATE_DB_FILE` 进了 `_knobs.KNOB_HOME`

**原因**：冒烟脚本必须**开着状态库**跑 —— "续传判定命中 → 整批跳过 → 速度必须是 0"
这个场景的前提是 `_should_skip` 的第 ① 条（库里有记录）。
库一关就永远命中不了跳过，那条用例会退化成一条**永远绿的空断言**。
而开库就必须改落点（默认在用户家目录），否则会重写真人的 `~\.ftp_transfer_state.db`。
与 `UX_STATE_FILE` **同一类、同一套纪律**，所以登记进 `KNOB_HOME`。

### 7.6.7 布局：**"一次定宽度"赌对了**

| 量 | 功能B 之前 | 功能B 之后 |
|---|---|---|
| 速度标签宽度 | — | **198 px**（按最长串实测钉死，不随手抖动） |
| 进度条宽度 | 424 px | **426 px** |
| 按钮组右边缘 / 该行右边缘 | 840 / 840 | **840 / 840**（仍贴着右边） |
| `main` 高度 / 日志区高 / 窗口 | 603 / 125 / 880x620 | **603 / 125 / 880x620** |

### 7.6.8 回归里唯一一次红：**不是功能B 干的**

第一轮全量回归 **17/18**，唯一红的是 `auto_test_stage2a` 的 `B1 任务已完成 [24.0s]`。

**先怀疑自己，再拿数**：

| 量 | 值 |
|---|---|
| 用例 B 工作量（单跑、空机） | **22.0 s**（= 用例 A 的 13.3s + 注入的 8.0s 延时） |
| 用例 B 的**等待预算** | **25 s** → 余量只有 3 秒 |
| **功能B 在整趟传输里的全部开销** | `_note_bytes` × 5000 = **0.9 ms** + `_refresh_speed` × 44 拍 = **0.07 ms** ≈ **1 ms / 22000 ms = 0.005%** |

**差三个数量级 → "是功能B 拖慢的"当场证伪。** 同一轮回归整体慢 17%
（10.0 → 11.7 分钟），stage2b 从 132.6s 涨到 194.4s —— 机器当时是重的。
那个 25 秒是当年拍的：注释写着"让任务持续 8 秒以上"，**漏算了 13 秒的固有传输耗时**。

→ 预算 **25 → 60 秒**，代码里写明这是**预算校准、不是判据放宽**
（B1 断言的仍是"任务真的跑完了"，挂死照样红）。
这条**第三类**（既不是放水，也不是基线更新）已写进 `_checks\README.md`。

### 7.6.9 定版 exe

* 新版：`文件传输工具.exe`，**13,059,226 字节**，SHA256 `2C646BEE6818B0674FDF81DF82D4CE93D239BD156796F2863D5B3FB414B953F1`
* 旧版存档：`旧版备份\文件传输工具_20260919_功能AB前.exe`（13,044,438 字节，
  SHA256 `A574A7B0…` —— 与 §7.4.10 记录的**第四刀定版逐字符相同**，确认存下的就是那个产物）
* 体积增量：**+14,788 字节**（功能A + B 的全部代码与注释）
* 启动验证：**通过**，窗口标题 `文件传输工具 v2.4`，常驻 **41.8 MB**
* **打包形态是 onefile** —— `Start-Process -PassThru` 拿到的是**引导器**（10 MB、无窗口），
  真正的 GUI 是它 spawn 的子进程。**只 kill 引导器会留下孤儿进程**
  （本次实测踩到：第一次验证后有个 41.8 MB 的 GUI 进程活了下来）。
  → 验证与收尾一律 `Get-Process | ? ProcessName -like "*文件传输*" | Stop-Process -Force`。

### 7.6.10 功能C / D 的侦察（**只侦察，不落代码**）

按工作令 §六，做完 A+B 后写了两份侦察文件，**没有动一行代码**：

* `_checks\_nightly\05_prep_C.md` —— 界面美化。**核心结论：C 会重新打开刚合上的尺寸盒子**
  （余量只剩 17px，换主题=换字体=换行高），且 ttkbootstrap 的 12 个 png / 3 个 json
  **不会自动进 PyInstaller 包**。三个待拍板问题在文末。
* `_checks\_nightly\06_prep_D.md` —— 多选源。**核心结论：D 不是 UI 功能** ——
  `get_file_state` 只按**裸文件名**查库（`state_db.py:285`），多源下两个同名同大小同 mtime
  的文件会让第二个被**静默跳过**。这是阶段2 花大力气消灭的那类静默数据丢失，
  而修它要动 **schema**，直接撞硬约束 7。三个待拍板问题在文末。

---

## 7.7 功能C1：界面换肤（ttkbootstrap / cosmo，**已落盘并验收**，2026-09-19）

裁定：C 分两个子步，**C1 = 最小化美化**（装 ttkbootstrap；只换 `ttk.Style()` 与主窗口
`FileTransferApp` 的控件；**不改 `ui_dialogs.py`**；只用**一个**主题、不做切换）。
**C2（扩展与主题切换）未开工**，等裁定。完整简报见 `_checks\_nightly\07_feature_c1.md`。
> ⤷ **后记（2026-09-19）**：C1 那句"**不改 `ui_dialogs.py`**"是 **C1 的范围**。
> 当天的裁定把 C2 的范围**缩到"只做对话框按钮的层次感修复"**，
> 于是 `ui_dialogs.py` **被改了**（只加了 `bootstyle`）—— 见 **§7.8**。
> C1 的验收里原本有一条 C21 钉着"ui_dialogs 里没有 ttkbootstrap"，
> 按裁定作废、**改写成了断言改后的事实**（不删，见 §7.8.5）。

### 7.7.1 主题选 **cosmo**，不是 litera

判据是裁定里给的"**更像医疗软件**"：cosmo 主色 `#2780e3` 是标准临床蓝；
litera 的 `#4582ec` 偏靛紫，且次要色 `#adb5bd` 淡到那条灰色提示文字对比度不够。
两者**行高与字体完全相同**（实测 `TkDefaultFont` 两边都是 Microsoft YaHei UI 9pt），
所以这是**纯配色取舍**，与尺寸无关。主题名写死在 `config.C_UI_THEME = "cosmo"`。

### 7.7.2 ⚠️ **版本 = 主题名空间**：钉死 `ttkbootstrap==1.20.4`

`litera` / `cosmo` 是 **1.x** 的主题名；**2.x 把它们删了**（2.2.3 实测
`theme_names()` 里没有），换成 bootstrap-light / sandstone / catppuccin 那一批。
而 `pip index versions` **两个版本都给**。你点名的两个名字都在 1.x → 钉 **1.20.4**。
**升级 2.x 前必须先改 `config.C_UI_THEME`**，否则启动即
`TclError: theme "cosmo" doesn't exist`。这段已写进 `config.py` 常量旁边。

### 7.7.3 尺寸：换肤把它**又撬动了 20px**（620 → **640**，余量 17px → **1px**）

| 量 | 功能B 落定（换肤前） | 功能C1 之后 | 差 |
|---|---|---|---|
| `main.winfo_reqheight()` | 603 | **639** | **+36** |
| 窗口 geometry 高 | 620 | **640** | +20 |
| **余量**（窗口给 − main 要） | **+17** | **+1** | −16 |
| 日志区（第 12 行） | 125 | **151** | +26 |
| `Text(height=8)` 的**声明值** | 108 | **150** | **+42** |
| 进度条宽 | ≈426（设计期估算） | **366** | **−60** |

* **那 36px 不是"主题把字加大了"**：ttkbootstrap **没有**动 `TkDefaultFont`
  （前后都是雅黑 9pt / 行高 17，`config` 与功能B 那些按像素算出来的宽度**一个没动**）。
  涨的是**日志区那个 `tk.Text` 的字体** —— 从 `TkFixedFont`（新宋体 10 / 行高 13）
  被 autostyle 换成了 `TkDefaultFont`（行高 17），8 行 ×4px + 边距 ≈ 42px。
* **进度条少的 60px 是按钮变宽吃的**：ttk 按钮自带 padding、tk 原生没有，
  实测四个按钮 req 宽 216 → **266**（+50），加标签外侧 padx ≈ +10。
  840 − 198 − 266 = 376，减 padx 即 **366**，与设计期估算 426 完全对得上。
  （`_verify_feature_b.py` 的 L4 门槛是 ≥350，现在只剩 16px 富余。）

**为什么是 640**：640 是裁定里给过的**上限**（`file_transfer.py` 存着
"窗口得 650，超过用户给的 640 上限"那句）。660 能给回 21px 余量，
但**越过上限就是设计决定、不是执行决定** → 停在这里等裁定（见 §7.7.9）。

### 7.7.4 ⚠️ 两个**静默**失败（都不会红）

1. **`ttk.OptionMenu` 会静默吃掉一个选项。**
   `tk.OptionMenu(master, var, value, *values)` 的 `value` **是菜单里的一项**；
   `ttk.OptionMenu(master, var, default, *values)` 的 `default` **只初始化变量、不进菜单**。
   照原签名机械搬运 → 菜单只剩 `"ftp"`，**用户再也选不回 `"local"`**，
   界面照样显示 `local`（那是变量初值），**只有点开菜单才看得见**，不报任何错。
   → 两个下拉框各多传一个 `"local"`；断言 **C9** 直接读菜单项确认 `['local','ftp']` 都在。
2. **`Bootstyle.update_ttk_widget_style()` 只返回样式名、不替你设上去。**
   cosmo 给 `TMenubutton` 的默认配色**就是主色**（实测 bg `#2780e3` / fg `#ffffff`），
   于是两个下拉框 + 开始传输 = **三块主色蓝抢视线**。
   修法 `Bootstyle.update_ttk_widget_style(om, "secondary-outline")` 之后
   **必须自己 `om.configure(style=...)`**；只调不设**不报错、样式名也不变**，
   是最容易误认为"生效了"的那种失败。现在两框是 `#ffffff / #7E8081`，
   与「浏览」「⚙」同款（断言 C17/C18 守着）。

### 7.7.5 ⚠️ 一条**此前写进文档的错话**，已就地更正

`05_prep_C.md` §3.1 与 `file_transfer.py` 注释里都写着"ttkbootstrap 的主题
**只作用于 ttk 控件**，裸 `tk.Button` / `tk.Label` 不会跟着变"。**这句是错的。**
实测（同进程、挂 `Style` 前后各量一次）：`tk.Label` bg `SystemButtonFace→#ffffff`、
`tk.Button` `→#2780e3`、`tk.Entry` `SystemWindow→#fdfdfe`。

机制：ttkbootstrap 在 **import 期**执行 `Bootstyle.setup_ttkbootstrap()`，
把 `TK_WIDGETS` 里每个类的 `__init__` 换成自己的包装，包装里调
`update_tk_widget_style(self)` —— **直接改控件属性，与解释器无关**。

**换控件类仍然是对的，但理由换成实测的两条**：
① **几何不跟着变**（tk 原生控件拿不到主题的 padding/relief/边框；实测声明高
`Label 23→21  Button 26→33  Entry 23→31  Spinbox 23→31  Radiobutton 27→17
Checkbutton 27→17`，有增有减最大 10px，14 行总高就是这些加出来的，
**直接决定 640 这个盒子成不成立**）；
② **状态色不跟着变**（hover/pressed/disabled/focus 归 ttk 的 `style.map` 管，
而本界面**开局就有一排禁用按钮**，那正是用户第一眼看到的）。

### 7.7.6 ⚠️ `ui_dialogs.py` **0 行改动，但它看起来变了**

裁定的原话是"**不改 `ui_dialogs.py`**（3 个对话框保持原样）"。**代码确实没动**，
**但它被库从下面染了色**（机制即 §7.7.5）。实测 FTP 设置对话框：
Label 底 `SystemButtonFace→#ffffff`、Entry `SystemWindow/sunken→#fdfdfe/flat`、
Button `SystemButtonFace→#2780e3`。**方向是变好**（白底扁平，与主窗口一致）。

**代价**：三个按钮（测试连接 / 保存 / 取消）**全是主色蓝**，层次感没了
（主窗口里用 `bootstyle` 修过层次，对话框里**没法修 —— 改它就越界了**）。
→ **要不要把对话框也做正确，属于 C2 的范围**，等裁定。

> ⤷ **后记（2026-09-19）**：C2 裁定**就是修这一条**（"只做对话框按钮的层次感修复"）。
> 已落盘：**3 个全蓝 → 1 个实心主按钮 + 2 个白底描边**，实测 **3 → 1**，见 **§7.8**。
> 上面那句"改它就越界了"里的"界"，指的正是 **C1 当时的界** —— 它**已经按裁定挪过了**。

### 7.7.7 打包：**必须用 `文件传输工具.spec`**（手敲命令打出来的 exe 一点就崩）

* 裁定要求"打包时显式 `--add-data` 打包 ttkbootstrap 的 png"。**去盘上数过，
  这句话在 1.20.4 上无对象可指**：`05_prep_C.md` §1 那张表量的是 **2.2.3 的 wheel**；
  1.20.4 实测全包 = `.py` 38 / `.pyi` 1 / `py.typed` 1 / `localization\README.md` 1，
  **纯 Python、零二值资源**。它画进度条/单选/复选靠 PIL 现画
  （`style.py:1562` `ImageTk.PhotoImage(Image.new("RGB", hsize, background))`，
  全文件 51 处 `PhotoImage` / 41 处 `ImageTk`）—— **没有文件要读**。
* **但那条指令的意图照做了，而且做得更全**：`collect_data_files('ttkbootstrap')`
  + `collect_submodules('ttkbootstrap')`（38 个子模块全登记为 hiddenimports ——
  它有一批**按字符串名动态取**的东西，PyInstaller 静态分析跟不到）
  + 显式 `PIL._tkinter_finder`（**缺了它 exe 一点就崩，且只在打包后暴露**）。
* **`文件传输工具.spec` 从今天起是项目正式文件，不是中间产物。**
  此前 README / 文档里那句"spec 是自动生成的、可以删"**作废**。
* 新 exe：**20,770,102 字节**（旧 13,059,226）—— 净增 **7.71 MB**，
  增量几乎全是 **PIL**（ttkbootstrap 本身纯 Python）。旧版存档
  `旧版备份\文件传输工具_20260919_功能C1前.exe`。

### 7.7.8 新 exe 的**完整 100 文件传输**验证（裁定点名"不只是启动"）

脚本 `_checks\_verify_exe_c1.py`（新建，**17 条断言 E1~E17**，**5/5 复跑 PASS**）。
靠 `USERPROFILE` 重定向把 exe 的三个家目录文件全关进
`_checks\_artifacts\exe_c1\home\`，**真实的 `~\.ftp_transfer_state.db` /
`~\.ftp_transfer_ux.json` 一个字节没碰**（E16 守着）。结果：

* E1~E6 exe 存在 / 无残留实例 / 夹具 100 文件 / 目标空 / 临时家目录 ux 就位 / 启动且标题对
* E7~E10 截窗口图 → 定位「开始传输」→ 尺寸 148×66 物理（按钮不可能只有 24px 宽）→ 点中
* **E11 目标目录 100 个文件 / E12 逐字节一致 / E13 目录结构保留**
* **E14 界面自己弹出「传输完成：复制 100 个，跳过 0 个文件」**
* E15 关掉模态框后主窗口正常退出 / E16~E17 产物隔离成立

**这个脚本前后写坏了五轮，五轮的根因各自都伪装成了别的问题** —— 全部记在
简报 §9.2。前四轮已在上文各类"静默失败"里体现；**第五轮最值得记**：

> E11~E14 全红（0 个文件）而 E1~E10 全绿，截图上路径回填好了、按钮还是蓝的、
> 日志只有一行 —— **点击根本没送到**。以为又是"位置算错"，真根因是
> **`SetCursorPos` 会静默失败**（调了、返回了、光标没动）。
> → 加 `GetCursorPos` **读回确认** + 判"点完之后按钮有没有**变灰**" + 最多 4 次重试。
> **修完后连跑 3 轮专钓这个偶发，第 2 轮当场抓到活体复现**：
> `第1次 光标到位=False → 第2次 光标到位=True`（**同一坐标**）。

**两条普适教训**（已并入本项目的"判据要钉必然结果"传统）：
**"我调了这个 API" ≠ "这个 API 生效了"**；**"找到了" ≠ "找对了"**。

### 7.7.9 ✅ **已裁定（2026-09-19）：选 B，抬到 660；上限 640 → 680**

> **裁定原话**：「**1px 余量等于 0 余量**，任何字体/主题微调都会吃掉日志区」；
> 「加高 20px 用户感知不到，但**工程差距巨大**」；
> 「我之前给的『600~620 上限』是**拍脑袋的**，**实测 640 是下界**」。

落地：`file_transfer.py` 的 `self.root.geometry("880x660")`，
同步 6 处判据/注释基线（`_verify_feature_b.py` L10、`_verify_feature_c1.py` C14 + setup、
`_verify_feature_a.py` 两处注释、`_probe_c1_rows.py` / `_probe_c1_bar.py` / `_probe_exe_rect.py`）。
**需求高不变（639），窗口 640 → 660，余量 1px → 21px**，实测见 §8.1 当前快照。

下表是**裁定前**的三个候选，留档：

| | 做法 | 余量 | 代价 |
|---|---|---|---|
| **A（当时现行）** | 保持 **640** | **1px** | 贴着上限，薄 |
| **B（✅ 已采纳）** | 抬到 **660** | 21px | 上限随之抬到 **680** |
| **C** | 回 **620** | −19px | L8 变红，必须放宽判据 —— **不建议** |

**这 1px 的风险有多大（如实说）**：不会撑破窗口（`resizable(False, False)`），
超出部分只会**压日志区**；日志区下限裁定已放到 **100px**（现在 151px），
所以失败是**有界的、可见的**，不是"看起来正常其实坏了"。
但**任何一侧多 1px 就重新开始挤日志区** —— 而功能A 的教训正是
"这个窗口的每一行都是从日志区身上借的高度"。

> **根没拔**：尺寸仍是**人肉量出来的常数**。C1 就是第四次证明这一点 ——
> 换主题=换字体=换行高，余量从 17px 掉到 1px。见 §7.5.2 / T4。

### 7.7.10 判据改动：**总共 1 条判据 + 1 个探针 + 1 处注释**

侦察文档 §6 预计"L2~L10 多条会红"，**实测只红了 L10 一条** ——
因为换肤**没有动 `TkDefaultFont`**，而 L2/L3/L4/L5 的期望值全是**算出来的**、不是写死的。

* **`_verify_feature_b.py` L10**（唯一判据改动）：`880x620` → `880x640`。
  **不是放宽** —— L10 守的是"尺寸这个常数有没有被悄悄改掉"（回归哨兵），
  改的是**常数本身**；L8 那条不等式 `used <= avail` **一个字没动**，实测 639 ≤ 640 才绿。
* **`_probe_size.py` L57**（是探针不是判据）：`app.start_btn.cget("font")` →
  `tkfont.nametofont("TkDefaultFont")`。因为 `start_btn` 现在是 **ttk 按钮**，
  而 **ttk 控件没有 `-font` 选项**，原句会 `TclError` 让整个探针跑不起来。
* **`_verify_feature_a.py`：判据 0 处改动**，直接绿（L5 的期望值是**问控件要的**、
  L6 是算出来的不等式）—— **当初拒绝写死 `680x520` 的那个决定，这次省掉了一轮改判据。**

### 7.7.11 回归与验收

* `_verify_feature_c1.py`（新建，39 条）：**39/39 PASS** —— 挡的是换肤特有的静默失败
  （主题没挂上 / 菜单少一项 / 样式绑在**别的** Tcl 解释器上），
  **不截图不肉眼看，去问控件自己**。
* `_verify_feature_b.py` PASS（改动见 §7.7.10）/ `_verify_feature_a.py` PASS（0 改动）/
  两个冒烟 PASS。
* **全量回归 `run_all.py`：18/18 PASS**，11.0 分钟，`TIME_WAIT` 峰值 5827，产物污染 PASS。
* ⚠️ **回归第一次跑了 FAIL，值得记**：18 个套件**全绿**，但收尾的"产物污染"检查**红**了 ——
  项目根多了个 `__pycache__`。**是我自己造的**：手敲了一句 `python -m py_compile`，
  而 `run_all.py` 里**专门有一段注释**警告"别用 `-m py_compile`，它默认把 .pyc 写在源文件旁边"。
  **那句注释警告的就是我这一下。** 删掉、重跑，18/18 + 污染 PASS。
  （记下来是因为：说明这条检查**有效**，且它抓到的是**写它的人**。）

---

## 7.8 功能C2：对话框按钮的主次层次修复（**已落盘并验收**，2026-09-19）

**裁定依据**：七节裁定「二、C2：做，但**只做对话框按钮层次感修复**」。
**范围被用户钉死**：只给 `ui_dialogs.py` 里的按钮加 `bootstyle`，
不做主题切换 / 字体调整 / 布局改动 / 颜色自定义；不动控件结构、位置、顺序、名称。
**验收原话**："截图确认 FTP 设置对话框的 3 个按钮不再是『三蓝一片』，而是主按钮 + 次按钮层次分明。"

详细简报：`_checks\_nightly\08_feature_c2.md`；截图 `_checks\_nightly\c2_dialog_shots\`。

### 7.8.1 落地清单

| 项 | 落地 |
|---|---|
| 加 `bootstyle` 的按钮 | **7 处**（设置框 3 + 浏览框 3~4，后者看 `select_mode`） |
| 结构 / 位置 / 顺序 / 名称 | **一个字未动**（冻结值断言 K7/K9 逐个比对文字 + 顺序 + `pack side`） |
| 主题切换 | 无。仍只有一个主题，名写死在 `config.C_UI_THEME`；新增断言 **K22b** 把这条边界变成可执行的 |
| 字体 / 颜色自定义 | 无。用的全是 cosmo **自带**的 bootstyle，**没有一处硬编码色值** |
| 布局 | 无。控件没增删、没换父容器，`width=10` 也原样（K8） |

### 7.8.2 ⚠️ 必要代价：**按钮的类必须一起换**，并因此多了一行 import

`tk.Button` **不认** `bootstyle=` —— 当场实测 `TclError: unknown option "-bootstyle"`。
而用户给的范围是"只加 bootstyle"，在 Tk 里要让这句话成立**没有第二种实现方式**：
把按钮类换成 `ttkbootstrap.Button`（与 **C1 在主窗口用的是同一个手法**）。
于是 `ui_dialogs.py` 多了一行 `import ttkbootstrap`。

**为什么不构成"引入新依赖"**：ttkbootstrap 早已是本项目的唯一第三方依赖
（`file_transfer.py:21`），本次只是让**第二个 UI 文件**也用它。
三条真正的边界一条没动：`config` 仍不 import 它（C19）、
`ftp_client` / `state_db` 仍不 import 它（纯 worker 层）。
那条实测报错被固化成断言 **K11**，将来不必回来读注释。

### 7.8.3 层次分档（`cosmo` 自带，无一处自定义色）

| 位置 | 按钮 | bootstyle | 解析出来 |
|---|---|---|---|
| FTP 设置 | 保存 | `primary` | 实心 `#2780e3` / 白字 |
| FTP 设置 | 测试连接、取消 | `secondary-outline` | 白底 / 灰字 `#7E8081`（与主窗口「浏览」「⚙」同款） |
| FTP 浏览 | 选择当前目录 | `primary` | 实心主色 |
| FTP 浏览 | 选择当前文件 | `primary-outline` | 白底 / **主色字** |
| FTP 浏览 | FTP 设置、取消 | `secondary-outline` | 白底 / 灰字 |

**唯一一处裁量**：「选择当前文件」取 `primary-outline`（第三档）。理由：
它与「选择当前目录」**只在 `select_mode="file"` 时同时出现**，
两个并排实心块**就是"几块蓝"**，正是 C2 要修的东西；但两者是**同一角色**
（"就用当前选中的这个"），谁也不能降成次要 → 取中间档。
**事实**：当前 app 只走 `select_mode="dir"`（`file_transfer.py:843`），该分支**到不了**，但代码在。
**用户若不同意这一档，一句话即可改回 `primary`。**

### 7.8.4 ⚠️ 尺寸：固定 360x360 的余量 **44 → 37px**（先量后改）

`FTPSettingsDialog` 是 `geometry("360x360")` + `resizable(False, False)` ——
**高度写死、用户也拉不动**，而 `ttkbootstrap.Button` 比 `tk.Button` **高 7px**（26 → 33）。
所以"加高按钮"**本来有可能**把按钮挤出下沿，而 **Tk 不报错、会静默切掉**——
C1 那个尺寸盒子的同一个形态。本次**先跑 `_probe_c2_fit.py` 量出改前的 316 / 44px 余量**，
确认加得下才动手。改后 **323 ≤ 360**，余量 **37px**，并写成常驻断言 **K12**
（判据是"内容 ≤ 窗口"这个**不等式**，不是某个具体数字——数字会随字体变，不等式不会）。

| 量 | 改前 | 改后 |
|---|---|---|
| 内容需要 | 266×316 | **326×323** |
| 窗口 | 360×360 | 360×360 |
| 余量 | 94×44 | **34×37** |

### 7.8.5 ⚠️ C1 的断言 **C21 被这次裁定作废** —— 改写，不删

`_verify_feature_c1.py` 原有的 `C21 ui_dialogs.py 里没有 ttkbootstrap` 钉的是 **C1 的范围**。
C2 裁定**就是要动对话框**，这条按设计失效。**没有删** —— 删了等于"范围被改过"这件事
没有任何痕迹，复核者只会看到"这里本来就没有检查"。改成断言**改后的事实**：
`C21 ui_dialogs.py 引入了 ttkbootstrap（C2 裁定改过 C1 的范围，见简报 08）`；
并**新增 C22b** 把 C2 的边界变成可执行断言：`ui_dialogs.py` 里不许出现
`Style(...)` / `theme_use(...)`（扫 AST，注释不算）。

### 7.8.6 ⚠️ `_verify_split.py` 早就红着，C2 又添两条 —— **没动它**

跑了一次（它**不在常驻回归里**）：C1 起就红的 `FileTransferApp` AST 差异 + 一串 C1 新增名；
**C2 新增** `FTPSettingsDialog` / `FTPBrowserDialog` 进"名字相同但 AST 不同"名单。
这正是 `run_all.py` 注释里写明它"**对功能阶段没有判别力**"的那一类。
**一个字都没改** —— 改它就是削弱一条证据链。四份 `.bak` 基线仍在盘上。

### 7.8.7 判据改动与验收

* **新建** `_checks\_verify_feature_c2.py`（**22 条**，含阳性对照 K1/K5/K13）→ **22/22 PASS**。
* **改写** `_verify_feature_c1.py` 的 C21（范围变更）+ **新增** C22b → 全套 PASS。
* **新建** `_checks\_probe_c2_fit.py`（改前/改后几何与配色，一次性探针）
  与 `_checks\_probe_c2_shots.py`（截图，**"改前"那张自证过**：复原出来的
  类/尺寸/主色块数必须逐个等于真实改前代码的冻结值，对不上就 `exit(1)` 不出图）。
* **回归（C2 之后，权威轮）**：**18/18 PASS**，**11.6 分钟**，`TIME_WAIT` 峰值 **5848**，
  产物污染 **PASS**（本轮 **88 个产物**全在 `_checks\_artifacts\`）—— 即 §8.1 的**新当前快照**。
  跑之前先确认过项目根干净（无 `__pycache__` / `.pyc`），没有重演 §7.7.11 那次自造的假红。

### 7.8.8 ⚠️ 打包：**差一点交付一个不含 C2 的 exe**（约束 4）

PyInstaller 的产物落在 **`dist\`**，**项目根那份 `文件传输工具.exe` 不会被动到** ——
拷贝之前量过，三项纹丝不动（20,770,102 字节 / 08:54:04 / `DC980B37…`），
也就是**当时根目录躺着的还是 C1 那个旧包**。

**判据（通用形式）："程序能启动"证明不了"启动的是我要的那份代码"。**
只把 exe 双击一下看窗口起不起来，对着**旧 exe 也会全绿**。

所以验收脚本 `_checks\_verify_exe_c2.py` 去**包的里面**看（**14/14 PASS**）：
从 onefile 的 exe 里取出编译后的 `ui_dialogs`，在它的常量里找 C2 的签名 `bootstyle`。

* **A4** 新 exe 的 `ui_dialogs` **有** `bootstyle`；**A5** 取值集合 ==
  `{primary, primary-outline, secondary-outline}`（与源码一致）；
* **A6** 【模块级对照】本阶段未改的 `ftp_client` **没有** `bootstyle`；
* **A7/A8** 【**配对阳性对照**】同一方法对着**改前那个 exe**跑 → **搜不到**、集合为空。

> **A7/A8 才是重点。** "搜到了 `bootstyle`"单独看**没有判别力** ——
> 也可以解释成"这词在 ttkbootstrap 里到处都是、搜串了"。
> **同一方法、两个 exe、相反结果**，才说明它能区分"有 C2"和"没有 C2"。

B 组（启动）：标题 `文件传输工具 v2.4`、**客户区实测 880x660**（660 那步也进了包）、
抬起窗口后截图非空并**人眼看图确认**（`_artifacts\exe_c2\exe_main.png`）、
关窗后进程自己走干净不留僵尸。

**`_verify_exe_c1.py` 没有重跑**（它是 C1 的 100 文件传输验收，要几分钟）——
C2 没碰任何传输路径。**这是判断不是省略**，要补跑说一声。

---

## 7.9 D 的只读侦察：多源同名文件**会静默漏传**（2026-09-19）

**依据**：七节裁定「四、探针：算侦察，可以写」+「五、执行顺序 6」。
**性质**：**只读** —— 不改生产代码；临时目录 `D:\dcm_test\multisrc\` + **探针私有状态库**；
用户真实数据有 **P0-a / P0-b** 两条断言逐字节比对（大小 + mtime）守着，两项均 PASS。
简报：`_checks\_nightly\09_probe_multisrc.md`。

### 7.9.1 结论（**32 条判据**；初版 31 PASS / 1 FAIL，那条 FAIL 是探针自身产物，
按裁定①修正收尾后 **32/32 PASS** —— 见 §7.9.4）

按裁定的 **D-a（多个目录）+「每个源一个任务」** 跑两条任务：

| 你的问题 | 答案 |
|---|---|
| 目标盘应该有 **几个**文件？ | **2 个** |
| 实际**几个**？ | **1 个** |
| 第二个任务被**静默跳过**了吗？ | **是**：报「复制 0 个，跳过 1 个」，不报错、**不留覆盖审计** |
| 界面告诉用户什么？ | **「传输完成：复制 0 个，跳过 1 个文件」** —— **看起来像成功** |

### 7.9.2 五个场景：漏传**只在两个条件同时成立**时发生

| 场景 | 唯一变量 | 任务 2 | B 的数据到了吗 | 目标盘 |
|---|---|---|---|---|
| **S1**（原样场景） | 同名 + **同大小** + **同 mtime** + 同路径 | 复制 0 / **跳过 1** | **否** | **1**（期望 2） |
| S2 | 大小也不同 | 复制 1 | 是 | 1 |
| S3 | mtime 也不同 | 复制 1 | 是 | 1 |
| S4 | 相对路径不同 | 复制 1 | 是 | **2** ✅ |
| S5 | 路径不同 **+ flatten=True** | 复制 0 / **跳过 1** | **否** | **1** |

**"同名" 且 "大小与 mtime 都撞上"** 才漏；**改动任何一个**变量，漏传就消失。
—— `_should_skip` 那六道闸门"宁可重传不可漏传"挡的是**重复传输**，
挡不住**"两份不同的文件被当成同一份"**。

### 7.9.3 机制：问题**精确地**落在 `files` 表的键上

```
files 表主键：['filename']     ← 单列，裸文件名：全库每个文件名只允许一行
M2  S1 两轮跑完，库里 IM_0001.dcm 只有 1 行     [行数 1]      PASS
M3  该行记的 src_path 是**源 A**               [最后写入者胜] PASS
M4  tasks 表里**两条任务**都在（任务边界没坏）  [2 行]        PASS
```

**M4 是这次最关键的一条**：`tasks` 表好的，**任务边界没坏** ——
所以"每个源一个任务"这个做法**单独并不能解决漏传**，**绕不开那张表**
（这正是 Q2 / 硬约束 7 的岔路口）。两个源的同名文件不是"查不到"，是**存档时就互相覆盖了**。

### 7.9.4 ⚠️ 唯一那条 FAIL（Z3 stderr 无 Traceback）—— **已定位为探针自身的产物**

红的是 `tkinter.Variable.__del__` 抛 `RuntimeError: main thread is not in main loop`（7 次），
性质是 **"Exception ignored"**。**没有当成噪声一笔带过**，三步查证：

1. **全量扫**：只有这一种异常，**没有**别的类型夹在里面（排除"被吞掉的 worker 异常"伪装）；
2. **复跑 3 次**：Traceback 行号**完全一致**（67,73,79,85,91,97,103,109）→ **确定性**，不是 GC 时机；
3. **隔离实验**（新写 `_checks\_probe_vardel_isolate.py`，**探针文件一个字不改**）：

| 跑法 | 次数 | Z3 |
|---|---|---|
| 只跑 S1 / 只跑 S2 / 只跑 S3 | **各 0** | PASS |
| S1+S2 / S2+S3 / S1+S2+S3 | **各 8** | FAIL |

→ **只与"同一进程里建/拆多个 `FileTransferApp`"有关，与跑哪几个场景无关**。
探针每场景新建 `FileTransferApp(tk.Toplevel(tk_root))` 再 `app.root.destroy()`
（脚本 300 / 390 行），**上一个 app 的 `Variable` 被下一个 app 的 worker 线程回收**。
旁证：按生产方式驱动 app 的套件（`_verify_feature_a.py`、`auto_test_stage1/2a`…）
都用 `FileTransferApp(tk_root)`，它们的同类判据**都是绿的**。

**当时的处置：没有动探针。** 它是用来定 Q2 的证据，改一下让它变绿会让整条证据链说不清。
两条可选的收尾摆出来等裁定：① 探针 `destroy()` 后补 `del app` + `gc.collect()`（判据不放宽）；
② 把 Z3 改成"除已知关机噪声外无 Traceback"并**写在判据名里**。

#### 裁定与落地（「四、Z3 处置：**选①**」；**不选②**）

**选①** —— 改收尾，**判据一条不放宽**。**不选②** 的理由是你给的：
把噪声豁免**写进判据名**等于把噪声埋进判据里，**以后真出异常会被这条豁免盖住**。

改动只有两处，**全在收尾，判据/场景/断言一个字节没动**：
1. 头部 `import gc`；
2. `app.root.destroy()` 之后补 `del app` + `gc.collect()` ——
   让循环引用**确定地在主线程、当前 app 收尾时**收掉，而不是被下一个 app 的 worker 线程捡走。

**复跑：`exit=0`、`Variable.__del__` 次数 **0**、`PASS=32 FAIL=0`、Z3 PASS。**

**并逐条核对了"实质结论有没有被顺手改掉"**（改证据时最该做的一步）：

| 判据 | 值 | 与初版比 |
|---|---|---|
| S1-1 / S5-1 B 的数据没到达目标 | `b'AAAA'`（期望 `BBBB`） | **相同** |
| S4-3 目标盘 2 个文件 | `['S001\IM_0001.dcm','S002\IM_0001.dcm']` | **相同** |
| M2 `files` 里只有 1 行 | **1** | **相同** |
| M4 `tasks` 里两条任务都在 | **两行** | **相同** |

**即：Z3 变绿是"收尾时机"改对了，不是"把结论改淡了"。**
§7.9.1 / 7.9.2 / 7.9.3 的全部结论**原样成立**（那 32 条与 Z3 无关）。

---

### 7.9.5 D-1 的完整方案（**只出方案，没写代码**）

裁定「六、下一步 1」要求先出方案。已落盘：`_checks\_nightly\10_prep_D1.md`。
要点（详细推理在文件里，**5 个岔路口等你裁**）：

| 项 | 方案 |
|---|---|
| **schema** | `files` 主键 `(filename)` → **`(filename, src_root)`**，两列均 `NOT NULL`；新增 `idx_files_dst`；`overwrites` 建议加 `src_root` / `prev_src_root`；`DB_SCHEMA_VERSION 1→2`；**`tasks` 一个字不改** |
| **迁移** | **推荐 A（迁移）**：你的尺子是"超过 30 行选 B"，实测 **28 行**（不含注释）→ 按你自己的尺子选 A。另有两条独立理由：**保住续传记录**（B 的代价是几百 TB 全库重传）+ **有 `.v1.bak` 可回滚**；且回填不上的行给 `''`，**失败方向是"多传一次"不是"漏传"** |
| **受影响函数** | `state_db.py` **7 个要动**（`mark_done`/`mark_failed`/`mark_src_deleted`/`get_file_state`/`record_overwrite`/`maintenance`/`ensure_schema`）、**3 个明确不动**（`iter_failed`/`count_failed`/`count_failed_writer` —— 按 `task_id` 取，而"每源一任务"使任务号天然就是源作用域）；`file_transfer.py` **2 个签名**（`_start_db_writer`，两处调用点 956 / 3324）+ **4 处调用点** + 新增 `self._db_task_src_root`。**4 处 `_should_skip` 调用点一个都不改**（src_root 从 `self` 取，不进签名） |
| **跳过判定** | 六道闸门**一道没动**，只是查询从 `(文件名)` 变成 `(文件名, 本源根)` → 源 B 查不到自己那一行 → **第 ① 条即返回 False → 真的传** |
| **UI** | 三形态待选；**先写 `_probe_d1_rows.py` 实测 Listbox 的 `reqheight`**（窗口只有 **21px 余量**，07b 的教训）；**兜底规则**：源列表为空 → 回落 `source_path`（**9 个测试文件直接 `source_path.set()`**，不兜底则整个回归必红） |
| **⚠️ 撞硬约束 6** | D-a 的 UI 改动是**布局变更**，而裁定「七」只解除了**硬约束 7**。我按"§三 是对 6 的定向解除"理解并出了方案，**但需你一句明确的话**（否则按 STOP 条件 4 应停下） |

**D 的生产代码：一行未写。**

> ⚠️ **本节有一处已被 §7.9.6 取代**：上面写的「迁移实测 **28 行**」是
> **没有把 `overwrites` 两列算进去**的数。最终稿（含那两列）是 **本体 30 行 / 含分支 34 行**
> —— 正卡在"超过 30 选 B"的刀刃上，见 **§7.9.6**。其余各行的结论不变。

---

### 7.9.6 D-1 最终落盘方案（**实测后锁定**，2026-09-19）
**简报**：`_checks\_nightly\11_d1_final.md`（上一份 `10_prep_D1.md` 是骨架，这一份是定稿）

**第 0 步探针 `_checks\_probe_d1_rows.py` 已跑通**（5 条守卫判据全绿：P0-a/P0-b 产物隔离、
B0-a 基线复现 639、R1 复位判据）。**只读**：只 `pack_forget`/`destroy` 运行期临时控件，
生产代码一行未动；状态库走 `knobs.inject("STATE_DB_FILE", …)`。

#### ⚠️ 两条实测发现，**纠正了原方案**

1. **`ttkbootstrap` 1.20.4 里根本没有 `Listbox`**（实测抛 `AttributeError`）。
   列表**只能用原生 `tk.Listbox`** —— 它不在 ttk 主题体系里，默认是凹陷边框 + 系统配色，
   直接放上去是"跟旁边不是一套皮肤"的方块。**处置**：手工对齐 cosmo（6 个选项，
   `selectbackground` 用主题主色 `#2780e3`）。**不是新依赖**（`tk.Listbox`/`simpledialog` 都是标准库）。
2. **宽度根本不是问题**：加完 `＋/－` 之后这一行需求宽 **411**，`main` 需求宽仍 **625**（窗口 880）
   → **余量 255px**。（高度是**整行取最大**、宽度是**整行求和**，两个都量了。）

#### 实测数字（**决定了窗口尺寸**）

> **最要紧的一个数**：源路径那一行的需求高**本来就是 33px**，
> 是 `浏览` / `⚙` 两个 `ttkbootstrap.Button` 顶着的，**不是 Entry**（Entry 只有 31）。

| 列表 | 列表高 | `main` 需求高 | 窗口 660 不变 | 窗口抬到 N |
|---|---|---|---|---|
| `height=1` | 22 | 639 **(+0)** | 日志区 171 ✅ | 660 → 171 |
| `height=2` | 40 | 646 **(+7)** | 日志区 164 ✅ | 670 → 174 |
| **`height=3`** | 58 | **664 (+25)** | 日志区 146 ✅ | **690 → 176** |

**定：窗口 660 → 690，上限 680 → 710，选 `height=3`。**
`height=1` 零代价但只能看见一个源（等于抹掉 D-a 的意义）；而你裁定的场景原话是
**「任务 2/3 进行中」**，预期就是 ≥3 个源。**关键：日志区不是被借高度** ——
今天 171px → 之后 **176px，反而净增 5px**（正合 07b 定的规矩；上限按 07b 算法 = 窗口 + 20）。

#### UI 最终形态（形态 a）

`Entry` → `tk.Listbox(height=3)`（**同一个 pack 位置/同一个 `side,fill,expand,padx`**）
＋ **新增一个 `－` 按钮**（`secondary-outline`，与 `浏览`/`⚙` 同款，沿用 C2 定的"次要动作用描边"）。
**`浏览` / `local▾` / `⚙` 位置、名字、顺序、样式全不动**，只有 `浏览` 的**语义**从"填进输入框"变"追加到列表"。

⚠️ **补一个能力丢失**：换成列表后**没法再打字输路径**了。处置是往 `浏览` **已有的菜单**
（`_pick_local_source`，`file_transfer.py:851`，已有「选择文件」「选择文件夹」）**加第三项「手工添加…」**
（`simpledialog.askstring`，约 6 行）—— 而不是再放一个 Entry（那会变成**两个真相来源**）。

滚动：**不加可见滚动条**（那会多一个控件），靠 `Listbox` 原生方向键/PgUp/PgDn ＋ 绑一个
`<MouseWheel>`（约 3 行）。**"隐藏的滚动"要写进 README** —— 是体验陷阱。

**每项旁「×」没做**（要自建可滚动 Frame，Tk 里出名的坑），保持 `－` 删选中项。

#### schema 迁移最终稿

`files` 主键 → `(filename, src_root)`（两列 `NOT NULL`）＋ `idx_files_dst`；
`overwrites` **只加两列不重建**（`src_root` / `prev_src_root`，可空，O(1)）；`DB_SCHEMA_VERSION 1→2`；
**`tasks` 一个字不改**。

**⚠️ 迁移行数正卡在你那条线的刀刃上 —— 我没有替你抹平**（`_migrate_v1_to_v2` 全文在 11_d1_final.md §4.3）：
**本体 30 行**（不含注释/空行），**含 `ensure_schema` 新增分支 = 34 行**。
字面读「超过 30 行选 B」→ 30 没超过 → **A**；含分支读 → 34 → **B**。
**推荐 A**，三条理由：① **B 的代价是几百 TB 全库重传**，而那条尺子防的是"迁移逻辑膨胀成小项目"，
不是"宁可丢续传记录也要少写几行"；② **有 `.v1.bak` 备份**可回滚；
③ **`BEGIN IMMEDIATE` / `COMMIT` 让它原子** —— SQLite 的 DDL 是**事务性**的，
中途出错 → 事务未提交 → `ensure_schema` 现有的 `finally: conn.close()` 把它丢掉 → **库原封不动**。
（所以**不需要** try/except 回滚，也**不需要** `PRAGMA table_info` 幂等检查 ——
迁移由 `schema_version == '1'` 唯一门控，只会跑一次。）

**回填方向**：回填不到 `src_root` 的行（`task_id` 为 NULL / 为 `-1` 的回滚模式行 / 任务行不存在）
给 **`''`** —— 空串永远等于不了任何真实源根（`_start_transfer:904` 显式拒绝空源路径）→
那些文件 `_should_skip` 第 ① 条即 False → **下次重传**。**方向是"多传一次"，不是"漏传"。**

#### ⚠️ 一处**超出字面授权**，如实标出来

裁定给的是「**硬约束 7 在 `files` 表范围内解除**」，而 `overwrites` **不是 `files` 表**。
仍做进去了，理由：**不加这两列，裁定 §五 要的那条审计就"看得出发生了覆盖、看不出谁覆盖谁"**，
而 §五 原话正是「→ 记日志 + 写 overwrites 审计」。**删掉那 2 条 `ALTER` 即撤回**，日志照记。
（**不碰 `tasks` schema`、不引入新依赖** —— 两个"停下问我"的条件一个都没触发。）

#### `find_dst_owner` 最终稿（裁定「五：必须补」）

```python
def find_dst_owner(self, dst_path, exclude_src_root):
    row = conn.execute(
        "SELECT filename, src_root FROM files "
        "WHERE dst_path=? AND src_root<>? AND status='done' "
        "ORDER BY updated_at DESC LIMIT 1", (dst_path, exclude_src_root)).fetchone()
```
`_audit_overwrite`（`file_transfer.py:1218`）在**「大小 + mtime 全同」那一档**加一个分支：
查到别的源 → **记一条日志**（「⚠ 源「B」的 X 覆盖了源「A」的同名文件」）＋ 走原入队（带两个 src_root）；
查不到 → **仍静默**（不制造几十万条废记录）。**代价**：只在"目标已存在且大小/mtime 全同"这一档
多一次**短连接查询**，首传目标为空根本到不了这行 → **不在"每文件一次"的热路径上**。

#### 660 → 690 要同步的基线（**漏一个就红**）

**硬断言**：`file_transfer.py:211`（生产，唯一一处）、`_verify_feature_b.py:457-458`（L10）、
`_verify_feature_c1.py:288-289`（C14）、`_verify_feature_c1.py:243`（setup）、
`_verify_exe_c2.py:384-385`（B4，**重打包后**改）。
**自己会跟着动**：`_verify_feature_a.py` 的 L5/L6（从实测值算的）→ 新值 **176 ≥ 150 ✅**、**664 ≤ 690 ✅**。
**注释/声明值**：`file_transfer.py` 146 / 197-204 / 778-779、`_verify_feature_a.py` 268/310/314-315、
`_verify_feature_b.py` 444-454、`_probe_exe_rect.py` 77-79、`_probe_c1_rows.py` 27/36、
`_probe_c1_bar.py` 55、**`_probe_d1_rows.py` 自己的 `WIN_H`**（不改的话它下次量出来的是拿旧窗口算的）。
> **红线没被挪**：620→640→660→**690** 改的都是**常数**，`used <= avail` 那个**不等式一个字没动**，
> 仍要真正成立（实测 664 ≤ 690）才绿。

#### 落地顺序（7 步，每步之间全量回归 18/18）

**0** ✅ 探针实测 → **1** ✅ `config.py`（版本 + 新 DDL + 新索引）→ **2+3** ✅ **合并落地**
（`state_db.py` 8 方法 + 迁移 + 分支 **与** `file_transfer.py` 接线）
→ **4** `find_dst_owner` + 跨源审计 → **5** UI + 窗口 690 + 全部基线同步
→ **6** 重打包 exe + 旧版存档 + 含包内源码核对的启动验证 → **7** 文档。

> **步 2 与步 3 必须合并**（原拆法不可达）：`mark_done` 签名一改，调用点就在 `file_transfer.py`，
> 只改 `state_db.py` 会把 `task_id` 传进 `src_root` 的位置且**不报错**。详见 **§7.9.7 〇**。
>
> **步 1 单独成一个"会红"的步骤是刻意的**：改完版本号，2a-2d/5 会因为旧库版本不匹配而红 ——
> **那正是回归网盖住 schema 的证据**。步 4 要**重跑探针**，看 S1 是否**不再漏传**。

#### 明确不做

❌ 自动加后缀 ❌ 用 `src_path`/hash 当键 ❌ 路径规范化 ❌ 改 `tasks` 表 ❌ 改 `_should_skip` 六道闸门
❌ 改 `_plan_target` 的"任务内加后缀" ❌ 改 `_collect_ux_state` 里 `source_path` 的语义
（**9 个测试文件直接 `source_path.set()`**）❌ 改标题栏 ❌ 新依赖 ❌ 碰 `~` 下两个真实文件

#### 落地进度（**截至 2026-09-19：步 0~3 已完成**）

| 步 | 状态 |
|---|---|
| 0 探针实测 | ✅ |
| 1 `config.py` | ✅ 刻意红，见 §7.9.7 |
| 2 `state_db.py` + **3 `file_transfer.py` 接线**（**合并落地**，见 §7.9.7 〇） | ✅ **全量回归 18/18 PASS** |
| 4 `find_dst_owner` 跨源审计 + 重跑探针 | ⏳ 下一步 |
| 5 UI + 窗口 690 + 基线同步 | ⏳ |
| 6 重打包 exe + 启动验证 | ⏳ |
| 7 文档 | ⏳ |

**两句话已裁定**（2026-09-19）：① `overwrites` 两列 **留**（记为"为保证 D-1 功能完整性的必要扩展"）；
② 迁移 **选 A**，且**尺子已修正** ——「迁移复杂度的判断标准是"是否会引入新的维护负担"，行数只是代理指标」。

---

### 7.9.7 D-1 步 1~3 落地记录（**2026-09-19**）

详见 `_checks\_nightly\12_step1_schema.md`（步 1）与 `13_step2_db.md`（步 2+3）。

#### 〇、一处**原方案自己的拆步错误**（已按裁定合并）

原 7 步把"步 2 = `state_db.py`、步 3 = `file_transfer.py` 接线"分成两步，并各自要求 18/18。
**这不可达。** `mark_done(filename, src_root, task_id, …)` 的签名一改，调用点就在
`file_transfer.py:_db_dispatch`（`:2548`/`:2552`）—— 只改 `state_db.py`，调用处会把 `task_id`
传进 `src_root` 的位置。两者都是"标识"，SQLite **一个字都不会报错**，只会静默写歪。
故 **步 2 与步 3 合并落地**。

#### 一、步 1 的红与归因（8 个红，**全部**落到两条机制）

改 `config.py` 一个文件（版本 1→2 + 新 DDL）后，全量回归 **10 PASS / 8 FAIL**（预测 4 红，实际 8 红）。
逐条尽调后归因：

| 机制 | 内容 | 谁中招 |
|---|---|---|
| **a** | 上一次回归（v1 时代）留在 `~` 下的旧库 → `ensure_schema` 版本校验抛错 → app 降级为"状态库不可用" → 全库零写入 | `stage1`、`stage2a`（及其 stale lock 余波） |
| **b** | 新表 + 旧 SQL → `ON CONFLICT clause does not match any PRIMARY KEY or UNIQUE constraint` → `_db_writer_loop` 连续失败 → `_degrade_state_db()` → `_db_enqueue` 丢弃一切、`finish_task` 被跳过 → **`files` 全空 + `tasks` 停在 running + `end_reason=NULL`** | `2b/2c/2d/3/4/5` |

**8/8 可归因到 a 或 b，没有 c 机制**（这是继续落地的闸门）。
机制 b 由生产代码**独立实测命中**（`mark_done`/`mark_failed` 报同一个 `OperationalError`），
不是纯推断。**边界如实记**：`2b~5` 的 app 自身报错文本没能直接抓到（`_threadsafe_log` 进的是
UI 日志控件，不成套件 dump 的 stdout），那六条是"生产代码实测 + 代码路径实读 + 签名逐项吻合"。

**一个原方案漏掉的落点**：`auto_test_stage5.py` 的**夹具**自己也往 `files` 插行（`:738`/`:765`），
schema 一改它也必红。原"受影响函数"表只列了生产代码，**漏了测试夹具**。已一并改。

#### 二、步 2+3 的实际改动

**`state_db.py`**：`_migrate_v1_to_v2`（新增，模块级）／`ensure_schema`（多一档 v1→v2）／
`mark_done`+`mark_failed`（加 `src_root`，`ON CONFLICT(filename)` → `(filename, src_root)`）／
`mark_src_deleted`+`get_file_state`（加 `src_root` 限定）／`record_overwrite`（加两列，**带默认值**）／
`find_dst_owner`（新增）／`maintenance`（候选带 `src_root`，`DELETE` 按复合键，报告仍只记文件名）。

**`file_transfer.py`**：`__init__` 加 `self._db_task_src_root = ""` ／`_claim_current_task`
（主线程取源根，**认领成功后**才落）／`_should_skip:1094` ／`_db_dispatch` **四处**调用点。

> **为什么源根要存成成员变量而不是现算**：`self.source_path` 是 Tk 控件，只有主线程能读，
> 而判重发生在工作线程里。

> **一个查过、结论是"不是新风险"的点**：`_db_task_src_root` 跨线程读写。若"新任务能在旧
> db-writer 排空前启动"，旧任务的尾巴会被写到新源根下。查证：`_db_writer_loop` 的三条不变量
> 第 2 条（`:2617`）保证"记录落库先于 UI 恢复可用"，而启动按钮要等 `_dispatch_task_end` 才恢复
> → **旧 writer 排空前起不了新任务**。`_retry_failed`（`:3328`）走同一条 `_claim_current_task` 路径。
> **不成立，未改代码。**

#### 三、迁移 `_migrate_v1_to_v2` 的三条硬要求

① **全在一个事务里**（`BEGIN IMMEDIATE`/`COMMIT`/`ROLLBACK`）—— SQLite 的 DDL 是事务性的，
中途失败整体回滚，版本号保持 `1`，下次启动原样重试，**不会留下改了一半的库**。
② **备份先行** —— 落 `<db>.v1.bak`。备份**先于**事务：前者防代码出错，后者防判断出错。
（备份前先 `PRAGMA wal_checkpoint(TRUNCATE)`，否则 `copy2` 只拷主文件会漏掉未 checkpoint 的提交。）
③ **老行 `src_root` 从 `tasks` 表回填** —— 判重靠它，回填错就会漏传。回填不上的填**空串**：
空串永远等于不了任何真实源根（`_start_transfer` 显式拒绝空源路径）→ 那些行查不到自己 →
**宁可重传，不会漏传**。

#### 四、转绿证据（**两层，互相独立**）

**① 独立探针 `_checks\_probe_d1_green.py`：36/36 PASS**（产物落 `_checks\_artifacts\`，绝不碰 `~`）。
五组：G1 新库七项／**G2 两源同名各占一行**／**G3 迁移 13 项**（含"老行回填→续传仍生效不重传"、
"回填不上→落空串→宁可重传"、"备份是迁移前的形状"、"重复 ensure_schema 是空操作"）／
**G4 迁移失败 7 项**（版本仍 1、主键仍 v1 单列 = **DDL 整体回滚**、数据一行没少、没留 `files_v2`
残骸、**修好后重试成功 = 可重入**）／**G5 `maintenance` 不误删同名别的源**。

**② 全量回归 18/18 PASS + 产物污染 PASS + 总结果 PASS**（11.6 分钟）。

| 项 | 步 1 | 步 2+3 |
|---|---|---|
| 全量回归 | 10 PASS / **8 FAIL** | **18 PASS / 0 FAIL** |
| `stage2c` 耗时 | 1864.8s | **195.1s** |
| 回归总耗时 | ~35 分钟 | **11.6 分钟** |

> `stage2c` 的耗时是本步**最灵敏的旁证**：步 1 那 1864.8s 是"降级后 `_should_skip` 退回只看大小 →
> 每次都重传"造成的。它回落到 195.1s（预测 ~205s）＝ 降级已彻底消除，不是"测试恰好没红"。

#### 五、⚠️ 一次**我自己**造成的产物污染（如实记）

落地后我手敲了一条 `python -m py_compile …` 做语法检查 —— **`py_compile` 会写 `.pyc`**，
于是在项目根造出 `__pycache__`，违反产物隔离规则。归属是查出来的不是猜的：内容恰好是我那条
命令的三个 `.py`，时间戳 `13:43:21` 正是敲命令的时刻；对照 `_checks\__pycache__` 有 14 个
`.pyc`、最早 `2026-09-18 12:32`，**是历史遗留、不是我造的，不动它**。
处置：删项目根那一个并重跑 → 18/18 + 产物污染 PASS。

**流程纠正**：**不再手敲 `py_compile`**（等价且零产物的写法是 `ast.parse`；回归自带的 5 项
py_compile 本来就在跑且不污染，手敲是纯多余的重复动作）。

#### 六、⚠️ 一个**测量工具**的坑（本步顺带查出，影响所有"行数"记录）

**PowerShell 的 `Get-Content` 在中文 Windows 上默认按 GBK 解码 UTF-8 文件，会把换行吞掉**
（多字节序列的后半字节吃掉了后面的 `\n`）。同一份文件：

```
file_transfer.py   Get-Content 默认 → 2725 行（错）   ReadAllLines(UTF8) → 3573 行（对）
```

**权威量法（2026-09-19 裁定「二」）= 用 Python 自己数**：

```python
with open(f, encoding='utf-8') as fp:
    n = sum(1 for _ in fp)
```

等价的 PowerShell 写法是 `[System.IO.File]::ReadAllLines($p,[Text.Encoding]::UTF8).Count`。
**两者已逐位对照一致**（`file_transfer.py 3573 / config.py 725 / ui_dialogs.py 396 /
ftp_client.py 858 / state_db.py 598`，合计 **6150**）—— 两个独立方法互证。

> ⚠️ **这组数字是"步 2+3 结束时"的快照，不是现值。** 当时我把它记成了"权威数字"，
> 但**权威的是量法，不是数字** —— 数字随时点走。步 4 改完 `file_transfer.py` 后
> 我回头核对改动行数时才发现的，现值见 **§1**（`3594` / 合计 `6171`）。

本步修正了 §1 的产物描述（见下）。历史记录里以 `Get-Content` 量出的行数（如 `4922`/`4462`）
**可能同样是低估**，未回改，标注存疑。

---

### 7.9.8 D-1 步 4 落地记录：跨源覆盖审计（**2026-09-19**）

详见 `_checks\_nightly\14_step4_audit.md`。
**本步只改一个函数**：`file_transfer.py:_audit_overwrite`（现 `:1231-1253`，
上方 `:1224-1230` 是这次新加的说明注释）。
`file_transfer.py` **3573 → 3594 ＝ 净增 21 行**（**实测**：改动前后各用 Python 数了一遍，
见 §1；这个 21 是量出来的差值，不去拆成"注释几行 + 代码几行"—— 旧函数体行数我没留底，
拆出来的分项就是推断了）。
三处调用点（`:1170` 本地复制／`:1181` 本地移动／`:1221` FTP 下载）**一行没改** —— 签名没变，
新增的源根信息由 `self._db_task_src_root` 在内部取。**这是步 2+3 先把 `_db_task_src_root`
立起来的回报**：到了步 4，接线成本是零。

核心变化：**"大小 + mtime 全同"那一档不再一律静默**。单源时代它只能是"同一份的重复投递"，
静默是对的；多源之后它多了第二种可能 —— 目标上那一份是**别的源**写下的。不查这一下，
这种覆盖在审计里**一点痕迹都没有**，而它恰恰是多源场景最常见的一档。查不出来就按
"查不到"处理（少一条审计可接受，**让审计查询失败反过来影响传输不可接受**）。

#### 一、⚠️ 方案自己的一处措辞错误：步 4 的验证项**方向写反了**

`11_d1_final.md` 落地表里步 4 的验证写的是「重跑探针验证 **S1 不再漏传**」。
**那个探针表达不出这个结论** —— `_probe_multisrc_skip.py:110-128` 里
`S1`/`S5` 是 `expect_leak=True`，判据是 `rep.check("S1-1 **B 的数据没到达目标**（漏传复现）")`。
**它是复现脚本，把"漏传发生"当 PASS；修好之后它必然变红。** 两者分工：

| 想要的结论 | 该用谁 | 判据朝向 |
|---|---|---|
| 漏传**已消失** | `_verify_feature_d.py` D1–D7 | 朝"修好" |
| 漏传**曾经存在**（复现可信，非纸上推演） | `_probe_multisrc_skip.py` S1/S5 | 朝"复现"，**现已翻红** |

**没有把复现脚本改成"期望不漏传"再跑一遍绿** —— 那会把一份历史实测证据改写成追认。

#### 二、三层验证（互相独立）

**① `_verify_feature_d.py`（新写）：26/26 PASS。** 判据不是"没报错"，是去问**三个互相独立
的地方**：目标盘上的内容（`b'BBBB'` = B 的）/ 界面统计（改前「复制 0 跳过 1」→ 现「复制 1 跳过 0」）/
`overwrites` 审计（有名有姓地记着"被覆盖者来自源 A、覆盖者是源 B"）。
**反面断言**挡"假绿"：D9/D10 要求再跑时**仍会跳过**（判重没退化成"永不重传"）。
**阳性对照**：把 `find_dst_owner` 换成"永远查不到"，要求那条日志和那条审计**都不出现**
（P1/P2 绿），且**不影响传输**（P3 绿）⇒ 主判据对被测行为敏感。

**② 全量回归：18/18 PASS + 产物污染 PASS + 总结果 PASS**（10.6 分钟）。
`stage2c` 212.8s（步 2+3 为 195.1s，步 1 为 1864.8s）—— 同量级，无回退。

**③ 复现探针重跑：24 PASS / 8 FAIL（共 32 条），红的位置与预测逐条吻合。**
**每一条 FAIL 都是"病的描述"，不是"引入的故障"**：S1-1/2/3 与 S5-2/3/1 红（两处漏传入口都堵上，
S5 是 `flatten=True` 那条）、M1/M2 红（主键已不是裸 `filename`、两源各占一行）。

> **本次重跑最有价值的一条不是红，是 S1-4 的明细文本**：它判的是 `bool(mb2)`，改前改后都 PASS，
> **但记录下来的原文从「复制 0 个，跳过 1 个」变成了「复制 1 个，跳过 0 个」** ——
> 这就是"静默漏传"从"看起来像成功"变回"如实报告"的直接物证。

> **负对照**：S2/S3/S4 三档（大小不同 / mtime 不同 / 相对路径不同）**全绿且与改前逐字相同**
> ⇒ 修法**没有波及**原本不漏的那三档，改动是**收敛**的，不是"把跳过关掉、一律重传"。

#### 三、⚠️ 一次**我自己的过度声称**，已就地收回

我在步 4 简报的预测段里写过"`_check_anchor_shift.py` 通过 = 我那 21 行插入的锚点平移是保真的"。
**写下去之后就发现该去核，核完收回**（该脚本只读、0.2s，单独重跑了原文）：

* 它**确实跑了**，不是"找不到基线 → SKIP → 退出码 0"那种静默失效（脚本自己 32-36 行警告过）。
  4 刀共 134 条锚点，**对上 134 / 对不上 0**。
* 但它**一条锚点都不在 `_audit_overwrite` 里** ⇒ 对"那个函数改对了没有"**零证据**。
* 它的位移是 difflib 整文件对齐，量级是 `-1558`/`-868`（由历史拆刀主导），
  我插的 21 行被**静默吸收** ⇒ "它通过了" ≠ "插入是干净的"。

**修正后它仍能证明一条**（有用）：`_audit_overwrite` 下方最近的锚点 `_transfer_finished`
（旧 4866 → 新 3534）与"主入口"（旧 4442 → 新 3574）落点源码**逐字相同** ⇒
**没有误伤插入点以下的代码**。

#### 三之二、⚠️ 一处**发现自己漏做的方案条目**：`_start_db_writer` 的 `+1 参`

方案 §六 写的是 **`_start_db_writer`（+1 参，2 处调用点）**，`10_prep_D1.md:216` 也写了
**签名 → `(self, task_id, src_root)`**。**步 2+3 我没落这一条** —— 我用的是
"`_claim_current_task` 把源根写进成员变量 `self._db_task_src_root`，`_db_dispatch` 读它"。

**为什么当时那份注记不算"标出来了"**：我写的是"为什么源根要存成成员变量而不是**现算**"
（理由是 `self.source_path` 是 Tk 控件、只有主线程能读）。但方案提的是**参数**，
参数同样不是"现算" —— **我回答的不是方案问的那个问题**，这处偏离实际上一直没被标出。
是回头核对步 5 的受影响函数清单时才发现的。

**危害评估（不夸大）**：`_db_dispatch` 跑在 db-writer 线程，且会在**任务名义结束之后**
继续排空队列（FIFO，`__task_end__` 由 worker 最后入队）。若它读成员变量，
正确性就依赖"新任务绝不能在旧 writer 排空前启动"这条不变量（`:2638` 不变量 2：
终态消息由 writer 线程投递 ⇒ 记录落库先于 UI 恢复可用 ⇒ 按钮恢复前抢不到新任务）。
**这条目前成立，所以不是已在流血的 bug** —— 但它隔着好几步远，且只写在注释里。

**处置：照方案改成参数**（不是"既然没坏就不改"）。参数化之后本任务的源根由
**本线程自己持有整个生命周期**，那件事**结构上不可能发生**，不再依赖任何远端推理。

改动（`file_transfer.py`，4 处）：

| 位置 | 改动 |
|---|---|
| `_start_db_writer` | `(self, task_id)` → **`(self, task_id, src_root)`**，`args=(task_id, src_root)` |
| `_db_writer_loop` | 同上加参；`_db_dispatch(item, task_id, src_root)` |
| `_db_dispatch` | 加参；4 处 `self._db_task_src_root` → **`src_root`** |
| 2 处调用点（`_start_transfer` / `_retry_failed`） | `self._start_db_writer(task_id, self._db_task_src_root)` |

**`_should_skip`（`:1094`）与 `_audit_overwrite`（`:1239`/`:1250`）保持读成员变量，不动** ——
它们跑在**拷贝工作线程**、都在**任务存续期内**执行，不存在"任务结束后还在读"的窗口。
方案只点名 `_db_dispatch`，这个区分是对的。

**验证：全量回归 18/18 PASS + 产物污染 PASS**（10.7 分钟）。
静态审计**一个基线都不用动**（`EXPECT_AFTER_CALLS` 仍 15 —— 本改动不新增 `root.after`）。

#### 四、⚠️ 发现但**没改**、需裁定的一件事（记在简报 §五）

`_audit_overwrite` 的这条日志在多源**批量重跑**时**逐文件**触发：源 A/B 是同一批数据的两份拷贝
时，每个文件都命中"等大小 + 等 mtime"且都能查到对方 → **每个文件一行**。
`config.MAX_LOG_LINES = 1000`，超过就把日志区占满（内存不涨，`_log_truncated` 会置位并如实告知）。
`overwrites` **表**不受影响（本来就该逐条记全）。

改法有现成先例（`config.FTP_SCAN_LOG_EVERY = 5000` 那种"首条 + 每 N 条 + 收尾汇总"），
**但不在方案授权范围内** —— `11_d1_final.md` §五/§6.1 把这条日志写死成"逐个文件写"。
按"按方案落地"，**照方案实现，记下来等裁定，不擅自加节流**。

---

### 7.10 D-1 步 5 落地记录：源路径区 Listbox + 串行驱动器（**2026-09-19**）

详见 `_checks\_nightly\15_step5_ui.md`。
**验证行**：「全量回归 18/18 + 多源验收用例」→ **两行都绿**（18/18 PASS，12.6 分钟；`_verify_feature_e.py` **52/52 PASS**，退出码 0）。

`file_transfer.py` **3594 → 3957 ＝ 净增 363 行**（Python / `ReadAllLines(UTF8)` 两种量法逐位一致，见 §1）。
其余四个模块**一个字节没改**（本步只读 `state_db`）。

#### 一、落地的六件事

| # | 内容 | 位置 |
|---|---|---|
| 1 | 源路径区 `tk.Entry` → `tk.Listbox(height=3, width=38)` + 「－」按钮 | `:697-734` |
| 2 | 列表五件套：`_add_source`（去重）/ `_remove_selected_source` / `_on_source_select` / `_on_source_listbox_wheel` / `_refresh_source_listbox` | `:924-1022` |
| 3 | 「浏览」改成三项菜单（选择文件 / 选择文件夹 / **手工添加…**），前两项语义从"覆盖"改成"追加" | `:1030-1090` |
| 4 | `_start_transfer` 拆三函数 + 串行驱动器（坏源预检跳过、当前源写回 `source_path`） | `:1092-1140` |
| 5 | `_dispatch_task_end` 多源挂钩 + `_has_next_source` / `_finish_source_and_continue` | `:2863` 附近 |
| 6 | ux 状态 `"source_list"`（**只收本地源**，FTP 不入盘）+ 向后兼容回填 | `_collect/_restore_ux_state` |

**`_launch_source()` = 原 `_start_transfer` 函数体一行没删**（所有 `return` → `return False`，末尾 `return True`）。
这是硬约束 8"不改核心传输逻辑"在本步的落实方式：**接线是新写的，逻辑是搬的**。

**为什么拆三函数而不是加分支**：两条出口（"跳过坏源继续" vs "校验失败整体放弃"）成为**分开的两行**。
**为什么 `while` 不用递归**：坏源多时不压栈。

#### 二、⚠️ 本步在生产代码里查出一个真缺陷：**滚轮一格到底**

`_on_source_listbox_wheel` 的注释里原本写着「Tk 的滚轮事件**不会**自动绑到 Listbox 上，必须自己接」。
**这句是错的，已实测证伪**：`bind_class("Listbox", "<MouseWheel>")` 本来就有类绑定（Tk 8.6 自带），
`unbind` 掉实例绑定之后滚轮**照样动**。

真正的问题是**它一格走 4 项**（`delta=-120` → `(29+120)/30 = 4`），而实例绑定又滚 1 项，
**两个绑定各滚各的 = 5 项** → 一格直接顶到底。实测轨迹（7 项 / 可见 3 行）：

```
只剩类绑定   [0.0, 0.571, 0.571, …]     一格到底
实例+类绑定  [0.0, 0.571, 0.571, …]     一样（1+4=5，照样到底）
```

**后果不是"滚太快"，是"有的行永远看不见"**：步长(4) > 页高(3) ⇒ 顶行只可能落在 0, 4, 8…
7 项时可视窗口只有 `[0,1,2]` / `[4,5,6]` 两种，**第 3 项用户怎么滚都看不到**。

**修法**：末尾 `return "break"`（实例绑定返回 "break" 会**压住类绑定**），定成**一格一项**。
修后实测 `tops = [0,1,2,3,4]` —— 顶行逐个 +1，**一个索引都不跳过**（这就是 A7b 现在的判据）。

**归类为"修 UI 缺陷"而非"改布局"**：没有增删控件、没有挪位置、没有改尺寸/字体/颜色。
判据用硬约束 9 的第二问 —— "用户的**操作方式**变了吗（按钮位置、控件增删）" → **没有**。
而列表只有 3 行可见且**无可见滚动条**（加控件=改布局），滚轮是"列表能用"的**唯一**手段；一格到底等于这个手段不存在。

#### 三、⚠️ 另外两处**测试自身**的错（如实记，不是产品缺陷）

1. **A7a 判据错**：写的是"装不下 ⇒ `yview()[1] < 1.0`"。不成立 —— `_add_source` → `_refresh_source_listbox(select=i)`
   里的 `see(i)` 每加一项就把视野拉到最底，`yview()[1]` 恒为 1.0。
   **"装不下"依然为真**，它体现在 `yview()[0] > 0.0` 那一半上。
   > **教训**：`yview()` 是**一对**数字 `(下界, 上界)`，**只盯一半会把"已经滚到底了"读成"没有溢出"**。
2. **`detail` 传的是引用不是快照**：`Reporter` 攒到最后才 `dump()`，直接传 `app.source_list` 传的是**那个 list 对象本身**，
   印出来的是它**最终**的样子 —— A2 判「列表初始为空 PASS」，旁边却印着 8 项，自相矛盾。已全部改为 `list(...)`。

#### 四、尺寸：实测与计划预测**不一致**，以实测为准

| 量 | 计划 §2.2 预测 | **实测** | 判据 |
|---|---|---|---|
| 窗口 | 880x690 | **880x690** | A9 |
| `main` 需求高 | 664 | **662** | A10（`662 ≤ 690`） |
| 余量 | 26 | **28** | — |
| 日志区高 | 176 | **178** | A11（实测 ≥ 声明值 150） |
| `main` 需求宽 | 625 | **625** | A12 |

两处对不上，来源是**量法**：计划那组数出自 `_probe_d1_rows.py` 的**裸 `tk.Listbox(height=3)`**，
生产里的那个带 `highlightthickness=1` 等选项。**不等式两种取值都成立，结论不变 —— 但数字要如实。**
（**"权威的是量法，不是数字"**，§7.9.7 六 已栽过一次。）

> ⚠️ **`_probe_d1_rows.py` 已被本步取代，再跑会 `return 2`**（它在运行期那个 `Entry` 上找控件，
> 而步 5 之后生产界面里已经没有那个 Entry）。**没有把它改成"能跑"** —— 那会把历史实测证据
> **改写成追认**。改为加"已被取代"横幅 + 同步常数，原数字**保留不动**。

#### 五、合规与遗留

* **零新依赖**（`simpledialog` 是 stdlib，`tk.Menu` 是 Tk 自带）；**schema 零改动**；**核心传输逻辑只做必要接线**。
* **exe 当前与代码不同步**：exe 是 **10:01:25**（C2 之后那版），`file_transfer.py` 是 **15:03:22**。
  这是**预期内**的（硬约束 4 要的是"**保证**同步"，不是"每步机械重打"），**步 6 收口**。
  `_verify_exe_c2.py` 的 B4 在那之前**必然是红的**。
* **两件留给裁定**（简报 §九，**没擅自改**）：
  ① 多源下日志泛滥（`[任务 N/M] 源：…` + `结束：…` 每源两行）——步 4 已标过，本步刻意没动；
  ② 列表**无可见滚动条**（加控件=改布局），长到 10 个源时"还有更多"只能靠用户自己发现滚轮。

> **📌 已于步 6 收口（2026-09-19）**：上面两件**都判了、也落了**。
> ① → 裁定① **日志方案 B（源边界聚合）**；② → 裁定② **加滚动条（授权 W=12px，窗口不动）**。
> 另有 ② 的一条验收项（"不可拖时灰掉"）**实测做不到**，记在 §6 已知边界与 §7.11 四。
> 落地记录见 **§7.11** 与 `_checks\_nightly\16_step6_log_scrollbar.md`。
>
> ⚠️ **上面这两行正文一个字没改** —— 它们在步 5 那一刻确实还是"待裁定"，
> 改掉就是把历史改写成追认（同本节末对 `_probe_d1_rows.py` 的处理原则）。
> 收口这件事**只在这里加一条指向**，不回头改原话。

---

### 7.11 D-1 步 6 落地记录：日志裁定① + 滚动条裁定② + 重打包（**2026-09-19**）

详见 `_checks\_nightly\16_step6_log_scrollbar.md`。
**验证行**：「全量回归 18/18 + 多源验收 + 打包验收」→ **三行全绿**
（18/18 PASS，10.8 分钟，产物污染 PASS，`TIME_WAIT` 峰值 5858；
`_verify_feature_e.py` **71/71 PASS**；`_verify_exe_d1.py` **17/17 PASS**）。

`file_transfer.py` **3957 → 4040 ＝ 净增 83 行**（Python 量法，见 §1）。其余四个模块**一个字节没改**。

#### 一、裁定① 日志方案 B（源边界聚合）—— 落地形态

| 时机 | 记什么 | 条数 |
|---|---|---|
| 任务开始 | `启动 N 个源传输任务` | 1 |
| 每源开始 | **不记**（`[源 X/N]` 前缀已能推断） | 0 |
| 每源完成 | `[源 X/N] 完成：复制 A 个，跳过 B 个，失败 C 个` | 1/源 |
| 全部结束 | `全部完成：N 个源，共复制 X 个，跳过 Y 个，失败 Z 个` | 1 |

5 个源 **10 → 7 行**；20 个源 **40 → 22 行**。方案 D（日志降级到文件）**被否**，
理由是不做 D 才让用户看得见哪个源慢/失败。实测（H1）**恰好 7 行**，与账目逐条对上。

* 跨源累计另存 `self._src_totals`（`_completed` / `_skipped` 每源被 `_launch_source` 重置）；
* **"是不是最后一个源"由调用方显式传入**，本函数跑时队列还没清；
* 最后一个源的失败清单**交给 `_transfer_done_stream`**（在那里再做一遍＝存两份清单、打两行"已保存"）；
* 新增 `log_summary` 形参，**只压住 `传输完成：复制 …` 那一句**；弹窗与按钮一个字不动，
  异常分支（停止/连续失败/error）**一个字不碰**。

#### 二、⚠️ 本步在生产代码里查出的**第二个**真缺陷：`启动 N 个…` 被日志清空擦掉

第一版把这一行写在 `_start_transfer` 里，紧接着 `_start_next_source()` → `_launch_source()`，
而 `_launch_source` 开头**会清日志**（单源时代的既有行为，只有第一枪清）—— 刚打的字**当场被擦掉**。

后果是 **6 条验收用例同时红**（C2 / D2b / H1 / H2 / H3 / H4），红的样子各不相同
（"少一行"、"第 1 行不是启动"、"中间错位"），**根因却是同一个**。
实测 H1 拿到 6 行 = 5 条 `[源 X/5] 完成` + 1 条 `全部完成`，正好少的是开头那一条。

**修法**：这一行挪到 `_launch_source` **清完日志之后**、并在原地留注释说明为什么不能放回去
—— "谁擦的谁负责把这一行补回来"。

> **教训（通用形式）**：**一条日志写在"会被清空"的作用域里，等于没写。**
> 而它红起来的样子是"下游一堆用例各错各的"，顺着红的用例逐个修会修错地方。

#### 三、⚠️ 第三个：**判据被降格**（事实 vs 决定），是阳性对照照出来的

`_finish_one_source` 的"最后一个源要记 `全部完成`"第一版挂在 `has_next`
（**驱动器还要不要往下跑**）上。正常路径上它和 `is_last`（**本源已是队列末尾**）**恒等**，
所以怎么写都对、怎么看都合理。

是 **P2 阳性对照**把它照出来的：把 `_has_next_source` 掐成"永远 False"之后，
日志里赫然写着 `全部完成：3 个源，共复制 2 个` —— 而**另外两个源一个字节都没传**。

两处一起改：产品侧判据换成 `is_last`；测试侧 P2 的断言从
「一条源边界日志都没有」改成「不许出现任何**声称后面那两个源完成**的行」，
并补 P2b「`[源 1/3] 完成` **在**」（它是真话，不该被一起压掉）。

> **教训**：一条断言要问两件事 ——「能不能被阳性对照掐死」和「掐死之后它还绿不绿」。
> **第二问才是关键：断言在突变下仍然绿 = 这条断言什么都没测。**
> 原来那条 P2 是**碰巧**绿的（驱动器被掐死后压根没走到那段）。

#### 四、裁定② 源路径区滚动条 —— 落地形态与**做不到的那一半**

`ttkbootstrap.Scrollbar`（= `tkinter.ttk.Scrollbar`，同一 class 对象）垂直、**始终显示**，
宽 **12px**，占源路径区宽度、不挤其他控件；双向接线（`command` ↔ `yscrollcommand`）。

* 实测 **`+0` 高、`+0` 宽**：`main` 需求高仍是 **662**、需求宽仍是 **625** ⇒
  **880x690 不用再动**（A13 守着这条）。这一点是**先探针量过才敢写**的
  （`_probe_scrollbar.py`：`tk.Scrollbar` 的 `-length` 默认 100 会把那一行顶高，
  而 `ttk.Scrollbar` 没有 `-length`）。
* **用户验收里的「1~3 个源时滚动条显示为灰色（不可拖）」做不到**，已实测证伪：
  **`tk.Scrollbar` 与 `ttk.Scrollbar` 都没有 `state` 选项**（`configure(state=...)` 抛 `TclError`）。
  这是 Tk 的限制，不是没做。**行为上等价**：3 个源时 `yview` 恒为 `(0.0, 1.0)`，
  拖到底也不动（I7 实测）—— 拖了没反应，与"灰掉"对用户是同一件事，只差一个视觉提示。

#### 五、打包（硬约束 4 收口）

**⚠️ 根目录那个 exe 一直是"多源改造前"的**（步 5、步 6 都改了生产代码，但都没重打）。
`_probe_exe_version.py` 实测：`_src_queue` / `_start_next_source` 在旧包里**一个都搜不到**
（新旧包字节数 20,770,038 vs 20,779,908）。

* 旧包存档 → `旧版备份\文件传输工具_20260919_多源前.exe`
  （20,770,038 字节，SHA256 `15BC0B76…`，与存档前逐位一致）；
* `pyinstaller --clean --noconfirm 文件传输工具.spec` → 拷 `dist\` 回根目录
  （20,779,908 字节，SHA256 `95ECE5F7…`）→ 删 `dist\` / `build\`。

**`_checks\_verify_exe_d1.py`（17 条，不进常驻回归）** —— 从 onefile 的 exe 里取编译产物验证：

* **A9/A9b 源码侧对照**：8 个签名 + 3 个锚点在**当前源码**里都搜得到（防测试自己漂移）；
* **A4** 新包的 `file_transfer` 里 **8/8 签名全中**；**A7c 配对对照**：同一方法对着**改前那个包**跑
  → **0/8**。**同一方法、两个 exe、相反结果**，这才说明 A4 有判别力；
* **A3b/A7b 共同锚点**（`_transfer_done_stream` 等）：两个包**都必须有** ——
  否则"新包有、旧包没有"也可能只是"压根没取到东西"，两头一起假绿；
* **A6 模块级对照**：`ftp_client`（本阶段没碰过的层）里一个签名都没有。

> **⚠️ 取法有一处坑（已实测）**：入口脚本 `file_transfer` **不住在 PYZ 里**，它是 CArchive 条目、
> 内容是**裸 marshal、没有 pyc 头**（`marshal.loads(blob)` 直接可用，`blob[16:]` 报
> `bad marshal data`）。C2 那个脚本取的是 `ui_dialogs`（住 PYZ），**两处的取法不能混用**。

**"重打包前必然是红的"已实测**（不是推断）：打包前跑一次 → **A4（0/8）+ B4（客户区 660）双红**，
三条对照全绿；打包后 → **17/17 PASS**（B4 实测 **880x690**）。
截图 `_artifacts\exe_d1\exe_main.png` 已**人眼确认**：列表 + 右侧滚动条都在，
`local / 浏览 / - / ⚙` 一排没被挤掉，日志区不裁。

#### 六、合规与遗留

* **零新依赖**（`tk.Scrollbar` / `ttk.Scrollbar` 都是 Tk 自带）；**schema 零改动**；
  **核心传输逻辑只做必要接线**；**没动 UI 布局**（滚动条属裁定② 授权的功能必需项）。
* **exe 与代码已同步**（步 5、步 6 两次改动一起进的包）。
* **唯一遗留**：滚动条"不可拖时灰掉"做不到（Tk 无 `state`），见本节四。
* 三条踩坑（滚轮 / `yview` / `detail` 引用）+ 本步新增的"事实 vs 决定"，
  已一并写进 `_checks\README.md` 的「测试观测口径的坑」一节。

---

### 7.12 D-1 收尾：裁定③ 跨源日志聚合（方案 C）+ 硬约束① 的 mtime 前置判断（**2026-09-19**）

详见 `_checks\_nightly\18_d1_close.md`。**这是 D-1 的最后一步**，功能 C/D 迭代到此结束。

**验证行**（四行全绿）：

| 验证 | 结果 |
|---|---|
| 全量回归 | **18/18 PASS**（两轮：10.6 分钟 / 11.5 分钟），产物污染 **PASS**，`TIME_WAIT` 峰值 5817 / 5873 |
| 多源验收 `_verify_feature_d.py` | **37/37 PASS**（含新增 T 组 11 条） |
| 突变探针 `_probe_d_flood_mutation.py` | **5/5 PASS**（证明 T5 掐得死） |
| 打包验收 `_verify_exe_d1.py` | **17/17 PASS**（签名 8 → **11**） |

`file_transfer.py` **4040 → 4093 ＝ 净增 53 行**。其余四个模块**一个字节没改**。

#### 一、裁定③ 落地：方案 C（前 50 条逐条 + 之后聚合）

三处改动，全在 `file_transfer.py`：

| 位置 | 改动 |
|---|---|
| `__init__`（`:255`） | 新增 `self._overwrite_logged = 0` |
| `_start_transfer` | **按整条序列归零**（不是每个源） |
| `_log_overwrite`（新增） | 去洪的唯一出口：`n<=50` 逐条 / `n==51` 转聚合 1 条 / `n%500==0` 追一条累计 |
| `_audit_overwrite` | 内联那两行换成 `self._log_overwrite(...)` |

**计数为什么在 `_start_transfer` 归零、不在 `_launch_source`**：日志跨源是**同一份**
（清日志只在第一枪发生），所以"前 50 条"也是**整条序列共用**的 50 条。
放进 `_launch_source` 会让每个源各打 50 条，"前 50 条"就名不副实。

> ⚠️ **并发纪律**：计数必须在 `self._lock` 里自增（worker 数 >1 时本函数是**多个线程同时进**），
> 打日志必须在**出锁之后**（`_threadsafe_log` 内部还要加 `_log_lock` 并 `queue.put`）。

**实测行数账目**（用例 T，2000 次覆盖）：**55 行** = 50 逐条 + 1 转聚合 + 4 累计
（500 / 1000 / 1500 / 2000）。整个日志区 **98 行**（上限 1000）。

#### 二、用例 T 组：2000 个同名文件跨源覆盖（11 条断言）

| 断言 | 钉什么 |
|---|---|
| T0 | 用例里的阈值与生产代码一致（**防测试自己漂移**） |
| T1a/T1b | 两趟任务都跑完 |
| **T1** | 库里**确实记了 2000 条**覆盖 —— **没有它，下面"日志少"可能是"压根没覆盖"** |
| **T2** | 逐条日志**恰好 50 条**（**全聚合**方案 A 会在这里红） |
| **T3** | 日志里有「已发生 2000 次跨源覆盖」（用户指定的验收判据） |
| T4 | 累计行恰好 5 条 |
| **T5** | **开头那行扫描行还在** —— 这是"日志区不爆"的**实质** |
| T5b/T5c | `_log_truncated` 为 False / 总行数 < 1000 |
| T6 | 日志里的总数与库里一致（日志不是自己编的数） |

**T5 的判据为什么落在"开头那行"**：`_update_log` 超限时是
`self.log_text.delete("1.0", f"{excess + 1}.0")` —— **从顶部删**。
所以末尾的「传输完成：…」按构造就顶不掉，**拿它当判据等于没判**
（本文件已经栽过一次这种"碰巧绿"）。

#### 三、⚠️ T5 的判别力是**实测**的，不是推断的

突变探针把 `_log_overwrite` 换回**改前那个逐条版**，重跑同一个 2000 文件场景：

| | 聚合版（方案 C） | 逐条版（改前） |
|---|---|---|
| 日志总行数 | **98** | **1000**（**顶到上限**） |
| 逐条覆盖日志 | 50 | **978**（另 1022 条已被上限吃掉） |
| `_log_truncated` | False | **True** |
| **开头那行扫描行** | **在** | **没了**（头部从 `T_1022.dcm` 开始） |

⇒ 被顶掉的是 **1022 条覆盖 + 18 条进度 + 1 条扫描 = 1042 行**。
**这组数字就是裁定③ 那句"更严重"的准确规模**：丢的不只是覆盖日志，
**进度行也在丢** —— 用户看到的是一个"卡住了"的界面。

> 探针自己犯了两个错，都写进了 `_checks\README.md`（⑤⑥）：
> ① 断言写成"逐条行数 == 2000"（实际 978，被日志上限截了）—— **钉性质，别钉自己算出来的数**；
> ② 清库调了别人的 `fresh_db()`（清了另一个路径）—— **注入了自己的库，就要清自己的库**。

#### 四、硬约束① 改判：从"基于意图"改成"基于事实"

裁定原文：「不是'每步都跑'，而是'看 mtime'……把规则从'基于意图'改成'基于事实'，更可靠。」

落地成**可执行**的两件（规则写在 `_checks\README.md`，但规则本身不能只是文字）：

* **`check_regression_mtime.py`**（新增）：拿 5 个生产模块的 mtime 与基线逐个比对。
  退出码 **0 = 可跳过，非 0 = 必须跑** —— 只认这两档，因为调用方要的是 **fail-safe** 的开关：
  "没有基线"、"模块被删"、"读不到 mtime"**一律判"必须跑"**，绝不自作主张当成"没变"。
* **`run_all.py`**：**全绿时**写 `_last_green_regression.json`（**红着不写** ——
  否则"上次回归"会指向一次没通过的运行）。mtime 在**开跑前**取快照：
  收尾才取的话，跑的过程中被改动会取到改后值，下一轮就显示"没变"，**那次改动被吞**。

> ⚠️ 报告里 **必须写一行** `mtime 核对：5 个模块与上次回归时一致，跳过` ——
> 省掉的话，事后读的人**分不清**"确实没改所以没跑"和"忘了跑"，这两件事在记录上长得一样。
> 这正是"基于事实"要治的那个病。

`_probe_mtime_checker.py`（一次性探针）实测五条路径 **5/5**：无基线 / 全没变 / 有一个变了 /
基线有清单外模块 / 基线里 mtime 为 null —— **所有误判方向都偏"必须跑"**。

> `check_regression_mtime.py` **不在 `run_all.py` 的清单里**（它是跑之前用的），
> 所以**条目数仍是 18**，18/18 这个基线不受影响。

#### 五、重打包（硬约束④）与验收

```powershell
Copy-Item 文件传输工具.exe 旧版备份\文件传输工具_20260919_步6.exe   # 20,779,908 / 95ECE5F7
pyinstaller --clean --noconfirm 文件传输工具.spec
Copy-Item dist\文件传输工具.exe . -Force
Remove-Item dist,build -Recurse -Force
#   20,779,330 字节，SHA256 001CF14C…（2026-09-19 16:48:10）
```

**"重打包前必然红"照例是实测的**：打包前 A4 **命中 8/11**、其余 16 条全绿；
打包后 **17/17**，A4 **11/11**。人眼确认截图：源路径区是列表 + 滚动条，
`local / 浏览 / - / ⚙` 一排没被挤掉，日志区不裁，导出日志按钮在，客户区 **880x690**。

> ⚠️ 本步顺带**修了打包验收脚本自己的一个错**：新加的签名第一版写的是**片段**
> `已发生 %d 次跨源覆盖`，而 A9/A4 的 `s in <字符串集合>` 是**集合精确匹配、不是子串匹配**，
> 源码里那个常量因为**相邻字面量编译期拼接**实际是 `…已发生 %d 次跨源覆盖（详见 overwrites 表）`
> ⇒ A9 **当场红**。**A9 本来就是为抓这种漂移写的，这次抓到的是我。** 已改为完整字面量。

#### 六、合规与遗留

* **零新依赖**；**schema 零改动**；**UI 布局零改动**（本步只碰日志文本）；
  **核心传输逻辑只做必要接线**（`_audit_overwrite` 里一行换成一次调用）。
* **exe 与代码已同步**（20,779,330 / `001CF14C…`）。
* **遗留（如实记）**：T 组用的是**两次独立任务**（先跑 A、再跑 B），
  **没有**覆盖"多个源在**一条序列**里各自产生覆盖"那种情形。因此本文一里那个决定
  （去洪计数在 `_start_transfer` 归零、而非每个源各归零一次）**没有专门用例钉住**。
  后果是有界的：放错位置会让每个源各打 50 条，源数再多也仍在 1000 行上限之内 ——
  是"吵"而不是"爆"，与裁定③ 要治的问题不同量级。**留着，不自作主张扩范围。**

---

### 7.13 阶段一（三阶段改造的第一步）：修 3 个 Bug（**2026-09-19**）

> 本阶段是用户新开的三阶段序列（① 修 3 个 Bug → ② 标签页重构 → ③ 扫描缓存）的**第一步**。
> **只做 ①**，②③ 只当锚点、一个字没碰。

**验证行**（四行全绿）：

| 验证 | 结果 |
|---|---|
| 全量回归 | **18/18 PASS**（12.5 分钟），产物污染 **PASS**，`TIME_WAIT` 峰值 5841 / 16384 |
| 静态审计 | `check_stage1_after_audit.py` **root.after 15 / 函数 9 / 线程断言 8 —— 与基线完全相同**（本阶段"不新增 `root.after`"是硬要求，这是它的证据） |
| 打包验收 `_verify_exe_d1.py` | **17/17 PASS**（客户区实测 880x690） |
| 打包内容探针 `_probe_stage1_pack.py` | **8/8 PASS**（阶段一的三处签名**确实进了 exe**；见文五） |

`file_transfer.py` **4093 → 4229 ＝ +136 行**；`config.py` **725 → 744 ＝ +19**；
`ftp_client.py` **858 → 866 ＝ +8**。合计 **+163 行**。
`ui_dialogs.py` / `state_db.py` **一个字节没改**。

#### 一、三个 Bug 的根因（**读代码确认，不是猜**）

| Bug | 用户看到的现象 | 根因 |
|---|---|---|
| **1** 暂停无效 | 点了「暂停」，日志还在滚；「继续」看着也像死的 | 暂停**只在生产者的派发口**判了一次。队列上限 `FTP_TASK_QUEUE_MAXSIZE=1000`，生产者抢着灌满，**worker 主循环里根本没有暂停判断** ⇒ 队列里已排好的上百个任务照跑，4 条 worker 能一路传好几分钟。不是"暂停没生效"，是**延迟到不可辨认** |
| **2** 扫描期无进度 | 12 层目录扫 10~30 分钟，界面只有「扫描中...」 | 全工程**没有任何地方数过目录**：`_walk_remote_files` 只 yield 文件的 5 元组 |
| **3** 速度显示条件错 | 日志里在下载，状态栏却写着「扫描中」且无速度 | `_speed_text` 的判据是「跑马灯亮着就报扫描中」，而跑马灯**要等扫描结束才关**（阶段4 的流式扫描恰恰让"扫描"与"传输"长时间重叠）⇒ 速度被整整 10~30 分钟压住不显示 |

#### 二、落地清单

| 位置 | 改动 |
|---|---|
| `_ftp_worker_loop`（`:2317`） | 取任务**之前** `self._pause_event.wait()` —— 这就是"停在文件边界" |
| `_producer` put 重试循环（`:2213` / `:2224`） | 循环头一并判 stop + pause（否则队列满时生产者会卡在 put 上**既不停也不暂停**） |
| `config._walk_remote_files`（`:543`） | 新增可选出口 `dir_counter`，每列完一个目录 `dir_counter[0] += 1` |
| `ftp_client.iter_files_recursive`（`:395` / `:786`） | 两个方法各加同一出口并透传 |
| `_iter_local_files`（`:2404`） | 从 `@staticmethod` 转实例方法（本地 `os.walk` 也要计数，否则**上传任务永远显示「已扫 0 个目录」**） |
| `__init__`（`:328` / `:329`） | `self._scan_dirs = [0]`、`self._transfer_started = False` |
| 三处 `_note_transfer_start()` 调用（`_transfer_one` / `_ftp_download_one` / `_ftp_upload_one`） | 定义在 `:3548`："第一个文件开始传"这个事件的**唯一**打点处 |
| `_speed_text`（`:3708`） | 判据改成「跑马灯亮着 **且** 还没文件开始传」；三档文案见下 |
| `_speed_reset`（`:3603`） | 两个新指标的**权威复位点**（`:3619` / `:3625`） |
| `_spd_w` 预算（`:885`） | 候选清单补上 ①② 两档 |

三档文案（与裁定一致）：

```
① 扫描中、还没文件开始  →  扫描中… 已扫 N 个目录
② 扫描中、已有文件在传  →  1.2 MB/s · 已传 M 个文件      （**不显示 ETA**：总数还不知道，ETA 是编的）
③ 扫描结束（跑马灯关了）→  1.2 MB/s · 剩余 3 分          （**原行为，一字不改**）
```

#### 三、⚠️ `_scan_dirs` 是**列表**，不是整数 —— 这决定了复位怎么写

扫描生成器在**创建时**就把这个盒子捕获走了。所以 `_speed_reset` 里必须
**原地改 `[0]`**，不能 `self._scan_dirs = [0]` 重新绑定 —— 后者会让生成器
继续往**旧盒子**里加，界面永远停在 0。这不是风格问题，是**静默失效**。

#### 四、补的两条用例（用户点名"补一条 pause 用例"）

`auto_test_stage3.py` 新增 **M**（暂停/继续，6 条）与 **N**（扫描提示/速度判据/目录计数，9 条），
`_verify_feature_b.py` 的 T1 改写成 **T1a/T1b/T1c** 三档断言（**改写，不删**）。

**两条都有阳性对照，且判别力是实测的**：

| 变异体 | 实测 | 结论 |
|---|---|---|
| `T3_NO_WORKER_PAUSE=1`（删掉 worker 侧那处 wait） | 同一注入、**同一段 2.5 秒窗口**：固定版完成数 **16 → 20（+4）**，变异体 **+32** | M2 的闸门"≤ 线程数 + 1"落在中间，两边都不贴边 |
| `T3_SPEED_TEXT_OLD=1`（判据改回"跑马灯亮就报扫描中"） | ②档从 `1.0 KB/s · 已传 45 个文件` 退回 `扫描中…` | 这正是 Bug3 的原始形态 |
| `T3_NO_DIR_COUNT=1`（远端计数出口短路） | `scan_dirs` 归 0，而本地的 N7 **仍是 4** | 同时证明 N6/N7 是**两条独立的路**，不是一条断了两条都红 |

> ⚠️ **M2 的闸门从"0.9 秒宽限期后必须是 0"改成了"整段窗口 ≤ 线程数 + 1"。**
> 旧写法把"在飞文件多快做完"变成了判据的一部分，而它取决于机器忙不忙
> （handler 里 0.3s 的 sleep 在负载下可能被拉到 0.9s 以上）—— 正是
> `_checks\README.md`「第三类：计时预算」说的定时炸弹。新写法只依赖**语义**
> （"在飞的传完、剩下的不再开始"这条语义本身就允许 ≤ 线程数 个），
> 两边差距还更宽（4 vs 32）。**这不是放水，是换一把不依赖负载的尺子。**

#### 五、⚠️ 打包：`_verify_exe_d1.py` **查不到阶段一的改动**

它只钉 D-1 的 11 个签名（那是它的立项目的），阶段一的改动它一个字都不查 —— 而 §7.8.8
已经栽过一次"差一点交付一个不含 C2 的 exe"。所以另写了一次性探针 `_probe_stage1_pack.py`：
按同一套取法（`CArchiveReader` 取入口脚本 + `ZlibArchiveReader` 取 PYZ 模块）把阶段一的
7 个签名逐一捞一遍，外加一条反面对照（裸「扫描中…」必须已消失）⇒ **8/8 PASS**。

**写这个探针踩的两个坑（都是"假红"，记下来）**：

* **属性名在 `co_names` 里，不在 `co_consts` 里**。第一版只扫常量 + 递归子代码对象，
  `_scan_dirs` / `_transfer_started` 一个都找不到，看起来像"没进包"—— 差点去重打包一个
  本来就对的 exe。**假红比假绿更费时间。**
* **两个 reader 的返回不一样**：`CArchiveReader.extract` 给**裸 marshal 字节**（要自己
  `marshal.loads`），`ZlibArchiveReader.extract` 给**已经是代码对象**（再 loads 就
  `TypeError: a bytes-like object is required, not 'code'`）。
* f-string 在字节码里被拆成 `BUILD_STRING` 片段，判据只能钉**片段**
  （`'扫描中… 已扫 '`），不能钉拼好的整句。

#### 六、⚠️ 打包**前**必须先修的一条夹具漂移（否则回归红，且**红得没意义**）

第一次全量回归 17/18，唯一红的 `auto_test_stage4.py` M10/M11/M12（正向对照 `T4_EAGER_SCAN=1`）。
**根因是用探针把子进程日志原文打出来确认的，不是推断的**：

```
错误：job_transfer.<locals>.eager() takes 2 positional arguments but 3 were given
```

Bug2 给 `iter_files_recursive` 加了第二个可选参数后，调用方**总是**传两个；而那个变异体
还是老的 `def eager(self, remote_dir)` ⇒ **它一调用就 TypeError，自己先死了**。
后果比"红"更严重：变异体没跑到"先物化再交付"那一步，**M1/M3 其实压根没被对照过**（假绿的反面）。
修法是**让变异体签名跟生产实现对齐并原样透传计数出口**（只做"先物化"一件事），
**不是**放宽断言。修后 M10 首传延迟 **9.093s**、M11 列了 **25/25** 个目录，与 M1/M3 形成对照。

#### 七、合规与遗留

* **零新依赖**；**schema 零改动**；`root.after` 调用点 **15 / 9 / 8 零变化**；
  没有新增 UI 队列消息（Bug2 复用既有 500ms 定时器）。
* **本次唯一一处"越权"如实记**：用户授权的是 `_spd_w` 预算 **+5px**，
  实测最长候选从 188px 变成 **194px**（② 档 `1.2 MB/s · 已传 999999 个文件`），
  所以预算实际是 **+11px（198 → 209）**。多出来的 11px 从进度条上出，
  进度条 **355px**（下限 350，L4 仍 PASS）。**这是一处需要用户追认的数字偏差**，
  不是自作主张的放宽：+5 会让最长档被 `_spd_w` 锁定的宽度**静默截断**。
* **待判断项（没做）**：暂停期间速度会随时间窗清空衰减到 `0.0 KB/s`，
  读起来像"卡住了"。是否改成显示「已暂停」——**涉及文案语义，未获授权，没动。**
* **遗留**：`_note_transfer_start` 只在三个 `_xxx_one` 里打点；若将来新增传输路径
  （如阶段二/三引入的新通道），**必须一并打点**，否则该路径会重新退化成"一直被「扫描中…」压住"。
* **exe 已同步**：`文件传输工具.exe` **20,783,867 字节 / SHA256 `2D31C78C…`**（2026-09-19 18:29:22），
  改前那个存档为 `旧版备份\文件传输工具_20260919_阶段一前.exe`（20,779,330 / `001CF14C…`）。

---

### 7.14 裁定②：暂停态文案「已暂停 · 已传 M 个文件」（**2026-09-19**）

> 用户裁定原文：「暂停显示'已暂停'。0.0 KB/s 读起来像卡死，与'暂停'是主动状态相悖。
> 改文案，不动布局。属于 `_speed_text` 内部文案分支，不新增控件。」
> 同一次裁定追认了 §7.13 那个 **+11px**：*"+5 是拍脑袋估的，实测 194px 是硬数据；
> 进度条 355px 仍 > 下限 350，L4 未破。数据优先于预估。"*

**验证行**：

| 验证 | 结果 |
|---|---|
| 全量回归 | **18/18 PASS**（12.1 分钟），产物污染 **PASS**，`TIME_WAIT` 峰值 5836 / 16384 |
| 用例 M | **10/10 PASS**（新增 M2b / M2c / M7 / M7b） |
| `_verify_feature_b.py` | **PASS**（T1a/T1b/T1c 与 L4=355px 均未受影响） |
| 打包验收 `_verify_exe_d1.py` | **17/17 PASS** |
| 打包内容探针 | **9/9 PASS**（多了一条：⓪ 档文案确实进了 exe） |

`file_transfer.py` **4229 → 4248 ＝ +19 行**。其余四个生产模块**一个字节没改**。

#### 一、落地：`_speed_text` 的第 ⓪ 档

```python
if self._task_active and not self._pause_event.is_set():
    return f"已暂停 · 已传 {self._completed} 个文件"
```

**必须排在 ①（扫描态）之前**。反过来的话，扫描期按暂停会显示「扫描中… 已扫 N 个目录」——
可它**并没有在扫**，数字冻在原地不动，读起来跟卡死没有区别，正是本条裁定要治的那个观感。

**`_task_active` 这个前置条件不能省**：刚启动 / 已完成这两种"没任务"的情形下
`_pause_event` 也可能是 clear 的，不加就会凭空冒出「已暂停 · 已传 0 个文件」。

**「停止」不会被误显示成「已暂停」**：`_toggle_stop`（`:3852`）与 `_abort_on_consec_failures`
都会 `set()` 它 —— 那正是解除 worker 阻塞的同一处；且终态一到 `_task_active` 就是 False。

> `_pause_event` 的语义是 **set = 运行中 / clear = 已暂停**（`__init__` 建完就 `set()`，
> `_toggle_pause` 也拿它当状态）。**判据是 `not is_set()`，不是 `is_set()`** —— 这里写反
> 会得到一个"点了暂停才显示已暂停"的镜像 bug，而且它在人工点两下时看起来是**对的**。

#### 二、宽度：**本次裁定对布局零影响**（先量后改）

| 候选文案 | 实测宽度 |
|---|---|
| `1023.9 MB/s · 已传 999999 个文件`（②，最长） | **194px** |
| `扫描中… 已扫 999999 个目录`（①） | 160px |
| `已暂停 · 已传 999999 个文件`（⓪，新增） | **157px** |

⇒ `_spd_w` 的 `max()` 仍是 194，预算仍 **209**，进度条仍 **355px**。
⓪ 被列进候选表**不是为了抬预算**（它比 ② 短），是为了让"这张表穷举了全部档位"
这句话在表里看得见。

#### 三、⚠️ 阳性对照这次**不复制实现**

新变异体 `T3_SPEED_TEXT_NO_PAUSE=1`：只在 `_speed_text` 执行的那几微秒里，把
`_pause_event` 换成 `is_set()` 恒 True 的替身，然后**委派给活的 `_speed_text`**。

**为什么不逐字复制一份**：`T3_SPEED_TEXT_OLD` / `T4_EAGER_SCAN` 都是"改前实现的副本"，
而 stage4 那个副本在生产实现的**接口**变了以后自己先 `TypeError` 死掉 ——
它要对照的判据**根本没被对照过**（假绿的反面）。委派式变异体永远跟得上生产实现。

替身的 `wait/set/clear` **原样转发**给真事件，这不是客套：那几微秒里 **worker 线程可能
正拿着它 `wait()`**，转发一断 worker 当场炸，就成了"变异体自己先死"的翻版。

#### 四、⚠️ 只证"标签不一样"是不够的：M7b 钉住对照的**前提**

第一版 M7 只断言"变异体那一轮暂停窗口内标签不是「已暂停」"。**这是个不成立的对照**：
标签不同完全可能因为**压根没暂停**（比如变异体把暂停也弄坏了）—— 那它证明的是别的东西。

补 **M7b**：用与 M2 **同一把尺子**（同一窗口、同一采样函数）复核变异体那一轮里暂停
仍生效（实测 **+4**，闸门 5）⇒ 差别只可能来自文案分支。**这一条红了，M7 就不是有效对照。**

#### 五、判据为什么不写成"窗口内每一条都是已暂停"

标签要等下一拍 500ms 轮询才被改写，所以窗口最前面那几十毫秒**仍是旧文案**
（实测窗口内第一条就是 `42.6 KB/s`）。钉"每一条"等于把 500ms 的轮询延迟也钉进判据 ——
正是 `_checks\README.md`「第三类：计时预算」说的定时炸弹。改钉**窗口最后一条**：
那一刻已被刷过 ≥4 次，还留着旧文案只可能是**压根没切过去**。

#### 六、实测轨迹（**不是推断**，已作为 NOTE 打进用例 M）

```
1.34s/16/36.0 KB/s  →  1.56s/16/已暂停 · 已传 16  →  2.05s/20/已暂停 · 已传 20
→  4.05s/20/18.4 KB/s  →  4.55s/24/16.4 KB/s  →  5.09s/32/15.8 KB/s
```

* 暂停后 **0.22 秒**切到「已暂停」（500ms 轮询的正常延迟）；在飞的 4 个传完后
  文字从"已传 16"变成"已传 20" —— **数字是真数**，M2b 就是拿这一条钉的。
* **⚠️ 恢复瞬间的读数会比暂停前低**（实测 36.0 → 18.4 KB/s），约 1~2 秒收敛。
  这是 EMA 在暂停期间没有真实样本、窗口清空造成的固有滞后，**不是本次改动引入的**：
  改动只是把暂停期间那个**本来就错的**读数换成了「已暂停」。
* 同一段窗口在对照轮里 EMA 反而是**往上爬**的（21.3 → 42.0）—— 方向取决于
  "按下暂停时恰好有哪几个文件在飞"，**逐轮不同**。所以用例 M 只把轨迹打成 NOTE，
  **不对方向下任何断言**。

#### 七、合规与遗留

* **零新依赖**；**schema 零改动**；**布局零改动**（⓪ 档比既有最长档短，预算与进度条宽度都不变）；
  `root.after` 调用点 **15 / 9 / 8 零变化**；未新增 UI 队列消息。
* **exe 已同步**：`文件传输工具.exe` **20,783,048 字节 / SHA256 `D5F11105…`**（2026-09-19 18:51:32），
  改前那个存档为 `旧版备份\文件传输工具_20260919_裁定2前.exe`（20,783,867 / `2D31C78C…`）。
* **待判断项（没做）**：
  1. **恢复瞬间速度偏低**（文六）。可选对策是"恢复时清空滑窗"，但那会让读数从
     `0.0 KB/s` 重新爬 —— 比现在更糟。**建议维持现状**，等用户定。
  2. 打包内容探针（`_probe_pack_content.py`）**每轮都被 `run_all.py` 清掉**，
     我每次都要重写一遍。它验的是硬约束④"重打包的 exe 里确实有本轮改动"。
     **建议并入 `_verify_exe_d1.py`**（那个脚本本来就是这个用途，只是签名清单停在 D-1），
     但那是改动既有验收脚本的判据，**没获授权，没动。**

---

### 7.15 追认①/②：恢复速度读数维持现状 + 打包探针并入打包验收（**2026-09-19**）

用户追认原文：

> 1. 恢复瞬间速度读数低：维持现状。理由成立——"清空滑窗从 0 爬"更糟。
>    对应用例只打 NOTE 不下断言也正确（方向不确定）。
> 2. 打包探针并入 `_verify_exe_d1.py`：授权。硬约束④需要一个稳定的落点，
>    每轮重写不是工程。做法：把探针逻辑并入 `_verify_exe_d1.py` 的签名清单，
>    **清单跟着阶段走（每阶段完成时扩一次）**。不再单独写 `_probe_stage1_pack.py`。

**本条只改测试脚本，生产代码一个字节没动** ⇒ 上一轮的 18/18 PASS 继续有效
（`_verify_exe_d1.py` 不在 `run_all.py` 的 18 项清单里，条目数仍是 18）。

#### 一、签名清单改成"按阶段分组、只增不改"

`SIGS`（一维列表）→ `SIG_GROUPS = [(阶段名, [签名…]), …]`，`SIGS` 由它展平而来，
所以 A4/A6/A7c/A9 的既有判据**一行没改**。新增 **A4b**：**按组报命中数** ——
合成一条的话，"15/16 命中"看不出是**哪一段**没进包，而"哪一段"恰好是重打包时
最需要一眼看到的信息。

新阶段扩清单时的三条选词标准（缺一条就变成假红/假绿，已写进代码注释）：

1. 该阶段**新增**（改前那个 exe 里必然没有 —— A7c 靠这条才有判别力）；
2. **只在它里出现**：不能是任何年代都有的老名字；
3. 名字/字面量本身够独特，不会被别处误命中。

> ⚠️ **`_pause_event` 因此被剔除**：它比"多源前"还老，放进阶段一那组会让
> A7c（"改前那个 exe 里一个签名都没有"）**当场红，且红得毫无意义**。

#### 二、⚠️ 清单"写错层"：A9 当场把这条抓出来

第一版把 `dir_counter`（阶段一 Bug2 的计数出口参数名）放进了 `SIG_GROUPS`，
A9 **当场红**：它的源码侧对照查的是 `file_transfer.py`，而 `dir_counter` 是
**config / ftp_client 的参数名** —— file_transfer 只是
`iter_files_recursive(dir, self._scan_dirs)` **位置传参**，从不写出这个名字。

**这不是"包缺东西"，是清单写错了层。A9 本来就是为抓这个才存在的。**
改法：新增 **`MOD_SIGS`（跨模块签名）** + **A9c/A9d/A7d** 三条，
钉那些**不在入口脚本里**的改动。

#### 三、⚠️ 提取原语漏了三处：`co_varnames` 那一课

`code_strings` 原来只收 `co_consts` / 元组元素 / `co_names`。而**形参名与局部变量名
不在 `co_names` 里，在 `co_varnames`** —— 于是 `dir_counter` **根本取不出来**，
A9d/A9c **双双报"源码里找不到"**，看起来跟"改动没进包"一模一样。

⇒ 已补 `co_varnames` / `co_freevars` / `co_cellvars`。
**漏了三处的后果不是"少几条证据"，是假红** —— 而假红会让人去重打包一个本来就对的
exe（§7.13 那个坑的同款）。

#### 四、⚠️ 删掉一条**自己编的**反面对照

第一版还写过 `GONE = ["扫描中…"]`（"旧文案必须从新 exe 里消失"）。**A10 红了，查下来红得对**：
`_spd_w` 的候选表里就明明白白列着 `"扫描中…"`（那一档是真的会显示的文案，
只是 `_speed_text` 现在不再返回它）⇒ 这个常量**改前改后都存在，区分不了任何东西**。
留着就是 `_checks\README.md` 说的"钉了伤害形态、不是最终结果"。**已整条删除**
（连同配对的 A7d-旧版）。证据由 A4b 的**分阶段正向清单**给足，不需要虚假的负向对照来凑。

#### 五、结果

`_verify_exe_d1.py` 判据 **17 → 26 条**，全部 PASS：

| 组 | 命中 |
|---|---|
| D-1（多源 + 跨源覆盖去洪） | **11/11** |
| 阶段一（Bug1/Bug2/Bug3） | **4/4** |
| 裁定②（暂停态文案） | **1/1** |
| 跨模块（config / ftp_client 的 `dir_counter`） | **2/2** |
| 配对对照 A7c / A7d | 改前 exe **一个都没有** ✓ |

> **一个副产物**：`code_strings` 补齐 varnames 之后，取到的标识符从 929 → **1117** 个
> （改前那个 exe 825 → 1001）。A6/A7c 在更宽的集合下**仍然全绿** ——
> 这两条对照在"取法变宽"之后依然站得住，不是靠集合窄才成立的。

---

### 7.16 任务 1：`files` 主键改 `src_path`（schema **v2 → v3**）+ 追认第 3 点（**2026-09-19 夜**）

落地记录：`_checks\_nightly\19_step1_pk_srcpath.md`（任务 1）、
`20_step_tab2_note.md`（追认第 3 点）。

#### 一、这一刀挡的是什么：**症状比立项时描述的窄，但两条都是真的**

立项写的是"同源内同名文件的第二个被静默跳过"。**这句话在单次运行里不成立** ——
`_plan_target(base, fname, occupied)` 的 `occupied` 集合在**一次运行内**就把同名冲突
解掉了（第二个自动改名 `1_1.jpg`）。那条护栏一直有效。

改前的真实症状是**两条**：

| 症状 | 触发条件（三个必须同时成立） | 严重度 |
|---|---|---|
| **反复重传** | 非 flatten（两个目标路径本来就不同）→ 两行共用一个主键 → 后写的顶掉先写的 → 下一遍先写的那条查到自己那行已被覆盖、目标路径对不上 → **每跑一遍全量重传一遍** | 不丢数据，但续传形同虚设 |
| **静默漏传**（窄） | ① `flatten=True` ② 分两遍跑 ③ **新加的那个文件在 `os.walk` 里排在前面** | **真丢** —— 那个文件的内容一个字节都到不了目标盘，界面报「跳过 1 个」 |

漏传的机制（`19_step1_...md` §4.1 有完整推演）：新加的文件排在前面 ⇒ 它先被规划，
此时 `occupied` 还空着 ⇒ 它算出的目标正是**上一次另一个文件已经占下的**路径 ⇒
改前按 `(filename, src_root)` 查库查到的**正是那个文件写下的行** ⇒
目标/大小/mtime/目标文件全对得上 ⇒ 六条判据全过 ⇒ **跳过**。

> ⚠️ **一个值得记的自我纠错**：用例 B 的第一版把两个同名文件**一次性**放进源里，
> 断言"改前必丢"。实测**改前改后都不丢**（目标盘上 `1.jpg` + `1_1.jpg` 两份都在）。
> **是场景设计错了，不是代码错了。** 当时若按直觉去"修"生产代码，
> 动的就是那条本来就正确的 `occupied` 护栏。

#### 二、改动集（三个生产文件）

| 文件 | 改了什么 |
|---|---|
| `config.py` | `DB_SCHEMA_VERSION 2→3`；`files` 表 `src_path TEXT NOT NULL` + `PRIMARY KEY (src_path)`。**列顺序一个字节没动**（有探针按位置 `INSERT`） |
| `state_db.py` | 新增 `_migrate_v2_to_v3`；`_migrate_v1_to_v2` 结尾的版本号**写死 `'2'`**；`ensure_schema` 改成**逐级循环**；`mark_done` / `mark_failed` / `mark_src_deleted` / `get_file_state` 改按 `src_path`；`_maintenance_body` 的 DELETE 改 `WHERE src_path=?` |
| `file_transfer.py` | `_should_skip` 删掉 `filename` 首形参（它唯一的用处就是那次查库）；4 个调用点跟着改；`_db_dispatch` 三处埋点改传 `src_path`；启动处接 `ensure_schema` 的返回值并记一行日志 |

**`tasks` / `overwrites` / `meta` 的表结构一个字没动**（`meta` 只改了 `schema_version`
的值）。硬约束 7 在 `files` 表范围内的解除，只用在 `files` 表上。

#### 三、三处自主决策（与用户字面要求的偏差，全部留痕）

1. **老行 `src_path` 不用字面的 `src_root || filename`，用 `COALESCE(NULLIF(src_path,''), 拼接)`。**
   `filename` 存的是**裸文件名**，对嵌套文件（`D:\photos\2024\1.jpg`）字面拼接会得到
   `D:\photos\1.jpg` —— 一个**不存在的路径**，而 v2 起 `src_path` 列本来就存着真值，
   盲目覆盖等于把库里唯一正确的信息擦掉。**有真值就用真值**，只有 NULL/空串才回填。
   回填错的后果是"查不到自己 → 重传"，方向安全。
2. **`src_path` 必须显式 `NOT NULL`。** SQLite 怪癖：**非 INTEGER 的 PRIMARY KEY 列
   默认允许 NULL**（它只是个 UNIQUE 索引，而 UNIQUE 不拦 NULL）。不写就等于给
   "这一行是谁"留了一个可以无限复制的空洞。
3. **迁移时 `src_path` 撞车按 `updated_at DESC, rowid DESC` 取最新的一行，其余丢弃。**
   v1→v2 迁移留下的空 `src_path` 行 + 之后按真实路径写下的行是真实可达的组合。
   丢弃 = 少一条续传记录 = **重传**，方向安全；丢弃条数写进迁移日志。

#### 四、一路上真正抓到的问题（四件，全是探针或自查抓的）

1. **`maintenance` 的 `ProgrammingError: Incorrect number of bindings supplied`** ——
   DELETE 改 `WHERE src_path=?` 之后我仍把 `(src_path, filename)` 二元组递给
   `executemany`。**这是我自己引入的生产 bug**，被 `_probe_d1_green.py` G5.5 抓到。
2. **`_migrate_v1_to_v2` 的版本号陷阱** —— 它结尾原本盖的是 `str(config.DB_SCHEMA_VERSION)`。
   版本升 3 之后，v1 老库会在**第一级**就盖上 `'3'` 的章，**v2→v3 那一级被整个跳过**
   （`src_path` 不 NOT NULL、主键还是旧的，而版本号说"已经是 3 了"）。
   **只测"v1 库会不会变红"根本测不出来 —— 它一路绿着。**
3. **迁移去重的性能** —— 第一版用相关子查询 = 表达式比较、索引失效 = O(n²)，
   20 万行会跑到天亮。先查 `sqlite3.sqlite_version` = 3.45.3（≥3.25）才换成
   `ROW_NUMBER() OVER (PARTITION BY ...)`。
4. **上面 §一 那条自我纠错**（用例 B 的场景设计）。

#### 五、验收与对照

| 项 | 结果 |
|---|---|
| `_verify_task1.py`（**真实界面 · 真实传输**，不是夹具） | **26 PASS / 0 FAIL** —— A 组 DICOM 续传（跑三遍：全传 / 全跳过 / 只重传变了的那 1 个）、B 组静默漏传那条窄路、C 组反复重传那条路 |
| `_probe_d1_green.py`（v3 转绿版） | **60 PASS / 0 FAIL** —— 含 v1→v3 **逐级**升级、两份备份、迁移失败**整体回滚**（v1 路径与 v2 路径各测一遍）、`src_path` 真值不被覆盖、空值回填、撞车去重 `dropped==1` |
| `_probe_pk_srcpath.py`（**阳性对照**，整棵副本） | 两变体都按预期：`base` → 不跳过 / 库里 2 行；`m1_v2_pk`（主键+判重口径一起退回 v2，6 处 patch）→ **跳过** / 库里 1 行 |
| 全量回归 `run_all.py` | **18/18 PASS**，退出码 0，产物无污染（**两轮都过**：只含任务 1 的一轮、含追认第 3 点的一轮） |
| exe 重打包 + `_verify_exe_d1.py` | **41 PASS / 0 FAIL**；B4 = 客户区 **888x717**（未变） |

**exe 指纹世代**（本轮多了一代）：

| 世代 | 大小 | SHA256 | 存档名 |
|---|---|---|---|
| 主键前 | 20,804,130 | `898D6588…` | `旧版备份\文件传输工具_20260919_主键前.exe` |
| 任务 1 | 20,805,919 | `580D0E9A…` | `旧版备份\文件传输工具_20260919_主键后小字前.exe` |
| **任务 1 + 追认第 3 点** | **20,804,280** | **`374E7946C6E4A1BBE370D12BB8CE478B9D016681BFD8A461BB45805AB6CF8038`** | 当前根目录 |

> ⚠️ **新 exe 比旧 exe 小了 1639 字节**，而这一轮唯一的改动是把提示语**改长**。
> 真实原因：**PYZ 是 zlib 压缩的**，"源码字符串变长了"与"二进制变大了"不是一回事。
> 要紧的是**反过来**：真忘了重打包时 exe 大小**一动不动**，一样看不出异常 ——
> 所以"改了源码必须重打包"这条纪律，**在验收里必须有一条能证明"它进了包"的断言**。
> 本轮就是按这条加的「追认第3点」签名组。

**新增的打包判据（§7.15 约定"清单跟着阶段走"）**：
- `SIG_GROUPS` 加「任务1」一段 2 个词（`_dropped`、`[状态库] 升级到 schema v3：`）——
  它们只证明**改动进了入口脚本**，证明不了主键换了；
- `MOD_SIGS` 加 `state_db` 的 `_migrate_v2_to_v3` 与 `MIGRATIONS`；
- **新增 `SUBSTR_SIGS` + A11 / A11c / A9e 三条**：schema 的形状从来不是**独立常量**，
  它躺在 `config._SCHEMA_DDL` 那**一条**多行字符串里，名字签名（集合精确匹配）够不着它。
  这是全套检查里**唯一一处子串匹配**，所以单列一张表、单起一组断言。
  新 exe 里有 `PRIMARY KEY (src_path)` ✓，改前那个 exe（schema **v1**，
  列级 `filename TEXT PRIMARY KEY`）里没有 ✓。
- `SIG_GROUPS` 加「追认第3点」段 1 个词：Tab2 提示语**整句**
  `（FTP 连接断开后的重连次数 · 仅连接池生效）`。
  **第一版写的是片段 `仅连接池生效`，A9 当场红** —— A9/A4 是**集合精确匹配**，
  而 `co_consts` 里存的是整句。**与 D-1 那段注释记的是同一个坑，这是我第二次踩。**
  A9 又一次抓到的是**清单**、不是产品 —— 这正是它存在的理由。

#### 六、追认第 3 点：Tab2「断线重连次数」加小字「仅连接池生效」

落成的是 `（FTP 连接断开后的重连次数 · 仅连接池生效）` ——
**并进同一行，不是另起一行。**

原因（`_probe_tab2_note.py` 实测，不是估计）：`geometry("888x717")` 写死，
内容变高**不会撑大窗口、只会裁掉底部**。另起一行 → 设置页 `reqheight 649 > 643`，
**底部"日志导出"那块被裁 6px**；并进同一行 → 余 15px。
而横向余量有 **502px**（这行提示语并进去之后才 256px）。

两条出路里选了零代价的那条。**没有**去抬窗口高度 —— 那会连带改掉一条打包验收判据
（B4 的 `888x717` 与它背后 `880x660 → 880x690 → 888x717` 的记录），
为了排版形式付这个代价不划算。要改回两行的做法写在代码注释里（约 10 行）。

> 6px 的裁切**在截图上几乎看不出来** —— 是探针拦下的，不是眼睛。

#### 七、这一轮新增的探针/脚本台账

| 文件 | 是什么 |
|---|---|
| `_checks\_verify_task1.py` | 任务 1 的真实界面验收（三条） |
| `_checks\_pk_driver.py` | 场景驱动器（被复制进每个突变副本再跑） |
| `_checks\_probe_pk_srcpath.py` | 主键改动的**阳性对照**（两变体，独立脚本，不在 `run_all` 里） |
| `_checks\_probe_tab2_note.py` | Tab 内容 `reqheight` vs `height` —— 溢出即被裁 |
| `_checks\_probe_tab2_width.py` | 提示语右边缘 vs 页宽 |

#### 八、任务 2 / 任务 3 的方案（**只出方案**）

- `_checks\_nightly\21_plan_stage3.md`（阶段三：共享文件夹 + 扫描缓存）
  —— **共享模式给出了完整改动集**；**扫描缓存持异议、不落代码**：
  跳过"没变过的目录"必然漏掉"**文件内容变了、目录没变**"的修改
  （目录 mtime 不随文件内容变化；而文件的 size/mtime **只能靠列它所在的目录拿到**），
  即"因为查不到，所以当作没变" —— 与 `_should_skip` 既有的
  "宁可重传，不可漏传"（`:2172-2179`）**正好相反**。备选方案与建议见该文 §4.5 / §5。
- `_checks\_nightly\22_plan_stage4.md`（阶段四：定时任务）
  —— 8 个待定问题逐条给了答案；**架构级拦路石**：`FileTransferApp` 全链绑死 Tk，
  无头模式**不能只加一个 `if` 分支**；推荐路线 B（`withdraw()` 的 Tk + messagebox 记录器 +
  文件日志 sink），并指出它与共享模式的**同一条硬耦合**：计划任务必须配成
  **"只在用户登录时运行"**（不加 `/RU` `/RP`）。

---

### 7.17 任务 2 / 阶段三步 1：**共享文件夹模式**（UNC 走本地分支）（**2026-09-19 夜**）

#### 一、一句话

源类型菜单多一个 `share`，**底层走本地那一条分支**（同一个 worker、同一条 `os.walk` + `copy2`），
凭据交给 Windows。**已验收（34 PASS / 0 FAIL，含真传 UNC）、已回归（18/18）、已打包（42 PASS）。**
同一条任务里的**扫描缓存没有做** —— **持异议**，见 §7.17.6。

#### 二、落点（全部在 `file_transfer.py`，`5163` 行）

| # | 位置 | 改什么 |
|---|---|---|
| 1 | 模块级 `:48` / `:54` | 新增 `_LOCAL_LIKE_SRC = ("local", "share")` 与 `_is_unc_path(p)`（认 `\\` 与 `//`） |
| 2 | 源类型菜单 `:1075` | `("local","local","ftp")` → `("local","local","ftp","share")`（**目标侧 `:1096` 不动**） |
| 3 | `_browse_source` `:1726` | 加 `share` 分支 → `_pick_share_source()` |
| 4 | **新增** `_pick_share_source` `:1913-1935` | `simpledialog.askstring` 收 UNC，**刻意不判存在** |
| 5 | `_start_next_source` `:2035` / `:2053-2058` | 按前缀写回类型；预检**照做**（见 §7.17.4） |
| 6 | `_launch_source` `:2080` / `:2096` / `:2108` / `:2214` | `== "local"` → `in _LOCAL_LIKE_SRC`；**不新开 worker、不新路线** |
| 7 | `_check_local_path` `:1948-1954` | UNC 的"不存在"多给一句能照做的话；**判据本身一字未动** |

**不碰**：状态库 schema（`src_type` 只是 `tasks` 里的字符串）／`_should_skip` 全家／
`_plan_target`／`_atomic_write_local`／FTP 三条路线。**无新依赖。**

#### 三、验收：`_checks\_verify_stage3_share.py`（**34 PASS / 0 FAIL**）

**最硬的一条（B 组）不是"分类对了"，是文件真从一条 UNC 传出来了**：用**回环 SMB** 当一条真共享 ——
物理目录 `D:\dcm_test\stage3\share_src`，换地址 `\\127.0.0.1\D$\dcm_test\stage3\share_src` 去读它
（**产物仍落在既有测试区**，但被测代码看到的是 UNC 字符串、走的是 SMB 那一趟）。

- **B1**：3 个文件全传（含子目录），**内容逐字节相同**（448 字节 ×3）—— 不是"传了个同名空文件"；
- **B2**：第 2 遍 **复制 0 / 跳过 3** —— **续传在共享源上一样生效**（`files` 表按 `src_path` 记账，UNC 正常入账）。

**反向对照**（没有它们，上面只能说明"它一直是那样"）：

| 对照 | 断言 |
|---|---|
| A3 vs **A4** | 同一对目录换**本地**地址时菜单停回 `local` —— 证明 `share` 是**按路径前缀写回来的** |
| C1-2 vs **C2** | UNC 打不通 → 「**共享文件夹**不存在」+「先去资源管理器连一次」；本地不存在 → 「源路径不存在」且**不含**共享提示 |
| C1b | 类型设 `local`、路径是 UNC 时**同样**给共享提示 —— 提示**认路径、不认菜单值** |
| D1-2 | 目标菜单里**没有** `share`（本刀只加源侧） |
| D3 | 目标落在共享源内部被挡（`commonpath` 对 UNC 一样算得对） |

#### 四、⚠️ 本刀**推翻了它自己方案里的一条**：共享**照做**预检

`21_plan_stage3.md` §2.2 第 3 条原写"共享**不做** `os.path.exists`，理由是打不通的 UNC 会卡到 SMB 超时
（当时写的"实测 ~20 秒"）"。**"实测"那两个字当时是估计。** 真量之后（`_probe_unc_stat_first.py`）：

| 量什么 | 结果 |
|---|---|
| **第一次**碰一个不可达主机（TEST-NET-1 段，保证不可路由） | **21.03s** → `FileNotFoundError [WinError 53]` |
| 再碰**同一主机**（换共享名 / 加子目录） | **0.00s** —— 负缓存**按主机记** |
| 主机名解析不了 | 1.26s（DNS 失败很快） |
| `_check_local_path` 的重试节奏 | `FileNotFoundError` 是**不重试**的那一支 → 无 3 倍放大 |
| 回环死共享（`WinError 67`） | **0.09s**（C 组用的是这一类，所以 C 验的是**行为**不是秒数） |

**真实形状：一个没碰过的死主机付一次 21 秒，之后这台主机的一切都是瞬时的，且结束在正确结果上（跳过、继续下一个）。**
原设计换来的"不卡"，代价是**静默的假成功**：不预检 ⇒ 传输照跑 ⇒ `os.walk` 扫出 0 个文件 ⇒
报「全部完成：复制 0 个」。**用一个 21 秒的停顿换一个假的成功，不划算。** 于是改成共享与本地走**完全相同**的三处路径检查。

> **代价写明不藏**：没碰过的死主机会冻界面 21 秒（预检在主线程）；同一主机只付一次。
> 这与"今天把 UNC 直接填进本地框"的现状**逐字相同** —— 本刀既没引入也没恶化。
> 要治是**独立的刀**（备选 E：带超时的探测），对今天已存在的用法同样成立。

#### 五、本轮的硬数字

| 项 | 结果 |
|---|---|
| `_verify_stage3_share.py` | **34 PASS / 0 FAIL** |
| 全量回归 `run_all.py` | **18/18 PASS**，退出码 0，**11.2 分钟**，产物污染 PASS（**105 个**全在 `_artifacts\`），TIME_WAIT 峰值 **5813** |
| `_verify_exe_d1.py` | **42 PASS / 0 FAIL**；B4 客户区 **888x717**（未变） |
| `SIGS` | **32 → 37**（新增「阶段三（共享文件夹 / UNC）」组 5 个词） |

**exe 指纹世代**（本轮多了一代）：

| 世代 | 大小 | SHA256 | 存档名 |
|---|---|---|---|
| 主键前 | 20,804,130 | `898D6588…` | `旧版备份\文件传输工具_20260919_主键前.exe` |
| 任务 1 | 20,805,919 | `580D0E9A…` | `旧版备份\文件传输工具_20260919_主键后小字前.exe` |
| 任务 1 + 追认第 3 点 | 20,804,280 | `374E7946…` | `旧版备份\文件传输工具_20260919_共享前.exe` |
| **阶段三（共享）** | **20,807,084** | **`E333655E512DB02A493253C6A5100C20879133A8A34987E021F9A2B9F8DD3A98`** | 当前根目录 |

> 这一代**只多 2804 字节**，而上一代**少了 1639 字节** —— 两次都不能用大小判断"装没装"。
> 阶段三这一刀在 exe 层面尤其**隐形**：不改 schema、不改 FTP、不改状态库，
> 一个"忘了重打包"的 exe 跑起来与装对了的**一模一样**（直到你去看源类型菜单里有没有"共享"）。
> **新增的 5 个签名就是为这件事存在的**（`_LOCAL_LIKE_SRC` / `_is_unc_path` / `_pick_share_source`
> + 两条**完整字面量**：`添加共享文件夹`、`（共享：请先在资源管理器里连一次它）`）。

#### 六、扫描缓存：**持异议，没落代码** → `_checks\_nightly\23_STOP_scan_cache.md`

跳过"没变过的目录"必然漏掉"**文件内容变了、目录没变**"的修改 ——
目录 mtime **不随文件内容变化**；而文件的 size/mtime **只能靠列它所在的目录拿到**。
合起来是"因为查不到，所以当作没变"，与 `_should_skip` 既有立场（`:2172-2179`，宁可重传）**正好相反**，
且**无症状**（目标盘上少几个文件，日志里一个红字都没有）。
**这不是"少做一件"，是往已经建起来的判据体系里加一个方向相反的机制。**

> 触发的 STOP 条件：**7（发现新的数据安全风险）** + **硬约束 8**（数据安全关键决策必须先停下问）。
> **只停这一个子项**，其余照做。

#### 七、遗留（**都留着没改**，逐条给理由）

1. ⚠️ **既有缺陷观察**：多源序列里**第一个源被跳过**时，日志**从不清** ——
   `_launch_source` 的清空条件是 `if self._src_index <= 1:`，而走到那里时 `_src_index` 已是 2，**永不触发**。
   **证据**：C 组日志第一行之后还挂着上一轮（B2）的 `传输完成：复制 0 个，跳过 3 个`。
   **属 D-1 既有行为、不在本刀范围、不改**（动它要重跑裁定①/③ 那条线上的日志用例）。**留痕待拍板。**
   > ✅ **已了结**：用户清单第 1 条即点名修它，**已单开一刀修掉**（同一条刀下还修了症状不同的第二个缺陷：
   > 队列**尾部**的源被跳过 ⇒ 整条汇总行丢失、还多打一句与事实相反的「没有可执行的来源」）。
   > 36 PASS / 0 FAIL + 阳性对照 3 变体全 OK，见 `_checks\_nightly\25_step_multi_source_log.md`。
2. **死主机 21 秒**：见 §四。既有、未引入、未恶化。
3. **本刀修的三处是夹具/证据问题，不是产品问题**（`_completed` 逐源重置导致取错数、
   `传输结束` 只在有失败时才打、D2 证据列取了最终态）—— 详见 `23_step_stage3_share.md` §4。

---

### 7.18 任务 3 / 阶段四：**无头定时任务 + 新 Tab3「定时任务」**（**2026-09-19 夜**）

#### 一、一句话

路线 B 落地 —— **不假装"没有 GUI"，而是真的建一个 `tk.Tk()` 然后 `withdraw()` 把它藏起来**，
整套既有逻辑**一行不改**地跑在一条真实（只是看不见）的 Tk 主循环上。
配套：**Tab3 管任务定义** + `schtasks` 注册/注销。
**四层验收全绿 + 全量回归 20/20 + 已重打包。**

#### 二、落点

| # | 改什么 | 落在哪 |
|---|---|---|
| 1 | **入口分支**：`--run-task <名>` 认参数、`tk.Tk()` + `withdraw()` 起真窗口 | `_parse_run_task_arg` `:261` / `_run_headless` `:286` / `__main__` |
| 2 | **配置读写**：任务定义存 `~\.ftp_transfer_schedules.json` | `config.py` 的 `schtasks_run_command` / `SCHEDULE_TOP_FOLDER` |
| 3 | **日志文件 sink**：无头下日志写文件（GUI 下仍写 Tk） | `_open_log_sink` / `_log_sink_write` / `_headless_close_sink` `:6127` |
| 4 | **锁冲突不弹框**：无头下"让路"直接以退出码 2 收口 | `_HeadlessMessageBox` `:85` 总闸 + 锁分支 |
| 5 | **新 Tab3「定时任务」**：建/删/改/启停/注册状态 | `_build_task_tab` `:1632` 一族（24 个方法，约 470 行） |
| 6 | **`schtasks` 注册/注销** | `_schtasks_run` `:370` / `_sched_register` `:2009` / `_sched_unregister` `:2016` |

**退出码五档不变**：0 全成功 / 1 部分失败 / 2 让路(锁) / 3 完全失败 / 4 起不来。
**无新依赖。schema 仍是 v3。**

#### 三、四层验收的数字

| 层 | 脚本 | 结果 |
|---|---|---|
| 无头行为 | `_verify_headless.py` | **100 PASS / 0 FAIL**（回归里 4.7s） |
| Tab3 行为 | `_verify_schedule_tab.py` | **84 PASS / 0 FAIL**（回归里 1.2s） |
| 打包验收 | `_verify_exe_d1.py` | **全项 PASS**（A4 命中 **52/52**、8 个 A4b 分组全过、A6/A7c/A7d/A9c/A11 全过、B3~B8 全过） |
| 全链路（**真计划任务**） | `_schtasks_selftest.py` | **通过** —— 自清理注册、实机唤起、自删成功（`28_step_schtasks_selftest.md`） |
| 全量回归 | `run_all.py` | **20/20 PASS**（18 → **20**），11.3 分钟，产物污染 PASS（**108 个**全在 `_artifacts\`），TIME_WAIT 峰值 **5792** |

**exe**：**20,853,259 字节**（阶段四前 20,807,748，**+45,511**）。
改前那一代存档为 `旧版备份\文件传输工具_20260919_阶段四前.exe`。

#### 四、⚠️ 本阶段最重要的发现：`_install_headless_messagebox` **只换了一半**

原实现只换了 `file_transfer.messagebox`，**没换 `ui_dialogs.messagebox`**。
而 `ui_dialogs.py` 里写的是 `from tkinter import ttk, messagebox` ——
那会在**它自己的命名空间里再绑一个名字**，换 `file_transfer` 那份对它**毫无影响**。
（原注释给的理由是「真去改另一个模块反而会让 GUI 模式受影响」—— **这个理由是错的**：本函数只在无头分支里被调用。）

**真后果**（无头下）：弹真模态框 ⇒ **任务永远不结束** ⇒ 它握着的 `state_db` 任务锁**永不释放**
⇒ 此后每次定时运行都以「让路」退出。用户看到的是
**"任务从某天起再也不传文件了，界面上也没报错"**。

写 Tab3 探针时**实际踩到了它**（探针没有 mainloop，永远等一个没人点的按钮）。
修：两个模块都换 + `try` 兜底 + `_verify_headless.py` 加 4 条断言（含反向对照：`tkinter.messagebox` 没被动过）。

> **这条值得单独记**：它是**"无人值守"这个新场景把一条既有假设打穿的地方**。
> GUI 下"弹个框等人点"是正常的；同一个框在无头下就是**永久死锁**。

#### 五、⚠️ CPython 3.12 把 `%s` 模板改写成 f-string ⇒ 打包验收红了 2 条

**根因不是包有问题，是 `compile()` 阶段的改写**。触发条件（已实测成表，探针归档在
`_checks\_nightly\_evidence\_probe_trigger.py` 与常驻回归 `_probe_pct_split.py`）：

- LHS 必须是**字符串字面量**，RHS 必须是**元组**，**参数数量必须匹配**，
  且**元组里至少有一个元素不是常量**（变量 / 下标 / 属性 / 条件式 / 调用）
  ⇒ 才会改写；**元组全是常量时反而不改写**（对不上也放弃改写）；
- 改写后以 `BUILD_STRING` + `FORMAT_VALUE` 在每个 `%s` 处**拆分常量** ⇒ 整句在编译后**不存在**；
- **`%d` / `%i` / `%f` / `%x` 不会被改写**（都要非 str 转换，`FORMAT_VALUE` 只有 str/repr/ascii）；
  **`%r` / `%a` 会被改写**。

> ⚠️ **2026-09-20 更正：上面第一条原先写的是「RHS 必须是字面量元组」—— 恰好写反。**
> 实测「元组**全是常量**」那一格（`"…%s…" % ("x",)`）**根本不改写**，整句常量原样保留。
> 写反的根因：旧探针 `_probe_trigger.py` 的正例**条条都带变量**（`(a, b)` / `(a,)` /
> `(a, " ".join(k))`），而反例只有 `%d` 和个数不对 —— **唯独缺「全常量元组」这一格**，
> 而那一格正是结论写反的地方。**正例全落在一个隐变量上时，反例必须去扫那个隐变量的另一侧。**
> 同批更正：`split_hint()` 里"`%s/%r`"被 `%r` 打成"`%s/'%r'`"的格式化 bug；
> 以及"窥孔优化"这个**没验证过的趟名**——现在只说"`compile()` 阶段"。
> 处置：把探针补成 8 格（4 正 4 反、**逐样本单独 `compile()`**）并**挂进常驻回归**
> （`SUITES` 19 → 20）；第一版探针**自己红过 3 条**，这就是它"不是橡皮章"的证据。

处置：签名换成**编译后真实存在**的片段（如 `"[无头·本该弹的框] ("`、`"[定时任务] 已注册「"`）。

**真正的根因是"筛选器与验收器口径不一致"**：`_pick_sigs_s4.py` 走 `ast.parse`，而 A9 走 `compile()`。
**筛选器存在的全部意义就是"在签名进清单之前，用验收器的口径先判一次"** ——
口径不一致等于没筛，而且问题在 **exe 已经打完包之后**才暴露。已改成同源口径（`V.code_strings(compile(...))`）。

> **这个坑现在靠注释防，不靠机制防。**（可机制化：A9 报红时顺带提示"是不是被 `%s` 切开了"。
> **本轮没做** —— 属改验收器行为。）
>
> ✅ **【2026-09-20 已做，本条作废】** 机制**已经落地**：`_verify_exe_d1.split_hint()`
> （`_verify_exe_d1.py:727`），挂在 A9/A9b/A9d/A9e 与包侧 A4/A4b/A9c/A11 共 **8 个**报红分支上。
> 上面那句"本轮没做"是**信息过期**，不是没实现 —— 写它的时候确实没做。
>
> 而"机制落地"只解决了一半：**那条提示只在"已经红了"的分支里跑**，
> 全绿的每一轮回归里它一次都跑不到 ⇒ **它自己是不是对的，从来没有被验证过**。
> 补上的是 `_checks\_probe_pct_split.py`（**已进常驻回归**）：
> 把"前提本身"（8 格逐样本 `compile()`，4 正 4 反）与"提示器"（该响的响 / 不该响的不响 /
> 文案口径与实测绑定）**两个方向一起验**。
> **它一上线就抓到了自己人** —— 见本节上方那条更正。

#### 六、自主决策（逐条记依据）

1. **`run_all.py` 的用例数 18 → 20**：新加两条行为套件（`_verify_headless` / `_verify_schedule_tab`）
   并改文档里的数字（三处）。**不是放宽，是新增覆盖** —— 这两条是本阶段的核心交付，不进回归等于没人守。
2. **三处静态检查的基线更新（不是放宽判据）**：`check_stage1_ast_whitelist` 白名单 +2、
   `check_stage1_after_audit` 计数 15→19 / 9→11、`_check_anchor_shift` 的 `LEGIT_REWRITES` +6。
   三条都**只动基线、不动断言逻辑**；脚本要求"先确认线程归属再登记"，已逐条核实
   （`_enter_headless` 在 `file_transfer.py:332` 的 `__main__` 里、`mainloop()` **之前**调用，全程主线程）。
3. **锚点那 6 条的性质要单独说清楚**：行文本**一字未改**，变的是**缩进 8 格 → 12 格**
   （外面套了一层 `if _HEADLESS_TASK is None:`）。而 `undo_prefix` 只还原**模块前缀**、**不碰缩进**。
   **为什么不去放宽 `undo_prefix` 让缩进不参与比较**：缩进在 Python 里是**语法**，
   那样做会让整把尺子对"缩进被改坏"彻底失明。**登记一条、写明新旧两代，比让尺子变钝正确。**
4. **`_checks\_sched_tab_inner.py` 搬家（`_artifacts\` → `_checks\`）**：见 §七.1。

#### 七、⚠️ 本轮踩到并已修掉的结构性缺陷

1. **`_artifacts\` 里放了"要跑的代码"** —— `run_all.py` 每轮开头 `reset_artifacts_dir()` **清空**该目录，
   于是内层脚本在"跑它之前"就被删了。症状极不友好：子进程报 `can't open file`、退出码 2、PASS 0 / FAIL 0
   —— **看起来像探针自己崩了**，而不是"文件没了"。单跑一直是对的，**进了 run_all 才红**。
   盘上无副本（`shutil.rmtree` 不进回收站）。
   **修法：从会话记录重放 Write+Edit 还原**（不凭记忆重写 —— 那等于换一把新尺子，
   而"84 PASS"是**原件**跑出来的），搬到 `_checks\`，并加"开跑前先断言资源存在"的守卫。
   **规则固化：`_artifacts\` 只放"跑出来的产物"，不放"要跑的代码"。**
2. **写死层数的 `PROJ` 求法**：还原后报 `ModuleNotFoundError: No module named 'config'` ——
   原脚本写 `PROJ = os.path.dirname(os.path.dirname(HERE))`，**位置一挪层数就错**。
   改成按**内容**往上找装了 `file_transfer.py` 的那一层。

#### 八、遗留 / 已知限制

1. **`schtasks` 只实测了 `/SC ONCE`**。`/SC DAILY` / `/SC WEEKLY` 走同一段注册代码，
   命令行往返有验收覆盖，但"系统真的会在那个时刻唤起"**只有 ONCE 有实机证据**。
2. **`/Z` 双保险没走通** —— 与 `/SC ONCE` **不兼容**（实测：`错误: 任务 XML 缺少个所需元素或属性。(40,4):EndBoundary:`）。
3. **无头模式要求用户处于登录状态**（窗口站）。这条**本来就绕不开**：共享文件夹的凭据是登录会话级的。
   所以注册时**不加 `/RU` `/RP`**，即「只在用户登录时运行」—— 前提与共享模式是同一条。
4. **`%s` 模板签名这个坑靠注释防，不靠机制防**（见 §五）。
5. ⚠️ **`run_all` 会动 `~\.ftp_transfer_state.db`** —— `auto_test_stage2a.py` 的 `fresh_db()`
   把既有库**挪到 `.autotest_bak`** 再建新库。今晚**只读**读过内容证明那一直是**测试夹具**
   （`src_root` = `S`/`S2`/`X`，`dst_root` = `D`/`D2`/`/`），**没有用户数据**。
   但**换成真库就是"跑一次回归 = 用户的任务历史被换掉"**，且不自动回来。
   详见 `_checks\_nightly\31_中途 kill 的代价.md`。

> **顺带一条**：`_verify_schedule_tab.py` / `_schtasks_selftest.py` 里那句"真状态库指纹未变 ✅"，
> **断言本身没写错**（那个路径确实是程序读写的路径），但**措辞把保护强度说过头了** ——
> 它比对的本来就是回归套件的草稿纸。**没改**（改验收器措辞属改验收行为）。
> **建议**：要么改成"测试库指纹"，要么**显式断言**"当前 `DB_PATH` 是测试库"（例如检查 `src_root` 是不是单字母占位）。

#### 九、本阶段的行数（**用 Python 自己数**，2026-09-19 收口时）

| 模块 | 行数 |
|---|---|
| `file_transfer.py` | **6682** |
| `config.py` | **1317** |
| `ftp_client.py` | 882 |
| `state_db.py` | 829 |
| `ui_dialogs.py` | **606** |
| **合计** | **10316** |

> §7.17 记的 `file_transfer.py` **5163** 是**阶段三那一刻**的值。差额来自阶段四的
> 24 个 Tab3 方法（约 470 行）、无头入口一族（约 380 行）与 log-sink 一族等。
> **按本文档的既有约定：行数会变，引用前必须重测，权威量法是 Python 自己数。**

---

### 7.19 状态库污染事故的根因与处置（**2026-09-20 下午**）

> 这一节回答三个问题：**哪个环节导致的**、**为什么备份也污染了**、**甲方案落地后能不能防住同类**。
> 全部结论都有盘上的实测证据；推断部分**逐条标了"这是推断"**。

#### 7.19.1 事故是什么

`~\.ftp_transfer_state.db`（**用户真实家目录**）每跑一轮回归就被挪成
`.ftp_transfer_state.db.autotest_bak`（**固定名字**），且里面的数据是测试数据。

#### 7.19.2 哪个环节导致的 —— **`run_all.py` 的套件循环，不是探针**

```
run_all.py:318-320   subprocess.run([...], env=dict(os.environ))     ← 原样透传，无重定向
auto_test_stage2a.py:38   DB_PATH = os.path.join(os.path.expanduser("~"), ".ftp_transfer_state.db")
```

`expanduser("~")` 在子进程里展开成**真实家目录**，六个 `auto_test_stage*.py` 全都在这个路径上
调 `fresh_db()` 挪库。**探针（`_probe_*` / `_verify_*`）不是肇事者** —— 它们各有自己的沙箱家目录
（`_artifacts\_*_home\`）。

#### 7.19.3 ⚠️ 守卫为什么没拦住 —— **先前的说明是错的，这里更正**

事故初报时写的是：「`_fixture_kind` 把真库判成『占位形状』的夹具 ⇒ 放行」。
**对着 `_fixture_guard.py` 复核后确认：不是这一支。**

放行它的是**白名单那一支**：

```python
_fixture_guard.py:50    FIXTURE_ROOTS = (r"D:\dcm_test",)
```

库里 `tasks.src_root` 的值是 `D:\dcm_test\src` —— 它**带盘符、带反斜杠**，
根本走不到「无盘符 + 无反斜杠 + 无 `://`」那条占位判据；但它**落在 `D:\dcm_test` 之下**，
于是 `_fixture_kind()` 返回 `("known", r"D:\dcm_test")` ⇒ `classify_db()` 判 `FIXTURE` ⇒ 放行。

> 实测确认：`_verify_headless.py` 打印的是 `归属判定 fixture：src_root 全在测试目录内：['D:\dcm_test\src']`
> —— 这是 `classify_db()` 白名单分支的话术，不是占位分支的话术。

**更根本的失效模式（这才是要害）**：

> 判据读的是「**库里写的 `src_root` 是不是测试目录**」，
> 而这些 `src_root` **本来就是套件自己写进去的** —— 因为套件正是在这个库上跑的。

判据和它要判的对象被**同一个来源**喂着，于是**天然无法区分**「这是测试库」与
「这是用户库、只是被我们写成了测试的样子」。套件对着真家目录跑一次，
真家目录那个库就**永久地长成了夹具的样子** —— 此后每一轮守卫都会放行。
**它不是"被绕过"，它是"被判据认领了"。**

#### 7.19.4 污染范围实测（**副本上分析，原件指纹全程未变**）

做法：把 `.db` + `-wal` 拷到 `D:\dcm_test\_db_analysis\`，**只在副本上查**；
分析前后两次断言原件 `(size, mtime)` 逐位一致。

| 文件 | 时间 | schema | tasks | files | `src_root` | 判定 |
|---|---|---|---|---|---|---|
| `~\.ftp_transfer_state.db` | 09-20 13:16:27 | v3 | 3 | 5000 | 全部 `D:\dcm_test\src` | **100% 测试数据** |
| `.ftp_transfer_state.db.autotest_bak` | 09-20 13:16:18 | v3 | 2 | 5000 | 全部 `D:\dcm_test\src` | **100% 测试数据** |
| `.ftp_transfer_state.db.v2.bak` | 09-19 20:19:46 | v2 | 1 | 5 | `X`（占位） | **100% 测试数据** |

三条任务的时间戳 `created_at 13:16:09 ~ 13:16:27` 全部落在被 kill 的那轮回归窗口内。

**「有多少行可能是真实数据」= 0 行。**

**决定性旁证**：本轮新造的**空**沙箱家目录 `D:\dcm_test\_sandbox_home\`，
跑完一轮回归后库内容是 `tasks=1 files=5 src_root=['X']` ——
与 09-19 20:19 的 `.v2.bak` **形状完全一致**。
⇒ `.v2.bak` 就是套件在"当时还干净的家目录"里产出的东西，
⇒ **真家目录那个库最早可考的版本（09-19 20:19）就已经是测试数据了**。

> ⚠️ 这**不等于**"用户从来没丢过数据"。它只说明：**盘上现存的所有快照里都没有真实数据**。
> 若曾经有，它在 09-19 20:19 之前就已经不在了 —— 那一段**从盘上无法回溯**，不写成结论。

**用户点名的两条"真实数据特征"都被证伪**（记下来，免得下次再当成线索）：

| 线索 | 命中 | 实情 |
|---|---|---|
| host `10.` | 50 行 | 命中的是 `I000010.dcm` `I000110.dcm` … —— **文件名里的数字 + 扩展名那个点** |
| host `172.` | 5 行 | 同上，`I000172.dcm` `I001172.dcm` … |

⇒ 那是 `LIKE '%10.%'` 打在**编号文件名**上的必然误报，**不是主机号**。

#### 7.19.5 为什么备份也污染了

**因为备份保护的从来就是测试产物。** 逐个说：

| 备份 | 它是什么 | 为什么"去不了污染" |
|---|---|---|
| `.autotest_bak` | `fresh_db()` 挪走的那一份 | 它 = **上一轮套件留下的库** |
| `.v2.bak` | v2→v3 迁移时的自动备份 | 它 = **当时的库**，而当时已是测试数据（见 §7.19.4） |
| `_real_db_backup_20260920\`（本次新建） | 发现事故后做的人工保全 | 取的是 13:16:27 那一刻 —— **那一刻库里已经是测试数据了** |

⇒ 「污染之后取的备份」不可能还原污染之前的状态。**这不是备份做错了，
是"发现得太晚"**：事故被发现时，可保护的真实数据已经不存在了。

#### 7.19.6 甲方案（已落地）能不能防住同类

**能防住它要防的那一类**：套件循环现在走 `env=_sandbox_env()`，
家目录改道到 `_artifacts\_run_all_home\`（每轮被 `reset_artifacts_dir()` 清掉，从干净开始）。
落地后实测：跑完整轮回归，**真库指纹逐位未变**。

**但"改道"依赖一个前提** —— 生产代码里所有家目录路径都由 `expanduser("~")` **现算**。
前提不能靠约定，所以同一批补了 **`_checks\check_home_paths.py`**
（常驻回归 `SUITES` **第 6 项** —— ⚠️ 原写"第 24 项"，是把 `COMPILE_TARGETS` 的 5 行
py_compile 也数进去了；"24"是 run_all 打出的**总行数**，不是它在清单里的序号。同一处
错还出现在 `SUMMARY.md` 与 `_nightly\38`，均已更正）：
扫五个生产模块，禁家目录字面量，禁 `expanduser("~别人")`。
它自带 12 条阳性对照（该抓的抓住、该放的放行）——
**写它的时候这组对照当场抓出两个真 bug**：正则漏 `(?i)` 让 `/Users/…` 整类逃逸、
一条样本自身语法非法把检查带崩。没有那组对照，这个洞会一直躺着。

**⚠️ 甲**不**覆盖的地方（如实记，别当成已经全防住了）**：

1. **不是所有入口都在 `run_all.py` 的循环里**。`_verify_exe_d1.py`（手工跑）、
   单个套件手工跑、`_probe_*` 手工跑 —— 这些进程吃不到 `_sandbox_env()`，
   仍然会展开到真家目录。**要覆盖它们，得把改道下沉到各脚本自己**，
   或加一个"跑任何 `_checks` 脚本都用沙箱家目录"的统一入口。
2. **判据本身仍然是"看内容"**。`_fixture_guard` 的设计缺陷（§7.19.3）没有修，
   只是**被绕开了** —— 现在真家目录那个库不再被套件写，所以它不会再被误判。
   但"判据和对象同源"这个结构性问题**原样还在**。

#### 7.19.7 处置建议（**待裁定，本节不自行执行**）

| 项 | 建议 |
|---|---|
| 真库内容 | 已是 100% 测试数据 ⇒ 没有可恢复的东西。要么**清空**（走程序自带的「清空状态库」），要么**保持原样** |
| 保全备份 | `D:\dcm_test\_real_db_backup_20260920\` 可留可删 —— 它保的是一份测试数据 |
| 残余入口 | 见 §7.19.6 第 1 条，是否要覆盖由用户定 |
| `_fixture_guard` | 结构性缺陷**未修**；是否重做判据（例如改为"比对文件指纹 / 引入显式沙箱标记"）由用户定 |

---

## 7.10 P0-1 日期分层增量（**四步全落 + 已重打包 exe**，2026-09-21）

**依据**：`_checks\_nightly\45_plan_incremental.md` §A（方案）+ 用户四点裁定 A-①~④；
详录 **`_checks\_nightly\48_step_date_layer.md`**（本文是摘要，两处冲突以那份为准）。

**是什么**：源根下按 `YYYY/MM/DD` 分层的目录树，**只下探到同步点所在的那一层**，
比同步点旧的分支**整棵剪掉**、不再 `listdir` —— 省下 FTP 上最贵的那件事：列目录。

### 7.10.1 四条裁定怎么落的

| 裁定 | 落地 |
|---|---|
| **A-①** 同步点存 **`meta` 表** | `state_db` 加 `get_meta` / `set_meta` / `del_meta` / `del_meta_prefix`；**DDL 一个字没改**（零 schema 变更） |
| **A-②** **选填模板**（不自动探测） | `config.parse_date_template`；**空模板 = 未启用**（默认关闭） |
| **A-③** 剪枝走满 +「重置同步点」按钮 | `config.DateLayerPruner`；按钮在 Tab3 |
| **A-④** 本地与 FTP **同一模板** | 同步点 key 里带模板 ⇒ 只有一个 `self._date_pruner`，不可能不一致 |

**核心设计：不解析日期。** 日期目录名是**定宽纯数字**，而定宽数字的**字典序 == 时间序**
⇒ 只比字符串大小。平年 2-29、两位年、时区、`07` vs `7`、非公历 —— **一个都碰不到**
（这正是 `_YEAR_AMBIGUOUS_BASE` 当年解析两位年份踩出来的坑）。
模板只许写 `YYYY`/`MM`/`DD`：**不给 `YY`**（跨世纪时 `"99" > "26"`，失效方向是**漏传**）、
**不夹字面量**、**不自动探测第几层是日期**。

### 7.10.2 唯一的判据陷阱：第 4 格

逐层前缀范围比较有四格，前三格（`>` 整棵保留 / `==` 下探 / `<` 剪掉）都好写；
**第四格「前 k 段不是同步点的前缀 ⇒ 剪枝不适用」是全部判据里唯一能剪掉新数据的一格**：
同步点 `2026/07/31`，走到 `2026/08` 时若拿 `01` 去比同步点第 3 段 `31`，
`"01" < "31"` ⇒ **把 8 月 1 号剪掉**，而它是**新的**。⇒ B2 突变对照专门挖掉这一格来钉它。

### 7.10.3 安全设计（失效方向一律倒向"多扫"）

| 规则 | 为什么 |
|---|---|
| **默认关闭**（空模板） | 不开 = 与改动前逐字节相同 |
| **同步点不存在 / 读不到 ⇒ 全扫** | 缺失一律退回最安全的动作 |
| **每次剪枝都出声**（`[日期分层] 跳过 N 个日期目录`） | 不可见 = 等于没有 |
| **只在"正常跑完"才推进同步点**；停止/出错/崩溃 ⇒ **不动** | 推到一半就跳过的日期**永远回不来** —— 全部规则里最要命的一条 |
| 键里带模板 ⇒ **改源根/模板自动失效** | 白送 |
| 格式校验不过 ⇒ **拒绝启用**（偏严） | "字典序==时间序"要求各层定宽 |
| 剪枝只决定"进不进这个目录"，进去之后 **`_should_skip` 六条原样保留** | 两层是**与**关系，不是替代 |

### 7.10.4 接线与验收

* 四处 `os.walk`（`_stream_transfer` / `_stream_transfer_concurrent` / `_iter_local_files` /
  FTP 上传回滚路径）+ FTP 遍历点，**全部走同一个 `_date_prune_walk`**（`pruner is None` 时一行不做）。
* ⚠️ **`dirs` 必须原地改（`dirs[:] = ...`）**，重新绑定**不生效** —— 只有一处实现
  （`DateLayerPruner.filter_walk_dirs`），D5c 突变对照专门盯它。
* ⚠️ **`on_visit` 回调不能省**：最深的日期层目录往往一个子目录都没有 ⇒ 它绝不会走到 `prune`
  里；只从 `prune` 推同步点会**永远漏掉最深一层**（"每天多扫一天"，不报错、只是慢）。
* **验收 `_checks\_verify_date_layer.py`：A+B+C+D 合计 61 PASS / 0 FAIL**（已进常驻回归）。
  对照是这一套的骨架：**C1 反向对照**（关掉分层 ⇒ 10 个目录全被 LIST）vs **C2 阳性对照**
  （同步点 `2026/07/31` ⇒ 只剩 4 个）；A 组两个突变对照证明"拦住它的是那道守卫"。
* **回归 28/28 PASS**（11.0 分钟）+ **重打包 exe**，exe 侧用**配对阳性对照**验收
  （新包含 `A4/A5` 的签名，改前那包里 **A7/A8 一条都搜不到**）。

### 7.10.5 顺带撞出并修掉的真缺陷（**从阶段二起就是死的按钮**）

写"裁定 B"的验收时 E 组第一跑就红了，红的是**生产代码**：

```
TypeError: not all arguments converted during string formatting
  file_transfer.py:1467  in _purge_state_db
```

**根因**：确认框里两个字符串字面量之间多了一个**逗号** ⇒ 它们是两个列表元素、不会隐式拼接
⇒ `% counts["files"]` 落到了**没有格式符**的那一行上，当场抛异常。
**症状**：点「清空状态库」**什么都不发生**（Tk 回调里的异常只留一行 stderr，双击 exe 的用户看不到）。
**这个按钮从阶段二做出来起就是死的，而全项目没有任何一条测试点过它。**
已修（把 `% counts[...]` 挪到带 `%6d` 的那一行，文案逐字不变）+ **已重打包**。

> **教训（值得单独记）**：`_purge_state_db` 属于"**只在用户点了才跑**"的那一类分支。
> 这种分支的验收价值**不只是它本人的功能** —— 写几条文案断言，顺手就把一扇从没人推过的门推开了。
> 本项目此前讲的"每处改动配对照"说的是**判据**要有判别力；这一条讲的是**覆盖面**：
> **没被任何判据碰过的代码，等于没写过。**

### 7.10.6 两条待拍板 → 均已裁定（2026-09-21）

| # | 事项 | 结论 |
|---|---|---|
| 1 | 「清空状态库」要不要**连带清同步点** | ✅ **裁定 B**：不动行为，只在确认框里**把同步点不会被清掉念给用户听**（且只在模板非空时显示）。理由：A 会把"只删缓存、删了顶多重传"变成"改变后续传输**范围**"，而范围变更正是本阶段所有数据安全事故的同一个形状；C 与"不加独立勾选框"的取向相冲 |
| 2 | Tab3 新增一个区（顶层 4 → 5） | ✅ **接受，保持现状**。实测高度余量 223 → **45 px**，未被裁 |

⚠️ **量出来的事实（留给下一步）**：加控件后 Tab3 余量掉到 **45 px**、设置页仍是最紧的 **32 px**
⇒ **再往这两页加东西之前必须先抬窗口**（或换行），否则就是 C1 那次"每一行都是从日志区身上借的高度"。

---

## 7.11 P1 判重记录的内存预取（**先量后拍 → 达标 → 已落码**，2026-09-21）

**依据**：用户四条裁定（详见 `_checks\_nightly\49_p1_prefetch.md`）。
**它替换的是**：`_should_skip` 的"逐文件查状态库" ⇒ "一趟读进内存 dict 再逐文件查内存"。

### 7.11.1 门槛是**写死的**，而且数据是**先量的**

用户原文：「100 MB 是估的，**必须先量**。落地门槛（写死）：**内存峰值 < 200 MB 且墙钟改善 > 50%**，
两条都满足才落代码，否则记已知边界、不做。」

**实测（20 万行合成库 / 205,000 条路径，本机热缓存，5 轮取中位数）**：

| 项 | a 臂（现状） | c 臂（预取） |
|---|---|---|
| 墙钟 | **17.92 s**（87.4 µs/文件） | **0.97 s**（建表 0.774 + 查询 0.198） |
| 跳过数 | 60,000 | 60,000（**相同**） |
| 判定不同的条数 | — | **0** |
| 内存 | — | dict 常驻 84.83 MB（**445 B/行**） |

**门槛判定**：**进程峰值 186.5 MB < 200 MB PASS**（真实形态：界面 51.2 → +路径表 75.0 →
+dict 166.2 → +`occupied`/`handed_out` 182.5）；**墙钟改善 94.6% PASS**（另两轮 95.1% / 96.5%）
⇒ **达标、落码**。

> **⚠️ 这次最值得记的不是数字，是"数字骗了我三次"**：
> ① **361.9 MB** —— tracemalloc 与进程口径**混在一轮**里量，它给上百万次分配记元数据的开销
> 把进程峰值抬了一倍（同一轮它说 105 MB、进程说 362 MB，**自相矛盾**）；
> ② **269.4 MB** —— 夹具把"本次扫描的量"预建成 205k 的表，真实运行里它是逐文件现算的（**白送 75 MB**）；
> ③ **192.0 MB** —— 各臂都**没起界面**，而门槛问的是"**这个程序**"的内存峰值。
> 三次都不是调参，是**三次发现数在骗人**。另外两处假数：`GetProcessMemoryInfo` 没设 `argtypes`
> ⇒ 调用失败被当成 `NaN` **印了出去**（静默失败）；"每行字节"用了查询那一步的增量 ⇒ 印出 `0 B`。
> ⇒ **通用做法**：判定看**进程**、归因看 tracemalloc，**两个口径不许混在一轮**。

### 7.11.2 落码（3 个生产文件）

| 文件 | 落地 |
|---|---|
| `config.py` | `SKIP_STATE_FIELDS`（六字段，**全项目唯一来源**）+ `SKIP_STATE_IDX`（字段→下标） |
| `state_db.py` | `load_skip_states(src_root)`：`SELECT src_path, <六字段> FROM files WHERE src_root=?` 进 tuple dict；列名**由常量派生**；异常**一律往上抛**（调用方要知道"预取失败了"才能退回） |
| `file_transfer.py` | `_state_getter`（取字段的**唯一入口**，tuple 与 dict 两种形态收成一处）+ `_skip_states_begin` / `_skip_states_release` + `_should_skip` 改从快照取数（**六条闸门一个字未改**）+ 三处接线（建在派发前 / 与 `_date_layer_finish` **同一道终态闸**收 / 重传路径显式清空） |

**三条设计决定**：① 值用 **tuple** 不用 dict（dict-of-dict 每行多约 200 B，那就是"过不过门槛"的差别）；
② **让六条闸门各写两遍是最坏的写法**（两份实现必然漂移，漂移方向是漏判 ⇒ 该跳过的变重传，
而**没有任何判据会红**）⇒ 取字段收成一处；③ **预取失败一律退回逐文件查库**，
不是"当成本源没有记录"（后者会让本次变成全量重传，界面全绿、只是慢）。

### 7.11.3 验收 34/34 PASS（`_checks\_verify_p1_prefetch.py`，已进常驻回归）

五组各守一个方向：**A 字段同源**（含四段合成源码正反对照）/ **B 等价性与跳过率**
（20 万条逐条比、0 处不同；tuple **逐列**对得上）/ **C 安全方向**（预取抛错退回逐文件且出声 /
别的源快照一条不误跳 / 重叠源根只许更严）/ **D 生命周期** / **E 端到端真跑三趟**。

**E 组那条对照趟是关键**：只证明"二趟跳过 5000"说明不了任何事（首趟一个都没传到也会得到同样的数）——
所以 首趟全传 5000 → 二趟全跳过 5000 → **关掉预取的对照趟同样 5000**，两端都钉住。
**A~D 只说"代码里是这么写的"，E 才回答"接上了没有"。**

### 7.11.4 已知边界

见 §6 新增的四行（重叠源根 ⇒ 多传一次、`files` 无 `src_root` 索引 ⇒ 全表扫、
**门槛余量只有 13.5 MB**、重传路径不预取）。另两条裁定一并落地：
**B-③ `_read_conn_alive` 降频不做**、**`FLOOR_RATIO_MAX` 保留两条**（见「仍未裁定」7/8）。

---

## 8. 项目状态（2026-09-18：**上午收工，同一天重新开工**）

> **⚠️ 本节的"已收工"状态已被同一天的重新立项推翻。**
> 下面 §8.1 的 #15 快照**依然有效**（它记录的就是那一刻的真实状态），
> 但它**不再描述当前代码**。
>
> 一句话：**项目的解耦重构四刀已全部完成**（`config` → `ui_dialogs` → `ftp_client` → `state_db`），
> 生产代码从 1 个文件 4922 行变成 **5 个文件 5115 行**，依赖方向是一条无环的链：
> `file_transfer → {ftp_client, state_db, ui_dialogs} → config`。
>
> **当前状态**看 **§8.1 的最后一张表（功能 A+B+C1+C2 验收轮）**；
> 每一刀的执行记录见 §7.4.4 / §7.4.8 / §7.4.9 / **§7.4.10**。
>
> **✅ 功能阶段 A + B + C1 + C2 已全部落盘并验收通过**（2026-09-19）。
> 窗口尺寸缺陷已按裁定修为 **880x620**（§7.5.2）；功能A 冒烟 17/17（§7.5）；
> 功能B 验收 51/51 + 冒烟 17/17（**§7.6**）；
> **功能C1（界面换肤 / cosmo）已落盘**，验收 39/39 + **打包后 exe 完整传 100 文件 17/17**
> （**§7.7**）；
> **功能C2（对话框按钮主次层次）已落盘**，验收 **22/22** + 改前/改后对照截图（**§7.8**）；
> 窗口因此两次加高：**880x640 → 880x660**（裁定「选 B，抬到 660」，**上限 640 → 680**，
> 余量 **1px → 21px**，见 **§7.7.9**）；
> 全量回归 **18/18 PASS**（**11.6 分钟**，产物污染 PASS，**88 个产物**）。
>
> **🔄 D（多选源）正在落地中** —— 三个必答问题在
> `_checks\_nightly\06_prep_D.md` §五，**第 2 问直接决定要不要撞硬约束 7（改 schema）**。
> 用户已裁定 **D-a（多个目录）** 与 **「每个源一个任务」**，并**裁定 D-1 方案**（见 §7.9.6）。
> 只读探针的结论：**会静默漏传**（同名 + 同大小 + 同 mtime 的两个源，
> 任务 2 报「复制 0 个，跳过 1 个」而界面说「传输完成」），
> 机制落在 `files` 表的**单列主键**上（`tasks` 表是好的）—— 见 **§7.9**。
>
> **落地进度（7 步）**：步 1 ✅（`config.py` schema，§7.9.7 一）／步 2+3 ✅（合并落地，
> §7.9.7）／步 4 ✅（跨源覆盖审计，**§7.9.8**）／步 5 ✅（UI：源路径区 `Listbox` +
> `－` + 菜单「手工添加…」；串行驱动器；窗口 **690**，**§7.10**）／
> **步 6 ✅**（裁定① 日志方案 B + 裁定② 滚动条 + **重打包 exe**，**§7.11**）／
> **步 7 ✅**（**只有文档**：`README_FINAL.md` + 本文件，零生产改动故不重打，
> 见 `_checks\_nightly\17_step7_docs.md`）。
> **收尾（裁定③ 方案 C + mtime 前置判断）✅** —— 见 **§7.12** 与
> `_checks\_nightly\18_d1_close.md`。
> **✅ D-1 全部收口，功能 C/D 迭代到此结束。**
>
> 最近一次全量回归：**18/18 PASS + 产物污染 PASS**（**11.5 分钟**，
> `TIME_WAIT` 峰值 5873；同一冻结态共跑两轮，第一轮 10.6 分钟 / 峰值 5817）。
> 本阶段三个专项验收（**都不入常驻回归**，同 A/B/C1/C2 的规矩）：
> 多源验收 `_verify_feature_e.py` **71/71 PASS**、
> 跨源覆盖 `_verify_feature_d.py` **37/37 PASS**、
> 打包验收 `_verify_exe_d1.py` **17/17 PASS**，
> 另有突变探针 `_probe_d_flood_mutation.py` **5/5 PASS**。
>
> ✅ **exe 已与代码同步**（**20,779,330 字节，SHA256 `001CF14C…`**，2026-09-19 16:48 打包）。
> 步 5 + 步 6 + 收尾**三次**改动一起进的包 —— A4 实测 **11/11 签名全中**。
> 旧包存档：`文件传输工具_20260919_多源前.exe`（多源改造前）、
> `文件传输工具_20260919_步6.exe`（收尾前）。
>
> **✅ 已收口（原「⏸ 待裁定一件」）**：`_audit_overwrite` 的跨源日志在多源批量重跑时
> **逐文件一条**会占满日志区 —— 用户裁定 **方案 C**（前 50 条逐条 + 之后聚合），
> 已落地并**实测**：2000 次覆盖下日志只 **55 行**（改前 1000 行顶格、**1042 行被顶掉**）。
> 详见 **§7.12 一/三**。
>
> **❌ 一处做不到（已实测证伪，不是没做）**：裁定② 的验收项「1~3 个源时滚动条显示为灰色
> （不可拖）」—— **Tk 的两种 `Scrollbar` 都没有 `state` 选项**，`configure(state=...)`
> 直接抛 `TclError`。行为上等价（3 个源时 `yview` 恒为 `(0,1)`，拖了不动），
> 只差一个视觉提示。已按裁定**不做**，并记进 **§6 已知边界**与 **§7.11 四**。
>
> **⚙️ 回归前置判断已改成"看 mtime"**（用户裁定：基于事实，不基于意图）：
> 跑之前先 `python check_regression_mtime.py`，退出码 0 = 可跳过、非 0 = 必须跑。
> 见 **§7.12 四** 与 `_checks\README.md`。
>
> 日常使用看 `README_FINAL.md`。

### 8.1 定版快照

#### #15 —— 收工那一刻（**历史**，定版 exe 的来源）

| 项 | 值 |
|---|---|
| **收工日期** | **2026-09-18** |
| **生产代码** | `file_transfer.py` **4462 行**（有效 4087）+ `config.py` **545 行**（有效 466） |
| **最后一个全绿回归** | **#15** —— **15/15 PASS**，11.1 分钟，`TIME_WAIT` **5925**（上限 16384） |
| **产物污染检查** | **PASS** —— 项目根零残渣，本轮 6 个产物全在 `_checks\_artifacts\` |
| **定版 exe** | `文件传输工具.exe`，13,040,336 字节，2026-09-18 打包 + **启动验证通过** |
| **回滚开关** | 见 §4，**全部默认关闭**（关着 = 新行为生效） |
| **第一刀基线** | `file_transfer.py.bak_before_config_split`（263.9 KB，抽 `config` 之前） |

**定版 = 回归 #15 跑过的那一份。**

#### 第二刀验收轮 —— 抽 `ui_dialogs` 之后（**历史**）

| 项 | 值 |
|---|---|
| **日期** | **2026-09-18** |
| **生产代码** | `file_transfer.py` **4119 行**（有效 3775）+ `config.py` **590 行**（有效 506）+ `ui_dialogs.py` **363 行**（有效 326） |
| **最后一次全绿回归** | **17/17 PASS**，10.0 分钟，`TIME_WAIT` **5850**（上限 16384）—— **轮次编号未记**，见 §7.4.8 的说明 |
| **产物污染检查** | **PASS** —— 项目根零残渣，本轮 7 个产物全在 `_checks\_artifacts\` |
| **回归条目 15 → 17** | 新增 `_shadow_audit.py`（作用域遮蔽）、`ui_dialogs.py` 的 `py_compile` |
| **定版 exe** | 那份 exe（13,042,278 字节，SHA256 `33BB3D59…`）**已被第三刀取代**，现存档于 `旧版备份\文件传输工具_20260918_第三刀前.exe` |
| **第二刀基线** | `file_transfer.py.bak_before_ui_dialogs_split`（4462 行，抽 `ui_dialogs` 之前） |

> **#15 与第二刀那两张表不是"错的"，是"当时对的"。** 都留着 —— 把历史改掉，
> 半年后就没人说得清"那个 exe 到底是哪份代码打的"。

#### 第三刀验收轮 —— 抽 `ftp_client` 之后（**历史**）

| 项 | 值 |
|---|---|
| **日期** | **2026-09-18 夜**（夜间自主执行模式第 1 步） |
| **生产代码** | `file_transfer.py` **3287 行**（有效 2263）+ `config.py` **589 行**（有效 320）+ `ui_dialogs.py` **362 行**（有效 321）+ **`ftp_client.py` 858 行**（有效 665） |
| **最后一次全绿回归** | **18/18 PASS**，9.8 分钟，`TIME_WAIT` **5959**（上限 16384）—— **轮次编号未记**，理由同第二刀 |
| **产物污染检查** | **PASS** —— 项目根零残渣，本轮 8 个产物全在 `_checks\_artifacts\` |
| **回归条目 17 → 18** | 新增 `ftp_client.py` 的 `py_compile`（裁定 ④ 的直接后果；`DEFAULT_TARGETS` 的扩充**不改条目数**，它改的是覆盖范围） |
| **定版 exe** | 那份 exe（13,043,122 字节，SHA256 `1F431F48…`）**已被第四刀取代**，现存档于 `旧版备份\文件传输工具_20260918_第四刀前.exe` |
| **第三刀基线** | `file_transfer.py.bak_before_ftp_client_split`（4119 行，抽 `ftp_client` 之前） |

> **口径说明**：本表用 `splitlines()`。§7.4.8 那张表的 `config.py` / `ui_dialogs.py` 用的是
> `split("\n")`（末尾换行多算一行，590/363），两者差 1，**是口径差不是内容差** ——
> 这两个文件从第二刀之后**一个字节都没改过**。
> 凡是与行号算术有关的（锚点、迁移脚本、`_verify_split`）一律用 `splitlines()`。

#### 第四刀验收轮 —— 抽 `state_db` 之后（**历史**）

| 项 | 值 |
|---|---|
| **日期** | **2026-09-18 夜**（夜间自主执行模式第 2 步） |
| **生产代码** | `file_transfer.py` **2815 行**（有效 1946）+ `config.py` **589 行**（有效 320）+ `ui_dialogs.py` **362 行**（有效 321）+ `ftp_client.py` **858 行**（有效 665）+ **`state_db.py` 491 行**（有效 339） |
| **最后一次全绿回归** | **19/19 PASS**，**10.0 分钟**，`TIME_WAIT` **5876**（上限 16384）—— **轮次编号未记**，理由同第二刀 |
| **产物污染检查** | **PASS** —— 项目根零残渣，本轮 7 个产物全在 `_checks\_artifacts\` |
| **回归条目 18 → 19** | 新增 `state_db.py` 的 `py_compile`；两个 `check_stage1_*` 的 `DEFAULT_TARGETS` 也各加了它（**不改条目数**，改的是覆盖范围，实测贡献 0） |
| **定版 exe** | `文件传输工具.exe`，**13,044,438 字节**，SHA256 `A574A7B0…`，2026-09-18 打包 + **启动验证通过**（窗口 `文件传输工具 v2.4`） |
| **第四刀基线** | `file_transfer.py.bak_before_state_db_split`（3287 行，抽 `state_db` 之前） |
| **⚠️ 当前阻塞** | **功能阶段无法直接开工** —— `_verify_split.py` 会拦住任何往 `FileTransferApp` 里加方法的改动。见 §7.4.10 末节与 `_checks\_nightly\STOP.md`（**等裁定**） |

> **"有效行数"口径**：`l.strip() and not l.lstrip().startswith('#')`。
> 用 3287 行的第三刀产物验证过：该口径给出 **2263**，与 §8.1 第三刀表里记的完全一致。

#### 功能 A + B + C1 验收轮 —— 四刀之后做完 A/B/C1（**历史**）

| 项 | 值 |
|---|---|
| **日期** | **2026-09-19** |
| **生产代码** | `file_transfer.py` **2712 行**（有效 1997）+ `config.py` **486 行**（有效 290）+ `ui_dialogs.py` **345 行**（有效 307）+ `ftp_client.py` **706 行**（有效 588）+ `state_db.py` **406 行**（有效 299） |
| **最后一次全绿回归** | **18/18 PASS**，**11.0 分钟**，`TIME_WAIT` **5827**（上限 16384） |
| **产物污染检查** | **PASS** —— 项目根零残渣，本轮 **96 个产物**全在 `_checks\_artifacts\` |
| **回归条目** | 仍是 **18** —— A/B/C1 都是**功能阶段**，验收脚本（`_verify_feature_*` / `_verify_exe_c1`）**不入常驻回归** |
| **⚠️ 回归曾红一次** | 18 个套件**全绿**，但"产物污染"红 —— 项目根多了 `__pycache__`，**是我手敲 `python -m py_compile` 造的**（`run_all.py` 里专门有注释警告这一下）。删掉重跑即绿。见 §7.7.11 |
| **定版 exe** | `文件传输工具.exe`，**20,770,102 字节**，2026-09-19 08:54 打包，**启动 + 完整传 100 文件验证通过**。→ **已被 C2 取代**，现存档于 `旧版备份\文件传输工具_20260919_功能C2前.exe`（SHA256 `DC980B37…`） |
| **旧版存档** | `旧版备份\文件传输工具_20260919_功能C1前.exe`（13,059,226 字节）—— 见 §7.7.7 |
| **⏸ 当时阻塞** | **功能C2 / 功能D 等裁定** —— 见 §7.7.9 与 `_checks\_nightly\06_prep_D.md` §五（**C2 当时已裁定并落盘，见 §7.8**） |

> **A + B + C1 三次改动叠加后的净效果**：窗口 **880x620 → 880x640**（功能A 修尺寸缺陷
> 680x520 → 880x620，C1 换肤又把 `main` 需求高从 603 抬到 639 → 再加高到 640），
> 余量 **17px → 1px**。三次都撞在同一个盒子上 —— 见 T4 / §7.5.2 / §7.7.3。

> **⚠️ 这张表有两行是记错的（2026-09-19 复核时发现，原文逐字保留）**
> 本表写的 `ftp_client.py 706 行（有效 588）` 与 `state_db.py 406 行（有效 299）`
> **对不上任何一种口径** —— 本文件自己声明的 `splitlines()`（**858 / 491**）、非空（775 / 446）、
> 非空非注释（**665 / 339**），以及 PowerShell 的 `Measure-Object -Line`（642 / 367）
> **都复现不出 706 / 406**；项目树里也没有行数对得上的存档副本。
> 而这两个文件自第四刀起**一个字节都没改过**（mtime **2026-09-18 22:58 / 23:15**，
> 早于整个 09-19 功能阶段），第四刀表记的 **858/665、491/339**
> 用本文件声明的口径**可以逐位复现**。
> → 判定为**记录错误，不是内容变化**。**不改动原表** —— 洗掉历史比留着错数更糟；
> 以**下面那张新表**的数为准（新表把口径写成了可复现的一条命令）。

#### 功能 A + B + C1 + C2 验收轮 —— **历史**（D-1 步 1-5 已在其后落地，见 §7.9.7～§7.10）

| 项 | 值 |
|---|---|
| **日期** | **2026-09-19** |
| **生产代码** | `file_transfer.py` **3548 行**（有效 2270）+ `config.py` **700 行**（有效 347）+ `ui_dialogs.py` **396 行**（有效 329）+ `ftp_client.py` **858 行**（有效 665）+ `state_db.py` **491 行**（有效 339） |
| **最后一次全绿回归** | **18/18 PASS**，**11.6 分钟**，`TIME_WAIT` **5848**（上限 16384） |
| **产物污染检查** | **PASS** —— 项目根零残渣，本轮 **88 个产物**全在 `_checks\_artifacts\` |
| **回归条目** | 仍是 **18** —— C2 同属**功能阶段**，`_verify_feature_c2.py`（22 条）与 `_verify_exe_c2.py`（14 条）**都不入常驻回归** |
| **定版 exe** | `文件传输工具.exe`，**20,770,038 字节**，SHA256 `15BC0B76…`，2026-09-19 10:01 打包，**启动验证 + 包内源码核对通过**（14/14，见 §7.8.8） |
| **旧版存档** | `旧版备份\文件传输工具_20260919_功能C2前.exe`（**20,770,102 字节**，SHA256 `DC980B37…`） |
| **当时阻塞** | **只剩 D（多选源）** —— 只读探针**已跑完并复现静默漏传**（§7.9）；三个必答问题见 `_checks\_nightly\06_prep_D.md` §五。**该阻塞已解除**：D-1 方案已裁定并落地到步 5（**§7.9.6～§7.10**），剩步 6（重打包）/ 步 7（文档） |

> **口径（可复现）**：`行数 = len(io.open(f, encoding='utf-8').read().splitlines())`；
> `有效 = sum(1 for l in ls if l.strip() and not l.lstrip().startswith('#'))`。
> `ftp_client.py` / `state_db.py` 两行与第四刀表**逐位相同**（那两个文件本阶段未改，mtime 可查）
> —— 上一张表那两行是记错的，见该表脚注。

> **A + B + C1 + C2 叠加后的净效果**：窗口 **680x520 → 880x660**。
> 高度这一路是 **520 → 620 →（C1 换肤把需求高从 603 抬到 639）→ 640 →（裁定选 B）→ 660**，
> 余量走的是 **17 → 1 → 21px** —— 中间那次**掉到 1px** 才是要抬到 660 的原因，
> **不是**"抬着玩"（**上限同时从 640 抬到 680**，见 §7.7.9）。
> 四次都撞在同一个盒子上 —— 见 T4 / §7.5.2 / §7.7.3。

### 8.2 第二刀：**先裁定"不做"，同一天又被重启**（2026-09-18）

> **⚠️ 本节的"不做"裁定已被同一天的重新立项推翻。**
> 下面的原文**逐字保留** —— 因为**它列的 3 条反对意见，到今天一条都没有消失**。
> 重启是**带着这些顾虑**做的决定，不是"那些顾虑不成立"。
>
> 两点必须说清楚：
>
> 1. 重启后的"第二刀"**不是**本节说的 `transfer_core`，而是用户新立的 7 步计划的
>    第一步 —— 抽 `ui_dialogs`。**`transfer_core` 至今没动。**
>    新计划的完整列表见 §7.4 的「计划变更」。
> 2. 重启**并非纯代码整洁**：抽 `ui_dialogs` 的过程中挖出一个 **P0 bug**
>    （FTP 设置从来没有保存成功过，见 **§7.4.7**）——
>    这条正好反驳了本节理由 1「没有任何功能收益」。
>    但要注意顺序：**是先发现 bug 才证明了重启有价值，不是预见到有 bug 才重启的。**
>
> 执行记录见 **§7.4.8**。
>
> ---
>
> 以下为**原裁定原文**（2026-09-18，针对 `transfer_core`）：

原计划按 §7.4 的剥离顺序继续抽 `transfer_core`。**裁定：不做，项目收工。**

理由（按分量排序）：

1. **功能完整、回归全绿** —— 第二刀纯属代码整洁，**没有任何功能收益**。
2. **风险与收益不成比例** —— `transfer_core` 是核心传输逻辑，**拆错一处就可能丢数据**；
   而收益只是"文件变短"。
3. **维护者是使用者本人，不是程序员** —— 将来真出问题，多一层模块结构只会让排查更难。
   而现在的规模（4462 + 545 行）**AI 一次就能读全** —— 这正是当初拆分的动机，
   该动机在当前规模下**已不成立**。

**连带取消的两个待办**：

| 待办 | 状态 | 为什么 |
|---|---|---|
| 开关阳性对照元测试（17 个开关逐个造阳性对照） | **取消** | 收益是"更强的测试"，与收工目标不符 |
| `inject_attr`（把 34 处类属性替换收进统一入口） | **取消** | 类属性裸替换**会响亮报错**（`AttributeError`），不像模块级那样静默失效，风险可接受 |

### 8.3 将来若要重启：从哪开始

**入口在 §7.4 的「下一刀」**（那里留着完整说明）。开工前照做三件事：

1. 存锚点清单（`_check_anchor_shift.py` 的 `ANCHORS` 直接追加）；
2. 确认 `_verify_split.py` 的基线**换成本刀之后的状态** —— 每刀留自己的 `.bak`，
   基线不能一直是第一刀前那份；
3. 先跑一次全量回归拿到**开工前的绿**，否则分不清"本来就红"和"被我改红了"。

**两条别忘的经验**（§7.4.5 / §7.4.6 的浓缩）：

* 剥离的第一原则是**保持 AST 等价**，不是"跑通测试" —— 测试绿可能是**静默失效**
  （`from X import CONST` 把值抄了一份，改原处它不动）。
* **守护的漏洞比它要守的 bug 更严重**（R3/R4 那次）；而且**新加守护的第一次运行，
  抓到的往往是自己**（回归 #14 就是 —— R1 和产物污染检查各抓了写它们的人一次）。

**一条已经踩过的坑，别踩第二次**：`mod.time = 假time` 这类**模块级注入**在拆分后会
够不着搬走的那一半 —— 第一刀之后 `config.py` 也 `import time`，搬过去的 12 个纯函数里
有 3 个在用（`_parse_mlsd_mtime` / `_parse_list_mtime` / `_mk_epoch`）。
**替换 `mod.time` 够不着它们，替换 `config.time` 也够不着主模块。** 今天没有用例需要跨两边
统一改时间（2c 的 mtime 用例走显式传 `now` 参数），所以留着没动；**将来每搬走一个用到
模块级 `import` 的函数，都要问一遍"这个入口现在有几个副本"**。详见 §7.4.5「已知边界」。

### 8.4 这份文档之外还有什么

| 想知道 | 看 |
|---|---|
| 怎么用、怎么打包、出问题怎么办 | `README_FINAL.md`（**写给使用者，不需要懂编程**） |
| 测试怎么跑、怎么加、有什么规矩 | `_checks\README.md`（**写给开发者 / AI**） |
| 历次红的原因与修法（含早期三次） | `_checks\_regression_history.md` |
| 每一步为什么这么设计 | 本文档 §3、§7.4 |

> **注意**：项目根目录**没有** `README.md` —— 开发者那份在 `_checks\README.md`，
> 使用者的那份是 `README_FINAL.md`。别去找不存在的文件。

---

## 9. 协作约定（这个项目怎么干）

* **边界**：只改 `file_transfer.py` 的 bug，不做设计/范围变更 —— **除用户明确立项的阶段**（阶段 3、4 就是立项的，其范围内可自由设计）。
* **必须停下先问**：要改已确认的设计 / 改表结构 / 换终态投递时序；要引第三方依赖；要改 UI 布局（新增·删除·改名控件）；要改 `FTPHelper`·`FTPSettingsDialog`·`FTPBrowserDialog`；测试连续失败 3 轮以上且根因不明；阶段 1 代码的逻辑错误且修法超过 10 行；验收结果与预期差异明显（需要判断"测试写错"还是"代码错"）；任何设计层面拿不准的事。
* **权限**：可读写 `D:\AI\projects\transfer\`（含 `_checks\`）；可在 `D:\dcm_test\` 生成/删除测试数据；可运行 Python/PowerShell。
* **输出风格**：中文；简洁；给关键结论 + 差异摘要，不要大段代码倾倒。
* **每阶段完成后停下给简报**（含自主决策清单 + 待用户判断项）。
