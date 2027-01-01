# P0–P7 进度

| 阶段 | 状态 | 完成内容 | 验证 |
|---|---|---|---|
| **P0 基线冻结** | ✅ 完成 | `docs/frontend-contract.md`（端点/语义/46 vars/隐性行为/事件/键盘/焦点/拖放/右键全部动作）；tag `web-legacy-v2.8.0`；旧前端冒烟 `web-next/e2e/smoke_p0_legacy.py` | 旧前端 **8/8 PASS** |
| **P1 脚手架+设计系统+壳** | ✅ 完成 | `web-next/` Vite7+React19+TS+Tailwind4+Radix Dialog+zustand+lucide；`src/styles.css` 设计令牌；`src/ui.tsx` 组件；`src/api.ts`（端点/类型/SEMANTIC 常量+运行时校验）；`src/store.ts`（SSE+5s 兜底、单飞 tick、四隐性行为）；TopBar/分段页签/状态栏；四页 lazy + `PlanTreeTable` 独立 chunk | `npm run build` 通过；`smoke_p1.py` **20/20 PASS**（草稿保护、toast 2.5s、日志清屏后新日志、SSE abort 后 2.8s 兜底刷新、分包断言） |
| **P2 传输页** | ✅ 完成 | 源 inset 多选列表（Ctrl/Shift 多选）/类型/浏览三分路/移除/上移/下移/去重/失败抽屉/⚙；目标/第二目标/类型/浏览/最近路径；复制移动/过滤/扁平化/线程；进度+按钮动态文案与禁用；日志控制台（折叠/可调高/筛选/只看错误/导出/清屏）；右列 KPI+选项 | `smoke_p2_p6.py`（源多选/移动/扁平化/日志筛选/开始传输/清屏/失败抽屉/右键菜单）；`smoke_p1.py` 传输段 |
| **P3 设置页** | ✅ 完成 | 左侧 5 项导航；FTP 主从列表（蓝点当前/选中高亮/双击编辑/新建/编辑/删除/设为当前/测试）；日志级别/目录；默认参数（ranges 来自快照）；保留天数/清空覆盖/清空状态库；维护诊断（打开目录/诊断包/退出）；粘性 DraftSaveBar + 逐键错误 + Ctrl+S + 放弃改动 + beforeunload | `smoke_p2_p6.py`：保存生效/草稿清空/FTP 新建→删除（后端 askyesno 走前端模态）→编辑预填/关闭；`smoke_p1.py` 草稿保护 |
| **P4 定时任务页** | ✅ 完成 | 主从两栏；列表/新建/编辑/删除/启停/刷新/全部重新注册；详情/命令预览/复制命令/说明折叠；日期分层模板+重置同步点；定时任务表单（类型动态切换/星期/间隔/日期/时间/预览/错误回显） | `smoke_p2_p6.py`：列表/命令预览/编辑预填/日期模板 set_var |
| **P5 同步页** | ✅ 完成 | ① 任务栏（选择/新建/另存为/删除/管理/定时同步/实时监控）+模式栏（模式/比较/规则/设置/允许删除开关）+目录对卡片（左蓝右绿/交换/编辑/删除/拖入/包含排除）② 对比/同步/停止/进度/KPI/计划摘要/重置同步记录/清理入口；计划分页加载、分类徽章、搜索、只看差异、折叠全部、排序、导出 CSV、加载更多、横幅提示；`PlanTreeTable` 虚拟树表（缩略图/冲突下拉/行状态/右键菜单）③ 执行进度/KPI/sync 日志折叠 ④ 清理备份独有/冲突选择/自定义规则/同步设置三页签/FFS XML（管理弹窗） | `smoke_p2_p6.py`：对比计划行/搜索/分类徽章/右键复制路径/设置即时 var/任务切换往返/规则弹窗/目录对增删/执行同步（copied=4, failed=0）；`smoke_p1.py` 分包 |
| **P6 弹窗浮层统一** | ✅ 完成 | Radix Modal 统一（FTP 配置、定时任务、同步任务管理、目录对、远程目录浏览、同步设置、自定义规则、清理、自绘 picker、FTP picker、后端问答 BackendDialogHost、AskHost askText/askConfirm）；右侧失败 Drawer；右键菜单（计划行/最近路径/源浏览菜单）；ToastHost/NoticeBar | `smoke_p2_p6.py` 各弹窗开关/预填/保存；无未捕获 pageerror |
| **P7 验收打包** | ✅ 完成 | `web-next/dist` → `web/dist` 入库；`.gitignore` 忽略 node_modules/tsbuildinfo；`web_app.py` 静态目录选择（默认新前端/legacy 回滚）；PyInstaller 重打 exe（`dist\文件传输工具.exe`）；NSIS 三档安装包重打并更新 `delivery\文件传输工具-v2.8.0\` 与 SHA256SUMS；19 张新截图；README 更新；`decisions/blockers/progress/acceptance/rollback` | `smoke_layout.py` **12/12**（1280/1366/1024 × 4 页无横向溢出）；pytest **358 passed / 4 skipped / 1 既有环境失败**；打包 exe `--c4` 实测返回新前端 HTML 与 200 资源；三安装包 sha256sum -c OK |

## P8 补完（原 P7「未做/降级」逐项处理）

| 项 | 状态 | 完成内容 | 验证 |
|---|---|---|---|
| 传输 KPI 用真实数据补齐 | ✅ 完成 | `parseSpeedText` 解析 `speed_label`（速度/剩余/扫描已发现体积）；`parseTransferSummary` 解析日志完成汇总（多源「全部完成」/单源「传输完成」）；失败数无汇总时取 `/api/failed`；总文件数/已复制/失败/速度/剩余时间/总大小（扫描时）落到 6+3 张卡 | `smoke_extra.py` 真实复制 3 文件：总文件数 3 / 已复制 3 / 失败 0 |
| `wtext` 文案读取修复 | ✅ 完成 | label/button 的 `opts.text` 与 text 控件 `.text` 分流，恢复速度标签/暂停→继续/任务详情/命令预览等动态文案 | 截图 03 显示详情与 `schtasks` 命令；`smoke_extra` KPI 依赖通过 |
| 定时任务真实注册/删除 | ✅ 完成 | 修复 `_HostSchedSink` 缺 `source_type/dest_type`（D22）+ 单测；真实 `schtasks` 新建→查询→删除闭环 | `smoke_sched_real.py` **12/12**；`tests/test_host_sched_sink.py` 1 passed |
| 拖放 / picker 回退 / 缩略图 / 冲突选择 / 清理确认 | ✅ 完成 | 合成拖放两种输入、拦截原生 picker 验证回退、演示数据加 PNG/JPG 缩略图与双向冲突样例、清理真实删除 | `smoke_extra.py` **21/21** |
| Firefox 基本可用 | ✅ 完成 | Playwright Firefox 实机跑四页签/布局/草稿/对比搜索右键/弹窗/维护按钮 | `smoke_firefox.py` **11/11** |
| C3 / 便携真窗口 | ✅ 完成 | 真窗口启动抓图（PrintWindow），含 WebView2 窗口与便携 Chromium 标识、新前端加载 | `docs/screenshots/20/21`；`capture_windows.py`/`capture_printwindow.py` |
| 19 张截图 | ✅ 重拍 | 新前端+新演示数据重拍 1280×800 截图；额外保留 20/21 窗口证据 | `shoot_screenshots.py` 重跑成功 |
| 打包与交付 | ✅ 完成 | `web-next/dist` → `web/dist`；PyInstaller exe 重打；三档 NSIS 重打；delivery 与 SHA256SUMS 更新 | 三档 `sha256sum -c` OK；exe `--c4` 实测新前端 + 新逻辑关键字 |

**版本号（2026-12-28）**：按用户要求把 `config.APP_VERSION` 等 bump 到 **2.8.1**，重打 exe 与三档安装包到 `delivery\文件传输工具-v2.8.1\`（旧 `v2.8.0` 目录保留）；打附注 tag `v2.8.1` 并推送。

## 仍未做 / 非范围（如实保留）
- Tk 代码仅封存（`legacy/tk-v2.8.0`），未删除/退役。
- C3 / 便携壳内鼠标级点击未另做自动化（同一前端交互已由 Playwright Chromium 验收；两壳已抓图确认加载与渲染）。
- 原生 `/api/pick` 系统对话框未自动化点击（同旧版实现未改；只验证了回退）。
- Firefox 只做基本可用（按决策 5 不要求像素级一致）。
- 安装包本次只校验 SHA256 与布局沿用，未再次走真实安装/卸载；真实服务器（无 WebView2/Server 2016）与真实 FTP/SFTP/VSS/ACL 现场验收不在自动化范围。

**2.8.2（2026-12-28）**：修复 C3 档 `_await_dialog` 在专用泵线程上误用 `ev.wait` 导致确认框不出现/`call_on_main` 超时（`tests/test_c3_dialog_pump.py` 回归）；迁移提示条隐藏时清空文案；重打 exe 与三档安装包到 `delivery\文件传输工具-v2.8.2\`。

**2.8.3（2026-12-28）**：原生 `sort_scan`/`merge_plan`/`nonempty_dirs` 释放 GIL，修复百万文件排序/合并时界面未响应与进度停摆；同步类定时任务详情显示 `job` 而非空的传输参数；重打 exe 与三档安装包到 `delivery\文件传输工具-v2.8.3\`。

**2.8.4（2026-12-28）**：修复计划任务 XML `<Command>` 带引号导致同路径误报「工具已移动」；横幅文案改为「点上方全部重新注册」；重打 exe 与三档安装包到 `delivery\文件传输工具-v2.8.4\`。

**2.8.5（2026-12-28）**：C3 窗口新增系统托盘图标（零依赖 `tray_win.py`）：关窗只隐藏继续跑任务，左键还原，右键「显示主界面 / 退出程序」；托盘先于 import webview 创建以修复打包 exe 下 Shell_NotifyIcon E_FAIL；`tests/test_tray_win.py` + `web-next/e2e/smoke_tray_c3.py`（源码/`--exe` 各 7/7）；重打 exe 与三档安装包到 `delivery\文件传输工具-v2.8.5\`。

**2.8.6（2026-12-31）**：修复长开界面下定时任务详情一直显示「从未运行过」——「刷新状态」先重读磁盘任务记录再查注册状态；同步定时任务跑完补写 `last_log`/`exit_code`，并记录删除/改名/传输量/耗时，详情行展示这些基本信息；新增 `tests/test_sync_schedule_trace.py`；重打 exe 与三档安装包到 `delivery\文件传输工具-v2.8.6\`。

**2.8.7（2026-12-31）**：C3 托盘增强——`tray_win` 改用 `use_last_error` 记录失败步骤与 WinError，`NIM_ADD` 失败不再退出而是窗口定时器每 0.5 秒重试（任务栏就绪/`TaskbarCreated` 后自动出现）；`run_c3` 保留重试中的托盘对象并把托盘状态写进界面日志、诊断包「诊断.txt」；spec 打包 `app.ico` 供托盘直接加载；`tests/test_tray_win.py` 补失败原因用例；重打 exe 与三档安装包到 `delivery\文件传输工具-v2.8.7\`。

**2.9.1（2027-01-01）**：`--run-sync` / `--run-sync-file` 写入运行历史（trigger=headless，记录 id/job_id 与失败项明细）；手动同步与无头同步历史保存失败项 `failed_items`；运行历史弹窗与同步页新增「按历史重传失败项」（只重传失败项，可停止，写 trigger=retry 历史）；新增 `tests/test_sync_history_retry.py` 与 `web-next/e2e/smoke_sync_history_retry.py`；重打 exe 与三档安装包到 `delivery\文件传输工具-v2.9.1\`。
