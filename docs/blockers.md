# 阻塞与降级记录

## 结论：**无真正阻塞**（P0–P7 全部完成）。

以下为非阻塞的环境限制 / 保守降级 / 未覆盖项，如实记录：

| 项 | 情况 | 保守处理 |
|---|---|---|
| shadcn/ui CLI | 未使用官方 CLI 生成组件（避免在线拉取/生成大量文件，且默认尺寸不符合 32px 高密度要求） | 采用同源模式：本地 `src/ui.tsx` + Radix Dialog；视觉/交互按设计令牌实现（见 decisions D3） |
| 传输页统计字段 | 后端 `/api/state` 的传输进度仅提供 `progress.opts.value/maximum/mode`、`speed_label.text`、`sync_label.text`、`thread_count`、`transfer_mode`；没有总大小、失败数、剩余时间字段 | KPI 只显示真实字段，未知项显示「—」；不改后端、不编造（decisions D13） |
| `recent_paths` 演示数据 | 只有通过原生对话框选择路径时后端才记录最近路径；脚本生成的演示数据 `recent_paths` 为空，右键源列表不弹菜单 | 与旧版一致（旧 `popupRecent` 同样在空列表时直接 return）；代码路径保留，冒烟断言兼容空列表 |
| 真实定时任务写入 | `sched_save/sched_delete` 会实际调用 Windows 计划任务；冒烟直接运行会污染本机 | 冒烟验证「打开/预填/命令预览/取消」与表单字段，未触发真实注册/删除；逻辑逐字对齐旧前端，需现场人工点「保存」验收一次 |
| Firefox 验收 | 本机未安装 Firefox | 代码不使用 Chrome 专有 API（CSS `backdrop-filter` 在 Firefox 支持，`color-scheme` 等均标准）；仅完成 Edge/Chromium 像素级验收，Firefox 基本可用性待人工过一眼 |
| 旧测试 `test_sync_acl.py::test_copy_permissions_copies_dacl` | 本机中文 Windows 下测例解码 `icacls` 输出为 `None` 报 `TypeError`（既有环境问题，与前端重构无关，改动前就失败） | 未修改该测试；全量 pytest 记为 358 passed / 4 skipped / 1 已知失败 |
| 真实 WebView2（C3）/ 便携 Chromium（--portable）界面验收 | 新前端在 Playwright Chromium 159（与便携版同内核）完成像素级验收；C3 未起真窗口跑（同一前端同一 WebView2/Chromium 内核） | 打包 exe 已实测 `--c4` 默认加载新前端；便携 Chromium 验收等内核 |
| Server 2016 / 无 WebView2 实机 | 本机 Win11 有 WebView2，无法模拟无 WebView2 环境 | 选壳逻辑由单元测试覆盖；新前端本身不依赖 WebView2（C4/便携均可） |
| 浏览器测试入口 | 新前端 e2e 依赖 Python playwright（环境已装）；未写入 pytest 套件（避免 CI 无浏览器依赖失败） | 独立脚本 `web-next/e2e/smoke_*.py`，可手工/CI 可选运行 |

如后续环境变化（例如 CI 缺少 Chromium 或 npm registry 不可达），构建产物已入库，`clone` 后无需联网即可打包；只有改前端源码才需要 `npm install`。
