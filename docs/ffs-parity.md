# transfer ↔ FreeFileSync 功能对等清单

> 范围（用户 2026-12-27 确认）：**Windows 本地/UNC + FTP/FTPS/SFTP 文件同步功能对齐**；
> Tk/Web 两套界面功能一致、Web 默认优先；**实时同步不做**；不包含云盘、MTP、macOS/Linux。
> 本清单按 [FreeFileSync 用户手册](https://freefilesync.org/manual.php) 的功能项建立；
> 状态只认代码和可重复验证的结果，不把“设计里想做”写成“已有”。

| 模块 | FFS 功能 | 当前状态 | 证据 / 缺口 |
|---|---|---|---|
| 同步变体 | Two way（双向，基于基线） | **已有** | `two-way`；冲突人工处理；本地/FTP/SFTP 测试 |
| 同步变体 | Mirror | **已有** | `mirror`；删除受 `allow_delete` 门控；右端空目录删除已有 |
| 同步变体 | Update | **已有** | `update`；源删备份留；备份删不补回 |
| 同步变体 | Custom rules（按对比分类） | **已有** | 5 桶分类 × 6 动作；Tk/Web 规则对话框 |
| 同步变体 | Custom rules（按数据库检测到的 create/update/delete） | **部分→按变化检测已有（复用 5 桶）** | job `custom_use_changes`（默认 false）+ 自定义模式；按基线判定左右 created/updated/deleted：更新映射 left/right_newer、两端都变→conflict、删除合并到 left/right_only；已有 5 桶动作规则继续使用。本地原生计划与 Python 计划写入；非原生本地流式兜底未接入；不能把“新建 vs 删除”拆成独立规则 |
| 同步变体 | Backup（项目预设） | **已有，超出 FFS** | 保留右端较新文件并另存日期副本 |
| 对比 | 时间 + 大小 | **已有** | `time_size` |
| 对比 | 文件内容 | **已有** | `content`；本地/FTP/SFTP 哈希；原生大路径按需哈希 |
| 对比 | 仅大小 | **已有** | `size` |
| 对比 | Detect moved files（file ID） | **已有（opt-in `detect_moves`）** | 勾选后本次同步结束会为本地非 UNC 的相同基线行补 l/r file ID（需下次对比生效），file ID 优先匹配并支持改名同时改内容；只对本地稳定 file ID 有效，FTP/SFTP/UNC 走内容哈希回退；补 ID 需逐文件 stat，默认关闭 |
| 对比 | Symbolic link：Follow / As link | **部分→Follow/As link 已有（本地）** | follow：跟随目标、Python 扫描写原生二进制、目录 file ID 防循环；as_link：链接对象作为 precision=link 条目，junction 用 mklink /J、其他 os.symlink；已实测 as_link 新建、覆盖 junction、镜像删除 junction、双向冲突保留两份。默认 skip 仍 C++。本机无文件 symlink 权限，仅实测 junction；as_link 的日期副本未覆盖 |
| 过滤 | include / exclude 通配符、大小、年龄、每目录对 local filter | **部分→local filter/FFS 语法已有** | 全局扩展名/include/exclude/大小/年龄；每目录对 `include_patterns`/`exclude_patterns` 与全局 AND；FFS `|` 分隔、前导 `/`、`:` 仅文件、结尾 `/` 目录匹配、`?*`、file-only include 不建空目录、exclude 目录跳过 dirs_to_create、显式 include 目录模式限定空目录范围。仍不完全等价：未带 `:`/`/` 的宽通配符对目录的隐含语义、扩展名过滤与 FFS file_filter 历史语义 |
| 版本 | 删除/覆盖旧版进版本目录 | **已有** | `.transfer_versions/<时间戳>/<相对路径>` |
| 版本 | Time stamp [Folder] | **已有（默认，固定布局）** | `.transfer_versions/<运行时间戳>/<相对路径>` |
| 版本 | Replace | **已有** | `.transfer_versions/<相对路径>`，同路径覆盖旧版本；重复时 `-1`/`-2` |
| 版本 | Time stamp [File] | **已有** | `.transfer_versions/<相对目录>/<原名> <stamp>.<扩展名>`；Tk/Web 均可选 |
| 版本 | 自定义版本目录与宏（`%date%` 等） | **部分→日期宏/嵌套相对目录已有** | job `version_dir` 可选相对路径（默认 `.transfer_versions`，Tk/Web 可填）；支持 FFS 日期/时间宏；顶层目录会被扫描跳过（Revisions/2026 可用）；不支持绝对路径/环境变量宏/盘符，版本根仍是每端各一份 |
| 版本 | 保留策略 | **部分→按天/份数/MinCount 已有** | time_folder/time_file 按原始相对路径分组；`version_keep_days` 过期清理 + `version_keep_min`（MaxAge>0 时至少留 N 份）+ `version_keep_max`（最多留 N 份），与 FFS MinCount/MaxCount 语义一致；time_folder 清空后删空目录；replace 不清理。无版本总大小策略 |
| 校验 | VerifyCopiedFiles（复制后二进制比较） | **已有** | job `verify_copied_files`（默认 false）；标准复制/覆盖、日期副本、保留两份均做 SHA-256 比对；不一致记失败且不写基线/基线更新。日期副本的“内容相同跳过”分支不重复校验（未复制） |
| 删除 | 默认不删 + 显式开启 + 二次确认 | **已有** | `allow_delete` 默认 false；删除前版本化 |
| 删除 | Recycle bin / 永久删除 | **已有（新增 delete_mode）** | 默认版本目录；可选 Windows 回收站（仅本地固定/可移动盘，SHFileOperation FOF_ALLOWUNDO）或永久删除；UNC/FTP/SFTP 选回收站回退版本目录。永久删除不可恢复，已在界面提示 |
| 冲突 | 左→右 / 右→左 / 保留两份 / 跳过 | **已有** | `PlanItem.choice`、保留两份副本命名；Tk/Web 可操作 |
| 路径 | 环境变量、日期/时间、特殊文件夹宏 | **已有（本地端点）** | `%TEMP%` 等环境变量、`%Date%/%Time%/%TimeStamp%/%Year%...`、`%csidl_Desktop%` 等；配置保留宏原文，对比/执行时展开 |
| 路径 | 卷标 / 卷 GUID 代替盘符 | **部分** | `[卷标]\目录` 已按 `GetVolumeInformationW` 找盘符；`\\?\Volume{GUID}\...` 由 Windows 处理，未做专门 UI/测试 |
| 路径 | 超过 260 字符的长路径 | **已有（可选 job `long_paths`）** | Tk/Web 可勾选「使用扩展长路径（\\?\，支持超过 260 字符路径）」；LocalEndpoint.enable_long_path 对本地盘加 `\\?\`、UNC 加 `\\?\UNC\`；扫描/原生复制/Python 计划均走扩展路径。实测 272 字符相对路径/305 字符全路径同步 copied=1、内容 LONG-OPTION。默认关闭；仅 Windows 本地/UNC，FTP/SFTP 路径长度由服务器协议决定 |
| 文件系统 | 复制权限/ACL、属性、时间戳、ADS、符号链接 | **部分→ACL 可选；ADS 实测保留** | `CopyFileExW` 复制数据/basic 时间属性/ADS；实测源文件 `secret` ADS=ADS-VALUE 复制后目标仍可读。新增 job `copy_permissions`（默认 false，Tk/Web 可勾选）：本地复制后用 `GetNamedSecurityInfoW`/`SetNamedSecurityInfoW` 复制 DACL，实测源加 Everyone:R 后目标也有 Everyone:(R)；该选项下本地复制禁用原生批量走 Python。不复制 owner/SACL/审计，FTP/SFTP 无 ACL；符号链接策略已有 |
| 锁定文件 | Volume Shadow Copy（VSS） | **部分→本地源文件复制/内容对比已有** | job `vss`（默认 false，Tk/Web 可勾选）：execute 阶段用管理员 Win32_ShadowCopy 为本地端点卷建 ClientAccessible 影子副本，复制/校验读 `read_path` 影子，写目标仍走原目录；结束/异常 vssadmin 删除。真实管理员会话实测：独占锁 a.dcm 时 vss=True 复制成功、内容 VSS-CONTENT；content 对比对锁住源文件走 lazy 临时影子哈希成功；打包 exe v2.7.76 --run-sync-file 同样 copied=1/VSS-EXE-OK；D: 临时影子清理为 0。限制：vss=True 时本地计划改用 Python 路径（原生 C++ merge_plan 哈希不能走影子，性能低于原生）；UNC 不建影子；仅本地盘 |
| 性能 | 每设备并行复制、并行扫描 | **已有** | 自动探测 worker；本地/UNC 并行扫描/排序；回环 SMB 实测 |
| 性能 | RunWithBackgroundPriority（后台低优先级） | **已有（任务选项）** | job `background_priority` 默认 false；勾选后 `build_plan`/`execute` 期间把当前进程设为 BELOW_NORMAL_PRIORITY_CLASS，finally 恢复原优先级；Tk/Web 可勾选 |
| 性能/并发 | LockDirectoriesDuringSync（目录锁） | **已有（任务选项）** | job `lock_directories` 默认 false；对本地/UNC 根用 Windows `msvcrt.locking` 锁 `.__transfer_tmp__lock`，第二个持有者抛“目录正在被另一个同步使用”，结束/进程退出自动释放；FTP/SFTP 不加锁 |
| 性能 | SFTP 多连接/压缩 | **部分→压缩已有** | 每个 worker 线程持有独立 SSH/SFTP 连接（thread-local，`_conns` 记录）；配置新增 `compress`，paramiko `connect(compress=True)`；Tk/Web 配置可勾选。多通道/SFTP 专门调优与真实服务器吞吐未验证 |
| 依赖 | SFTP | **已有，真实 paramiko SFTP 临时服务器验收** | 本机用 `sftpserver`（临时放在 D:\AI\99-temp，不进正式依赖）+ paramiko 起真实 SSH/SFTP 服务器：本地→SFTP 上传（a.dcm=REAL-SFTP-OK）、SFTP→本地下载（two-way copy_r2l，2 文件）、内容比较/扫描均通过；压缩选项开启；真实医院服务器/网络仍建议现场确认 |
| 依赖 | FTP/FTPS | **已有，真实 FTPS 临时服务器验收** | 明文本机 pyftpdlib；另在 99-temp 临时装 pyOpenSSL，起 TLS_FTPHandler（控制/数据通道均强制 TLS、自签证书），profile tls_mode=explicit/allow_selfsigned=True：上传 a.dcm=REAL-FTPS-OK、two-way 下载 b.dcm=FTPS-DOWN 成功；真实服务器仍需现场确认 |
| 依赖 | FTP/SFTP 连接测试 | **已有** | Tk 配置对话框「测试 FTP」「测试 SFTP」；Web 表单同两按钮，后端 `/api/ftp/test`、`/api/sftp/test`；SFTP 测试会连接+列 remote_dir，压缩选项传递 |
| 自动化 | 命名同步任务 | **已有** | Tk/Web 新建/另存/删除/切换 |
| 自动化 | 无头 CLI | **部分→JSON 已有** | `--run-sync <任务名>`、退出码 0/1/2/3/4、日志、末尾一行 JSON（ok/status/job/exit_code/duration_s/计数/字节）；无 FFS 的 `.ffs_batch` 配置体系 |
| 自动化 | `.ffs_batch` / `.ffs_gui` 配置、`-dirpair`、多配置合并、替代 GlobalSettings | **部分→FFS XML 导入/导出（CLI+界面）与 JSON 任务文件已有** | `--run-sync-file`、`--export-sync`、Tk/Web 任务管理导入/导出按钮；远程 ftp/sftp URL（user/pass、ssl、zlib、pass64、keyfile/agent、timeout）→ job profiles。每对 `<Compare Variant>` 与 `<Synchronize>`（Differences/Changes 方向、DeletionPolicy、VersioningFolder、MaxAge/MaxCount/MinCount）可导入/导出；计划/执行用 pair 覆盖；有 pair 覆盖时禁用原生批量（Python 路径）。FFS `ftp|ssl` 导入时 allow_selfsigned=True（FFS 源码禁用证书校验）；仍不支持 `-dirpair`/多配置合并、chan；导出总是 Differences、backup 日期副本无法表达 |
| 自动化 | 定时同步 | **部分→软件内表单已有** | 同步页「定时同步…」直接打开定时表单（每天/每周/每 N 小时/单次、时间、启停），保存即注册 Windows 计划任务；后台复用系统计划任务保证关闭窗口仍可跑。真实到点触发与最终验收未完成 |
| 自动化 | 实时同步 / RealTimeSync / 服务 | **不做（用户排除）** | 当前虽有实时监控代码，但本轮目标不含 |
| 自动化 | 托盘通知/自动关闭/批处理错误策略 | **部分→Cancel/继续已有** | job `cancel_on_error` 默认 false（忽略继续）/true（首个错误后停止）；无头任务不弹窗、无需 auto-close；仍无 FFS .ffs_batch 文件交互/托盘选项 |
| 界面 | 对比计划、分类、动作、冲突选择、规则、过滤、日志 | **已有（两档）** | Tk/Web 均有；Web 首屏 5000 行，Tk 3000 行避免卡顿 |
| 界面 | 拖入文件夹、右键排除、外部程序/宏上下文菜单、缩略图 | **已有（部分）** | Tk：tkinterdnd2 可选根（缺失自动降级）；源列表、目录对左右路径、同步目录对卡片支持拖入文件夹；同步计划右键排除/复制路径/打开文件夹/默认程序/外部命令；计划选中项显示缩略图。Web：源列表、目录对卡片/左右路径支持拖入 file URI/路径文本；计划行右键菜单同样动作；本地图片行内缩略图。外部命令支持 `%file% %dir% %name% %rel% %side% %pair%` 宏。限制：Web 浏览器拿不到文件夹完整路径时只能拖路径文本；缩略图/外部动作仅本地端点；Tk 缩略图为选中项预览而非每行图 |
| 界面 | 批处理配置 / 多任务管理 | **部分** | 有命名任务列表；不是 FFS 的 .ffs_batch 体系 |
| 恢复 | 停止后继续、运行日志自动清理、版本中的旧版 | **已有** | v2.7.38+；停止保留计划，已完成项不重做；日志 14 天/80 个/20MB |
| 原有功能 | 文件传输页（本地/FTP/FTPS/续传/失败重试/定时任务） | **本地+FTP+FTPS+本地断点续传+失败重跑/重传按钮 e2e 已过** | 2026-12-27 临时数据目录 + 无头 `--run-task`：本地复制、明文 FTP 下载、强制 TLS FTPS 下载（ORIG-FTPS-OK）、本地断点续传（5MB 源/2MB .part，日志 40.0% 续写、结果一致）通过；独占锁 b.dcm 时 run1 成功1失败1（rc=1），释放后同任务 run2 复制1跳过1失败0、b.dcm=B-LOCKED。另起临时 Web 应用：锁 b 点 start_btn 失败，解锁点 retry_btn 后 b.dcm=B-RETRY 成功；Web 按钮走与 Tk 相同的 command。修复：定时任务漏 source_type/dest_type、_apply_active_profile 丢 TLS 字段、续传 worker 线程直接调 _update_log 报错。原传输页无 SFTP |

> 定时到点链路已在 2026-12-27 本机用临时任务实测（Windows 计划任务 → 打包 exe `--run-sync` →
> 退出码 0、文件复制、日志写出）。中文系统 `/SC ONCE /SD` 需要 `yyyy/mm/dd`；v2.7.45
> 已按当前用户 locale 转换并补零（`09/20/2026` → `2026/09/20`），真实 `schtasks` 创建成功。

## 当前结论（v2.8.0，2026-12-27）

已实测：本地原生/回环 UNC 大目录；本地/FTP/FTPS/SFTP 真实临时服务器；版本命名/版本目录/删除模式；
验证复制/移动检测/符号链接/过滤/目录锁/后台优先级；JSON 任务文件 CLI；FFS XML 导入/导出；
VSS（管理员，本地源，含 content 对比）；ACL（DACL，可选）/ADS；>260 长路径（可选 long_paths）；
版本按天/MinCount/MaxCount 清理；FFS XML 远程 FTP/SFTP、keyfile/agent/timeout、每对 Compare/
Synchronize；FFS ftp|ssl 自签证书策略；原传输页本地/FTP/FTPS/续传/失败重跑/Web 重传按钮；打包 exe 抽检。
高级 UI：拖入、右键排除、外部程序/宏上下文菜单、缩略图已实现基础版（真实人工交互待验收）。

仍未实测或未完全等价，不能称最终版：

1. **FFS XML 剩余项**：每对 Compare/Synchronize、ftp/sftp user/pass/ssl/zlib/pass64/keyfile/agent/timeout
   已支持；FFS `ftp|ssl` 导入按 FFS 行为允许自签证书；仅 `chan` 未支持；导出总是 Differences，backup 日期
   副本无法表达；PostSync/Email/GlobalSettings 不导入。
2. **高级界面项**：拖入文件夹、右键排除、外部程序/宏上下文菜单、缩略图已实现基础版；
   仍受 Web 浏览器路径限制、仅本地端点、Tk 缩略图为选中项预览；真实人工拖放/点击待验收。
3. **VSS 范围**：仅本地源文件复制/内容对比；UNC 不建影子；需要管理员；vss=True 时计划走 Python。
4. **ACL 范围**：只复制 DACL，不复制 owner/SACL/审计；FTP/SFTP 无 ACL。
5. **长路径**：需勾选 long_paths；只对本地/UNC。
6. **现场**：真实医院 PACS/UNC、FTP/FTPS/SFTP 网络环境未验收；SFTP/FTPS 仅临时服务器验证。
7. **FFS UI 批处理**：命名任务管理已有；Tk/Web 任务管理已加入「导入 FFS XML」「导出当前 FFS XML」；
   仍需真实界面点击验收（只测了方法/JS 语法/后端/Web semantic）。

## 验收口径

- 代码项必须有自动测试或可重复脚本；界面项必须同时验证 Tk/Web 同功能。
- 真实 Windows 计划任务到点触发必须在本机或目标机至少实测一次，不能只测命令拼接。
- 原「文件传输」页的本地复制、FTP/FTPS/SFTP、续传、失败重试、定时任务必须有独立回归结果。
- 没有实测证据的项不写成“已完成”；不把当前 v2.8.0 当最终版。
