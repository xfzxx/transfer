# 自主决策记录（前端重构 P0–P7）

> 用户已拍板 7 项决策（窗口尺寸 / 旧前端保留 / npm / 构建产物入库 / 浏览器验收 / 无暗色模式 / Brief 外交互全保留）
> 与硬约束（不改后端业务逻辑/API/SSE/语义名、功能一个不砍、离线、可被 http.server+pywebview 加载、旧 web 不动、每阶段可运行、不编造 API、错误不静默）。
> 下面是执行过程中我在授权范围内自行做出的决定、理由与影响。

| # | 决策 | 理由 | 影响 / 备注 |
|---|---|---|---|
| D1 | 采用指定栈：React 19 + TypeScript + Vite 7 + Tailwind CSS 4（`@tailwindcss/vite`）+ Radix（Dialog）+ zustand + lucide-react | 用户指定；全部本地打包、无 CDN/在线字体/图标 | `web-next/package.json` + `package-lock.json` 入库；`node_modules/` 不入库 |
| D2 | 表格用**自研树形表 + `@tanstack/react-virtual`**，不引入 TanStack Table | 现有计划是「后端分页 + 服务端分类 + 树形展开/折叠/搜索/只看差异」，TanStack Table 行模型与分页接口对抗；自研树行最贴近旧行为且 5000 行虚拟滚动可控 | `features/PlanTreeTable.tsx` 独立 lazy chunk；未引入额外依赖 |
| D3 | **shadcn/ui 模式而非 CLI 生成**：本地 `src/ui.tsx` 提供 Radix 驱动的 Modal + 自建 Button/Input/Check/Switch/Badge/Segmented/Toast 等，样式按 Apple/macOS 令牌手写 | 项目要求高密度（控件 32px、紧凑表格）；shadcn 默认尺寸偏大；离线环境不跑在线 generator；保持组件可读、bundle 更小 | 视觉与行为等价；Radix Dialog 负责焦点陷阱/ARIA/ESC/Portal |
| D4 | Tailwind 与语义 CSS 类混用：`@import "tailwindcss"` 走 Tailwind 构建管线；设计令牌与组件类写在 `styles.css`（`--canvas/#F5F5F7`、`--blue/#007AFF` 等） | 大量重复样式用组件类更紧凑；仍需 Tailwind 的 utility 能力 | 颜色/圆角/阴影/动效全部来自令牌，便于暗色扩展位（`color-scheme` + 变量） |
| D5 | 旧 `web/` 一字不动；新前端源码独立在 `web-next/`，构建输出 `web-next/dist` 并复制到 `web/dist` 入库 | 硬约束 + 决策 4；PyInstaller spec 仍打包整个 `web/` | `web/dist/index.html` 存在时默认使用新前端；`TRANSFER_WEB_FRONTEND=legacy` 强制旧 `web/` |
| D6 | `web_app.py` 只加静态目录选择（`TRANSFER_WEB_DIR` > `TRANSFER_WEB_FRONTEND=legacy` > 有 `web/dist/index.html` 用 dist > 否则旧 web） | 属于静态落点/回滚开关，不碰 API/业务；用户要求不用 `?legacy=1` | 打包 exe 内 `_MEIPASS/web/dist` 自动命中；已实测 |
| D7 | `/api/invoke` 动作名用 TS 联合类型 + `SEMANTIC` 常量表 + `validateInvoke()` 运行时校验（未知动作/语义名直接抛 `ApiContractError` 并 toast） | 用户补充 B；禁止拼错静默失败 | `src/api.ts`；所有 fetch 仅出现在此文件 |
| D8 | 无参语义动作统一发 `payload: {}`，依赖后端既有 `payload = req.payload or req` 兜底 | 不改后端；旧代码有顶层 `path`/`{path}` 两种写法 | 已在 `smoke_p2_p6` 验证 add/cleanup/rules/export 等路径 |
| D9 | 四条隐性行为落在 `src/store.ts`：`setDraft/clearDrafts`（草稿优先）、`toast` 2.5s TTL 且 `setConnected` 不触碰 toast、`logClearedTo` 切片并在日志变短时归零、`initApp` 的 SSE + 5s 兜底轮询（`readyState!==1` 才 `tick`、`tick` 单飞） | 用户补充 C；旧行为必须保留 | `smoke_p1.py` 20 项全绿（含 SSE 被 abort 时 2.8s 内靠兜底刷新） |
| D10 | 失败清单改为右侧 Drawer（Radix 风格自实现，非 Radix Dialog） | 第 1 步信息架构约定；节省纵向空间；不遮挡页面主体 | 旧功能（读取中/空/错误/条目列表）都在；`smoke_p2_p6` 覆盖打开 |
| D11 | 旧 `window.confirm`（交换左右端、删除任务等）统一改为前端 `askConfirm` 模态；后端 `askyesno/askokcancel/...` 仍经 `/api/dialog` 走 `BackendDialogHost`，**不可 Esc/遮罩关闭** | 统一 Apple 风格弹窗；保留旧语义（后端问答不能静默） | `AskHost` / `BackendDialogHost` 在 `ui.tsx`；FTP 删除实测走通 |
| D12 | 同步设置三页签用下划线分段控件；标题栏关闭与底部「知道了」都走统一 Modal 关闭 | 旧版 `sf-close` 重复 id 的缺陷已在旧 `web/` 修复（commit `5ba940e`），新前端无此问题 | 截图 11–13 |
| D13 | 传输页 KPI 只用现有字段补齐（P8 更新）：速度/剩余时间/扫描体积解析 `speed_label` 文本（`ui_channel._speed_text` 四态）；总文件数取 `progress.maximum`（进行中且确定态）/ 扫描已发现数 / 日志完成汇总；已复制/失败取日志最后一条完成汇总（`全部完成：…` 或 `传输完成：…`）；无汇总时失败数取 `/api/failed` 最近记录数；总大小仅在扫描阶段有（引擎未报就「—」） | 不编造、不改后端字段/接口（硬约束 7）；原 D13 把可解析的真实文本也留空了，P8 补上解析 | `src/utils.ts` 的 `parseSpeedText/parseTransferSummary`；`smoke_extra.py` 实测真实传输后 KPI 总文件数 3 / 已复制 3 / 失败 0；`speed_label`="完成" 不当速度；总大小仍「—」 |
| D14 | 新增前端页签按需分包：`Transfer/Settings/Schedule/Sync` 四页 `React.lazy`，`PlanTreeTable` 单独 lazy；React/zustand 拆 `react` chunk | 用户补充 D；首屏只加载 Transfer | 构建实测：首屏仅 index/react/Transfer；进入同步并对比后才加载 Sync 与 PlanTreeTable |
| D15 | `backdrop-filter` 仅用于顶栏 `.topbar` 与弹窗遮罩 `.dlg-overlay`；滚动区域/卡片/表格一律不用毛玻璃 | 用户补充 D + 低端机不卡顿 | 检查 CSS 仅两处 `backdrop-filter`（另 `.menu` 有一处轻度 blur，属浮层非滚动区，保留） |
| D16 | 响应式断点：`≤1099px` 单栏/侧导航横排/目录对单列/隐藏表头（表格仍可滚动查看）、`≤640px` 进一步压缩 | 决策 1：1366×768 硬性验收、1024 单栏可滚动、无横向溢出 | `smoke_layout.py` 12/12：1280/1366/1024 × 四页签 `scrollWidth<=clientWidth` 且无越界元素 |
| D17 | 测试与截图脚本用 **Python Playwright + 仓库自带便携 Chromium**（`installer/vendor/chromium/chrome.exe`），不新增 Node 测试依赖 | 环境已有 Playwright 1.66；端口与数据隔离（`FTP_TRANSFER_DATA_DIR=D:\AI\99-temp\shot-data`）不碰真实 `data/` | `web-next/e2e/` 下 6 个脚本；演示数据由 `demo_data.py` 生成 |
| D18 | 截图全部用新前端 + 隔离演示数据重拍（19 张同名覆盖 `docs/screenshots/`） | 交付物 9 要求；旧截图是旧界面 | 截图 01–19；`shoot_screenshots.py` 可重跑 |
| D19 | 发现并修复的旧前端缺陷：`web/index.html` 同步设置弹窗与定时任务表单共用 `id="sf-close"` 导致前者关闭按钮无效；旧 `web/` 仅改这一处 id/JS 绑定与 README/截图（提交 `5ba940e`），业务与结构未动 | 不影响回滚；同类问题新前端用统一 Modal 规避 | 记录在 frontend-contract §8 |
| D20 | 未做暗色模式；在 `:root` 令牌 + `color-scheme` 保留扩展位 | 决策 6 | — |
| D21 | 旧 `web/` 保留 + tag `web-legacy-v2.8.0` 固定基线；分支 `legacy/tk-v2.8.0` 保留最后含 Tk 版 | 决策 2 + 用户要求保留 TK | 均已推送远端 |
| D22 | 修复 Web 模式定时任务宿主句柄：`_HostSchedSink` 补 `source_type` / `dest_type` 两个只读代理（转发 `self._app.*`） | P8 真实注册冒烟触发 `'_HostSchedSink' object has no attribute 'source_type'`：`_collect_task_params()` 读这两个变量，`_HostFormSink` 有而 `_HostSchedSink` 漏了，导致 Web 档新建/编辑传输类定时任务保存必失败 | 仅宿主白名单补漏，不改业务逻辑/API/SSE/语义名；Tk 共用 `SchedTab` 代码未动；新增 `tests/test_host_sched_sink.py`；`smoke_sched_real.py` 实测新建保存并注册成功 |
| D23 | 修复控件文本读取口径：`wtext`（overlays）与 `wtextIn`（Transfer）改为与旧 `app.js` 一致 —— `kind==="text"` 读 `.text`，Label/Button 等读 `opts.text` | 快照里 label/button 文本存在 `opts.text`；原实现只读 `.text`，导致 `speed_label`/`sync_label`/按钮动态文案/任务详情/命令预览等一直取空回退默认值 | 涉及各页通过 `wtext` 读取的动态文本一并恢复；截图 03 详情/命令已真实显示；`smoke_extra.py` KPI 依赖 `speed_label` 解析通过 |
| D24 | 补齐 P7 遗留验证（均不改生产契约）：`smoke_extra.py`（21 项）、`smoke_firefox.py`（11 项）、`smoke_sched_real.py`（12 项）、`capture_windows.py`/`capture_printwindow.py` | 用户要求把「未做/降级」尽量做完；能以隔离演示数据自动化就不靠人工 | 拖放（合成 DataTransfer 同样走 `dataTransfer.getData`）、缩略图（PNG/JPG）、双向冲突人工选择、清理备份独有真实删除、picker 回退（拦截 `/api/pick` 失败）、Firefox 实机基本可用、真实 schtasks 新建/查询/删除（唯一临时任务 `wb-selftest-*`，`finally` 无条件 `/Delete /F`）、C3/便携真实窗口抓图 |
| D25 | `demo_data.py` 增补演示素材：`preview.png`/`photo.jpg`（缩略图）、`conflict-case.dcm`（双向冲突：左右同名同 mtime 不同大小，仅 job2 的 pair 使用） | 用于让缩略图与冲突选择可自动化，不碰真实 `data/` | 仅 e2e 演示数据脚本；19 张截图按新数据重拍，另存 20/21 两张真实窗口截图 |
| D26 | 真实窗口抓图在锁屏桌面下用 `PrintWindow(PW_RENDERFULLCONTENT)` 而非 `ImageGrab` | 实测 `ImageGrab` 抓到的是锁屏壁纸；`PrintWindow` 拿到了 WebView2/Chromium 窗口内容（`docs/screenshots/20-shell-c3-window.png`、`21-shell-portable-window.png`） | 仅验证脚本手段；不涉及产品代码。C3/便携窗口尺寸由窗口自身/上次记忆决定，非 1280×800 基准视口 |
| D27 | C3 档应答式弹框等待时识别“泵线程”而不只认 main thread；迁移横幅隐藏时清空 label 文案 | C3 回调跑在专用 `web-pump-c3` 线程，`_await_dialog` 误走 `ev.wait` 堵死泵 → 删除确认框不出现、`call_on_main` 超时；Web 快照无 Frame 可见性，横幅文案不清就永远显示 | `web_app._await_dialog` + `_on_pump_thread`；`sched_tab` 隐藏时 `configure(text="")`；新增 `tests/test_c3_dialog_pump.py`；2.8.2 重打包 |
| D28 | 2.8.3：原生 `sort_scan`/`merge_plan`/`nonempty_dirs` 释放 GIL；同步类定时任务详情单独显示 `job` | 4,759,008 文件实测：“正在排序扫描结果 100%”时窗口“未响应”，因三个原生函数未释放 GIL 把泵线程与进度轮询饿死，停止按钮也无效；同步类任务 params={kind,job} 套传输参数预览会显示 源（空）/目标（空）/方式？线程？ | `sync_native.cpp` 加 `py::gil_scoped_release`（`merge_plan` 在构造结果前恢复 GIL）；`sched_tab._sched_update_detail` 按 kind 分支；重编 `.pyd` |
| D29 | 2.8.4：`_same_exe` 比对前剥去首尾引号；横幅文案改为“点上方「全部重新注册」” | Task Scheduler XML `<Command>` 常带外层引号，原比较把同一 exe 判成“指向旧位置”，用户未移动文件也一直出现蓝条；新版横幅本身无右侧按钮，旧文案“点右边”误导 | `sched_tab._same_exe` 加 `_norm` 去空白/成对引号；新增 `tests/test_sched_same_exe.py`；重打 2.8.4 |
| D30 | 2.8.5：C3 关窗收系统托盘（仅 C3；零新依赖 `tray_win.py` 纯 Win32）；托盘左键还原、右键「显示主界面 / 退出程序」；真正退出仍走原 `request_close`（有任务先确认） | 用户确认「关窗就收托盘」「仅 C3 窗口」。关闭窗口不应中断传输/对比/同步；托盘失败/无通知区域时回退原来的关窗即退出；C4/便携保持现状 | `tray_win.py`（Shell_NotifyIcon + 隐藏窗口消息循环 + 右键菜单 + TaskbarCreated 重加）；`web_app.run_c3` 接入并在退出时 `tray.stop()`；`tests/test_tray_win.py`；真窗口验证隐藏/还原/托盘退出 |

## 不确定项 / 保守处理
- `recent_paths`（右键最近路径）只在后端通过原生对话框选择路径时被记录；演示数据为空时右键不弹菜单（与旧版一致）。新前端代码路径与旧版相同（`recent_paths.source/dest` → `set_var target=...`）。
- 原生选择器 `/api/pick` 本身是系统 Tk 文件对话框，自动化会阻塞系统模态框；仅用路由拦截模拟「原生不可用」验证了自绘回退弹窗（打开/导航/选中/写回 var），原生路径与旧版同一实现未改。
- C3 / 便携 Chromium 真实窗口已抓图确认加载新前端（标签 WebView2 窗口 / 便携 Chromium、四页签与页面内容正常）；这两个壳内的鼠标级点击交互未单独自动化（同一份前端+同一内核的交互已在 Playwright Chromium 验收）。
- Firefox 只做基本可用冒烟（按决策 5 不要求像素级一致）：四页签、1366 无横向溢出、草稿保护、对比/搜索/右键、弹窗、维护按钮均通过。
- 测试真实 FTP/SFTP 连接、VSS、ACL 等后端功能不在前端验收范围（沿用后端既有测试）；`smoke_sched_real` 只创建并删除唯一命名的临时计划任务，`finally` 兜底清理，不触碰用户真实任务。
- 定时任务表单保存会真实写系统计划任务；仍建议现场首次用管理员身份确认「错过补跑」设置（非管理员可能只注册成功但设置没写全，界面有提示）。
