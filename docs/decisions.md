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
| D13 | 传输页 KPI：只展示快照真实存在的字段（总文件数=`progress.maximum`、已完成=`value`、进度%、速度=`speed_label`、并发=`thread_count`、模式=`transfer_mode`）；总大小/失败数/剩余时间显示「—」并注明以引擎上报为准 | 不编造后端字段（硬约束 7） | 记录为已知限制；未改后端 |
| D14 | 新增前端页签按需分包：`Transfer/Settings/Schedule/Sync` 四页 `React.lazy`，`PlanTreeTable` 单独 lazy；React/zustand 拆 `react` chunk | 用户补充 D；首屏只加载 Transfer | 构建实测：首屏仅 index/react/Transfer；进入同步并对比后才加载 Sync 与 PlanTreeTable |
| D15 | `backdrop-filter` 仅用于顶栏 `.topbar` 与弹窗遮罩 `.dlg-overlay`；滚动区域/卡片/表格一律不用毛玻璃 | 用户补充 D + 低端机不卡顿 | 检查 CSS 仅两处 `backdrop-filter`（另 `.menu` 有一处轻度 blur，属浮层非滚动区，保留） |
| D16 | 响应式断点：`≤1099px` 单栏/侧导航横排/目录对单列/隐藏表头（表格仍可滚动查看）、`≤640px` 进一步压缩 | 决策 1：1366×768 硬性验收、1024 单栏可滚动、无横向溢出 | `smoke_layout.py` 12/12：1280/1366/1024 × 四页签 `scrollWidth<=clientWidth` 且无越界元素 |
| D17 | 测试与截图脚本用 **Python Playwright + 仓库自带便携 Chromium**（`installer/vendor/chromium/chrome.exe`），不新增 Node 测试依赖 | 环境已有 Playwright 1.66；端口与数据隔离（`FTP_TRANSFER_DATA_DIR=D:\AI\99-temp\shot-data`）不碰真实 `data/` | `web-next/e2e/` 下 6 个脚本；演示数据由 `demo_data.py` 生成 |
| D18 | 截图全部用新前端 + 隔离演示数据重拍（19 张同名覆盖 `docs/screenshots/`） | 交付物 9 要求；旧截图是旧界面 | 截图 01–19；`shoot_screenshots.py` 可重跑 |
| D19 | 发现并修复的旧前端缺陷：`web/index.html` 同步设置弹窗与定时任务表单共用 `id="sf-close"` 导致前者关闭按钮无效；旧 `web/` 仅改这一处 id/JS 绑定与 README/截图（提交 `5ba940e`），业务与结构未动 | 不影响回滚；同类问题新前端用统一 Modal 规避 | 记录在 frontend-contract §8 |
| D20 | 未做暗色模式；在 `:root` 令牌 + `color-scheme` 保留扩展位 | 决策 6 | — |
| D21 | 旧 `web/` 保留 + tag `web-legacy-v2.8.0` 固定基线；分支 `legacy/tk-v2.8.0` 保留最后含 Tk 版 | 决策 2 + 用户要求保留 TK | 均已推送远端 |

## 不确定项 / 保守处理
- `recent_paths`（右键最近路径）只在后端通过原生对话框选择路径时被记录；演示数据为空时右键不弹菜单（与旧版一致）。新前端代码路径与旧版相同（`recent_paths.source/dest` → `set_var name=...`）。
- `sched_form` / 定时任务保存会真实写 Windows 计划任务；冒烟只验证打开/预填/命令预览/取消，不在本机创建真实计划任务（避免污染系统）；逻辑与旧 app.js 逐字对齐。
- 测试真实 FTP/SFTP 连接、VSS、ACL 等后端功能不在前端验收范围（沿用后端既有测试）。
- Firefox 未实机安装验收（本机无 Firefox）；仅按现代浏览器特性实现（无 Chrome 专有 API）。
