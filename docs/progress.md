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

## 未完成 / 待人工现场验收
- C3（WebView2 真窗口）与 `--portable` 真机启动新前端的肉眼走查（内核同上，已用打包 exe 的 `--c4` 验证静态加载；便携 Chromium 已通过 Playwright 同二进制验收）。
- Firefox 基本可用手工验收。
- 定时任务在真机上的“保存/删除注册到 Windows 计划任务”人工触发一次（脚本刻意未触发，避免污染本机计划任务）。
- 旧 `web/` 保留可回滚，Tk 删除/退役未做（按计划仅封存）。
