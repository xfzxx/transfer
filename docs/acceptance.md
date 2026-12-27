# 验收报告（P7）

图例：**✅ 自动化实测通过** ｜ **○ 已实现 + 代码走查 / 人工截图确认（未纳入自动脚本，原因注明）** ｜ **✗ 未通过**

## 1. 自动化结果汇总

| 套件 | 结果 | 说明 |
|---|---|---|
| `web-next/e2e/smoke_p0_legacy.py`（旧前端基线） | **8 / 8 PASS** | 旧 `web/` 标题/四页签/源列表/FTP 列表/定时列表/目录对/对比 14 行 |
| `web-next/e2e/smoke_p1.py`（P1 壳 + 四条隐性行为 + 分包） | **20 / 20 PASS** | 草稿保护（后端变化后仍保持 9、放弃回落 4）、toast 跨连接刷新存活 1.2s 且在 2.5s 后消失、清屏后新日志可见、SSE abort 后 2.8s 靠 5s 兜底轮询更新、lazy chunk 断言、无 pageerror |
| `web-next/e2e/smoke_p2_p6.py`（关键可写操作 + 弹窗） | **32 / 32 PASS** | 见下方明细 |
| `web-next/e2e/smoke_layout.py`（布局） | **12 / 12 PASS** | 1280×800 / 1366×768 / 1024×768 × 4 页签：`scrollWidth<=clientWidth`、无越界元素 |
| `npm run build`（tsc -b + vite build） | **通过** | 生成 4 页面 chunk + `PlanTreeTable` 独立 chunk + react chunk + index css/js |
| `pytest tests`（后端全量） | **358 passed, 4 skipped, 1 failed** | 唯一失败 `test_sync_acl.py::test_copy_permissions_copies_dacl` 为**改动前既有**环境问题（icacls 输出解码为 None），与本次无关 |
| 打包 exe 实测 | **通过** | `dist\文件传输工具.exe --c4 --port 8785 --no-browser`：`/api/ping` 正常、`/` 返回新前端（含 `/static/assets/`）、主 JS 200（335,998 字节） |
| 三档安装包 | **构建 rc=0，校验通过** | 完整版 / 轻量版 / 兼容版；`delivery\文件传输工具-v2.8.0\SHA256SUMS.txt` `sha256sum -c` 三条 OK |

### `smoke_p2_p6.py` 通过项（32）
多选源 `[0,1]`、源上移/下移恢复、扁平化即时 `set_var`、日志筛选、设置草稿保存生效（thread_count 4→6）与保存栏清空、FTP 新建（4 条）→ 后端 askyesno 前端模态确认删除（3 条）→ 编辑预填（院内PACS / 192.168.10.20）→ 关闭按钮、定时任务列表/命令预览 `schtasks ...`/编辑预填/日期模板 set_var、目录对卡片 2、对比计划 5 文件行、搜索 5→1、分类徽章筛选 2、右键菜单、复制完整路径 toast、同步设置即时 `sync_include_patterns`、任务切换往返（j-demo…02 ↔ 01）、规则弹窗 5 行、目录对新增（3）→ 删除恢复（2）、执行同步（copied=4, failed=0, versioned=1, bytes 741376）、全程无 pageerror。

## 2. 功能验收清单（逐项）

### 1. 传输页
| 项 | 状态 | 证据 / 备注 |
|---|---|---|
| 多源选择（单击/Ctrl/Shift 多选高亮） | ✅ | 冒烟 `p2_source_multiselect`；Shift 逻辑同函数分支 ○ |
| 移除 / 上移 / 下移 / 去重 | ✅ / ✅ / ✅ / ○ | 移除、上下移冒烟；去重按钮调用 `source_dedupe`（同模式） |
| 源类型 local/ftp/share + 浏览三分路 | ○ | 菜单/共享 askText/FTP picker 均已实现；FTP picker 需真实远端，未自动化 |
| 目标文件夹 / 第二目标 / 类型 / 浏览 | ○ | 输入框绑定 `set_var`、`dest2` 自动 `multi_dest=true`、`openPicker` + 自绘 fallback 已实现；原生对话框未自动化 |
| 复制/移动、文件类型过滤、扁平化、并发线程 | ✅（扁平化）其余 ○ | 扁平化即时生效实测；其余同一 `set_var` 机制，截图可见 |
| 进度条、进度文本、速度、扫描中态 | ✅ 渲染 / ○ 动态 | 截图 01/15；按 `progress.opts` 计算 |
| 开始传输 / 停止 / 暂停（继续）/ 重传失败 / 重置同步点 | ✅ 开始；其余 ○ | 开始传输真实完成（复制 8 个）；其余按钮禁用态与 `clickBtn` 同路径；按钮文案随 `widgets.*.text`（暂停/继续） |
| 日志筛选 / 只看错误 / 导出日志 / 清屏 / 折叠 / 可调高 | ✅ 筛选/清屏；其余 ○ | 导出调 `export_log_text`+Blob；只看错误共用筛选函数；`resize:vertical` 可调高；折叠按钮 |
| 失败清单（抽屉：读取中/空/错误/条目） | ✅ | 冒烟/截图 06；`fetchFailed` |
| KPI 统计卡（总文件/已完成/进度/速度/线程/模式） | ✅ 渲染 | 后端无总大小/失败/剩余时间字段，显示「—」（decisions D13） |
| 右键最近路径（源/目标） | ○ | 与旧版同逻辑；演示数据无 recent_paths 时同旧版不弹（见 blockers） |
| 拖放路径到源列表 | ○ | `dropPathsFromEvent` 已移植；Playwright 无法自然拖入资源管理器路径，未自动化 |

### 2. 设置页
| 项 | 状态 | 证据 |
|---|---|---|
| FTP 列表（当前蓝点/选中浅蓝/单击选中/双击编辑） | ✅ | 截图 02；`p3_ftp_edit_prefill`（双击打开） |
| 新建 / 编辑 / 删除 / 设为当前 / 测试 FTP / 测试 SFTP | ✅ 新建/编辑/删除；○ 设为当前/测试 | 测试按钮调 `/api/ftp/test`、`/api/sftp/test` 并把 `message` 写回提示行；设当前走 `withSelectedProfile` |
| 日志级别（详细/常规）、备份目录+浏览 | ○ | 草稿键；`setDraft` 与已测字段同路径 |
| 默认参数：线程/超时/重试/重连（ranges 由后端下发） | ✅ 线程；其余 ○ | `p3_settings_saved` 实测 4→6 生效；其余同组件 |
| 状态库：保留天数 / 同时清空覆盖 / 清空状态库 | ○ | `purge_btn` → 后端 askyesno 模态（同 FTP 删除路径已测）；未实际清空演示库 |
| 保存默认参数 / 放弃改动 / 逐键报错 / `persisted:false` 提示 | ✅ 保存/放弃；其余 ○ | `p3_savebar_clean_after_save`、`draft_revert_restores_backend`；错误渲染代码走查 |
| 打开数据目录 / 日志目录 / 下载诊断包 / 退出程序 | ○ | `openFolderApi`、`window.location.href=/api/diagnostics.zip`、`quitApi`+有草稿确认 |
| Ctrl+S 仅设置页保存、beforeunload 拦截 | ○ | `Settings` 挂载时注册 keydown；App 全局 beforeunload |

### 3. 定时任务页
| 项 | 状态 | 证据 |
|---|---|---|
| 列表（选中高亮、启用/系统状态文案） | ✅ | 截图 03；`p4_sched_list` |
| 新建 / 编辑（动态类型、星期、间隔、日期、预览） | ✅ 打开/预填；○ 保存 | `p4_sched_edit_prefill`；`sched_save` 逐字段对齐旧 `saveSchedForm` |
| 删除 / 启停 / 刷新状态 / 全部重新注册 | ○ | 删除先 `select_list` 再语义（后端 askyesno 同路径已测）；`clickBtn` 同路径 |
| 命令预览 / 复制命令 | ✅ 预览；○ 复制 | `p4_sched_cmd_preview`；复制先 clipboard 再 `sched_copy_cmd` |
| 日期分层增量模板 / 重置同步点 | ✅ 模板；○ 重置 | `p4_date_template_set` |
| 任务说明可折叠 | ✅ | 截图/实现 |
| 实际写入 Windows 计划任务 | ○（未自动化） | 避免污染本机；逻辑与旧版一致（见 blockers） |

### 4. 同步页
| 项 | 状态 | 证据 |
|---|---|---|
| 任务栏：选择/新建/另存为/删除/管理/定时同步/实时监控 | ✅ 管理+切换；其余 ○ | `p5_switch_job(_back)`；new/saveas/delete 用 `askText/askConfirm` + 语义（同已测路径）；定时同步打开 `sched(mode=sync)` |
| 模式/比较/允许删除/规则/设置 | ✅ 设置（过滤字段即时生效）；模式切换实测到自定义再回备份；其余 ○ | `p5_sync_settings_immediate_var`；允许删除开关绑定 `sync_allow_delete` |
| 目录对卡片（左蓝右绿/圆形交换/交换左右/编辑/删除/添加/拖入） | ✅ 添加/删除/编辑弹窗；交换/拖入 ○ | `p6_pair_saved/deleted`、`p6_pair_edit` 截图；swap 调 `sync_swap_pair` |
| 对比 / 同步 / 停止 / 进度 / KPI / 计划摘要 / 重置同步记录 | ✅ 对比/同步；停止/重置 ○ | 对比 5 文件行；同步 `copied=4 failed=0` |
| 清理备份独有 | ✅ 弹窗；○ 确认 | 截图 17；确认调 `sync_cleanup_confirm {targets}` |
| 分类徽章 / 搜索 / 只看差异 / 折叠全部 / 排序 / 导出 CSV | ✅ 分类/搜索；其余 ○ | `p5_category_chip`、`p5_plan_search`；导出调 `sync_export_plan` |
| 树形展开/折叠 / 虚拟滚动 | ✅ 渲染 + 虚拟；折叠 ○ | 截图 05 显示 pair→dir→file 树；`@tanstack/react-virtual` 430px 滚动容器；折叠按钮 `onToggle` |
| 行状态/说明/缩略图/冲突选择 | ○ | 按旧逻辑渲染；演示数据无图片/冲突，未触发 |
| 右键菜单（排除/复制路径/打开目录/默认程序/外部程序） | ✅ 菜单+复制；其余 ○ | `p5_context_menu`、`p5_context_copy_path_toast`；其余四个走 `sync_file_action` |
| 同步日志折叠 | ✅ 渲染 | 截图 |
| FFS XML 导入/导出（任务管理） | ○ | 按钮/askText/语义 `sync_job_import_ffs/_export_ffs` 已迁移；未自动化（需实际 XML 文件） |
| 缩略图 `/api/sync/thumb` | ○ | `<img onError 隐藏>` 同旧逻辑；演示无图片 |

### 5. 弹窗 / 浮层
| 项 | 状态 | 证据 |
|---|---|---|
| FTP 新建/编辑（字段一致、测试按钮、错误留窗） | ✅ | 截图 07/18；冒烟创建/编辑/关闭 |
| 定时任务新建/编辑 | ✅ | 截图 08；`p4_sched_edit_prefill` |
| 同步任务管理（切换/重命名/删除/新建/导入导出/关闭） | ✅ 切换/关闭；其余 ○ | 截图 09；`p5_switch_job` |
| 目录对添加/编辑（类型/路径/浏览/FTP 配置/包含排除/拖入文本） | ✅ 打开/添加保存/删除；编辑弹窗截图 | 截图 10/19；`p6_pair_saved` |
| 同步设置三页签 | ✅ | 截图 11–13；过滤字段即时写 var |
| 自定义规则 5×6 | ✅ 打开 | 截图 14；`p5_rules_modal`（5 个下拉）；保存同 `sync_custom_rules_save` |
| 清理备份独有 | ✅ 打开 | 截图 17 |
| 失败清单抽屉 | ✅ | 截图 06 |
| 计划行右键菜单 | ✅ | 截图 16；复制路径实测 |
| 后端问答弹框（askyesno 等） | ✅ | FTP 删除实测「是」完成删除；Esc/遮罩不关闭 |
| 单行输入 askText / 确认 askConfirm | ✅（经 FTP/任务/pair 间接） | `AskHost`；任务新建/另存/重命名/外部程序均用 |
| 自绘 picker / FTP picker / 远程目录浏览 | ○ | 代码移植完整；需原生对话框失败/真实远端才触发 |

### 6. 状态与反馈 / 7. 契约
- loading / 空状态 / 错误状态 / 禁用 / hover / focus / 进度百分比 / 成功失败 toast：均实现；`smoke` 覆盖 toast、禁用（Sync can_*、按钮 state）、空状态（失败抽屉、计划空文案代码走查）、focus 发光（CSS `:focus-visible`）。
- API 契约：`web_app.py` 仅改静态 `WEB_DIR` 选择（+21 行），未改任何路由/参数/字段/语义名/SSE；`git diff` 可核。`src/api.ts` 所有 URL 与方法同 `docs/frontend-contract.md`；`validateInvoke` 运行时拒绝未知 action/semantic。

## 3. 视觉走查（对照需求逐条）

| 设计要求 | 结果 | 说明 |
|---|---|---|
| 画布 #F5F5F7 / 卡片白或半透明 | ✅ | `--canvas:#f5f5f7`；卡片 `#fff`；顶栏半透明毛玻璃 |
| 主色 系统蓝 #007AFF / 成功 #34C759 / 警告 #FF9500 / 危险 #FF3B30 / 同步 #5856D6 | ✅ | 令牌与徽章/按钮/图标使用一致 |
| 文字三级透明度 .88/.56/.38 | ✅ | `--text-1/2/3`；辅助说明实际以 .56 为主保证可读性，.38 仅占位/次要 |
| 字体栈 + 日志等宽 | ✅ | `--sans` 指定栈；`--mono` 用于日志/命令/路径数值 |
| 卡片圆角 12–14px、1px 边框、轻阴影 | ✅ | `--radius-card:13px`、`--border`、`--shadow-card` |
| 输入框高 32 / 圆角 8 / 聚焦蓝边+3px 光环 | ✅ | `.input/.select` 32px/8px/`box-shadow 0 0 0 3px rgba(0,122,255,.18)` |
| 按钮主蓝/次白/危险红/禁用降透明 | ✅ | `.btn-*`；截图可见 |
| Apple 风复选框/单选框/开关 | ✅ | 自绘 `.chk/.switch`，非原生外观 |
| 页签/导航分段控件 | ✅ | 顶栏分段控件 + 设置侧导航 + 同步设置下划线分段 |
| 深色日志 #1C1C1E 圆角 10 等宽 | ✅ | `.log-console` |
| 胶囊徽章浅底深字 | ✅ | `.badge-*` |
| 表格头 #F5F5F7、细分隔线、hover 浅蓝灰、精致展开箭头 | ✅ | `.ffs-plan-head`、`.ffs-grid-row:hover`、▸/▾ |
| 弹窗遮罩 rgba(0,0,0,.28)+blur(8px)、14px 圆角、阴影 0 20px 50px | ✅ | `.dlg-overlay` `.dlg-content` |
| 动效 150–220ms cubic-bezier(.25,.1,.25,1)，仅 hover/focus/弹窗/折叠 | ✅ | 令牌 `--ease`；`prefers-reduced-motion` 关闭 |
| 高密度多栏（避免单列堆叠） | ✅ | 传输双栏+右列 KPI/选项；设置左导航+右两列+主从；定时左列表+右详情；同步任务栏/模式/双列目录对/结果树表/日志 |
| 全局状态栏（任务/连接/并发/最近错误） | ✅ | 底部 `.statusbar` |
| 1366×768 硬性可用、1024 单栏无横向溢出 | ✅ | `smoke_layout.py` 12/12；截图 1280×800 基准 |
| backdrop-filter 仅顶栏/弹窗遮罩 | ✅ | CSS 检索：`.topbar`、`.dlg-overlay`（`.menu` 浮层轻度 blur 同属浮层，不在滚动区） |
| 暗色模式 | — | 仅保留 `:root` 令牌与 `color-scheme` 扩展位，未启用 |

## 4. 19 张新截图（`docs/screenshots/`，1280×800 视口）
01 传输页 · 02 设置页 · 03 定时任务页 · 04 同步初始 · 05 同步对比计划表 · 06 失败清单抽屉 · 07 编辑 FTP 配置 · 08 新建定时任务 · 09 同步任务管理 · 10 添加目录对 · 11/12/13 同步设置三页签 · 14 自定义规则 · 15 传输完成 · 16 计划行右键菜单 · 17 清理备份独有 · 18 新建 FTP 配置 · 19 编辑目录对。由 `web-next/e2e/shoot_screenshots.py` 重新生成。

## 5. 安装包（`delivery\文件传输工具-v2.8.0\`）
| 文件 | 大小(字节) | SHA256 |
|---|---|---|
| 文件传输工具-2.8.0-安装包.exe | 249,574,196 | `0968a5698daa94f4ff642a725d17388ba95c94b203f61f4bf919c01425083a7b` |
| 文件传输工具-2.8.0-轻量版.exe | 31,751,204 | `372cf172dc60021bf66e09f4c2ef7179e69bbba205f5c9625c1f849b94607a98` |
| 文件传输工具-2.8.0-兼容版.exe | 182,507,406 | `df0e1dc986163b12e4bc1afba78e499c8f9389c2519aaf698ea55f57e7078551` |
| dist\文件传输工具.exe | 32,211,327 | `d65b8a3002a6874c6d3536e20b506252de96be6e423e97b3429f4b7fb3baf798` |
