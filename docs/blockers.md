# 阻塞与降级记录

## 结论：**无真正阻塞**（P0–P7 + P8 补完全部完成）。

P7 原列的「未做/降级」项已在 P8 逐项处理，下面如实记录结论与仍存在的边界：

| 项 | P7 状态 | P8 处理 / 现状 | 证据 |
|---|---|---|---|
| 传输页 KPI 总大小/失败/剩余时间 | 后端无字段，显示「—」 | 用现有字段补齐速度/剩余/扫描体积/已复制/失败/总文件数；总大小仅扫描阶段引擎上报时有值，其余仍「—」；不改后端 | `smoke_extra.py`：真实复制 3 文件 → 总文件数 3 / 已复制 3 / 失败 0；`decisions D13` |
| 拖放路径 | 仅实现+走查 | 合成 `DataTransfer`（与拖入同一 `getData` 路径）自动验证：源列表 `text/uri-list` 添加源、目录对输入框 `text/plain` 填路径 | `smoke_extra.py` `extra_drop_source_uri_list` / `extra_drop_pair_input_text` |
| 自绘 picker 回退 | 未触发 | 路由拦截 `/api/pick` 返回失败 → 回退弹窗打开/进入 `study-001`/选择当前目录写回 `dest_path` 全通过；原生 Tk 对话框本身未自动化（会阻塞系统模态） | `smoke_extra.py` picker 3 项 |
| 缩略图 | 演示数据无图片 | 演示数据新增 `preview.png`/`photo.jpg`；`/api/sync/thumb` 200 `image/png`，表格内 PNG/JPG `<img>` 均 naturalWidth>0 | `smoke_extra.py` 3 项 |
| 双向冲突人工选择 | 演示数据无冲突 | job2 双向新增 `conflict-case.dcm`（同 mtime 不同大小）；行内下拉出现并选 `l2r`，后端计划行 `choice=l2r` | `smoke_extra.py` 3 项 |
| 清理备份独有确认 | 仅弹窗 | 打开弹窗列出 `study-004/image-099.dcm` → 点「清理选中」→ 右端文件真实删除、左端不动 | `smoke_extra.py` 4 项 |
| 定时任务真实写入 Windows | 避免污染，未触发 | `smoke_sched_real.py` 用唯一临时名 `wb-selftest-*`：界面新建保存（0.5s）→ `schtasks /Query /XML` rc=0 → 刷新显示已注册 → 界面删除+确认模态 → 配置恢复 2 条、系统查询 rc≠0；`finally` 再次 `/Delete /F` 兜底；**过中发现并修复 `_HostSchedSink` 缺 `source_type/dest_type` 的既有缺陷（D22）** | `smoke_sched_real.py` **12/12**；`tests/test_host_sched_sink.py` |
| Firefox 实机 | 本机无 Firefox | 安装 Playwright Firefox 到本机缓存（不提交仓库）；四页签/1366 无横向溢出/草稿保护/同步对比与搜索/右键/同步设置三页签开关/维护按钮全过 | `smoke_firefox.py` **11/11**（基础可用，像素级仍只要求 Chromium/Edge） |
| C3 / 便携 Chromium 真窗口 | 未起窗口 | 真窗口启动并抓图：`--c3` 显示「WebView2 窗口」、`--portable` 显示「便携 Chromium」，均为新前端且 `/api/ping` 正常；窗口截图存 `docs/screenshots/20-shell-c3-window.png`、`21-shell-portable-window.png` | `capture_windows.py` / `capture_printwindow.py` |
| shadcn/ui CLI | 未用官方 CLI | 仍按 D3 本地模式（Radix Dialog + 自建组件） | 见 decisions D3 |
| `test_sync_acl.py::test_copy_permissions_copies_dacl` | 既有环境失败 | 未改；中文 Windows 下测例解析 `icacls` 输出为 `None` 报 TypeError，与本次改动无关 | 全量 pytest 仍只此 1 项失败 |
| 旧测试目录/真实 FTP/SFTP/VSS/ACL | 不在前端范围 | 沿用后端既有测试；未新增真实远端服务器验证 | — |
| Server 2016 / 无 WebView2 实机 | 本机 Win11 有 WebView2 | 选壳顺序由单测覆盖；新前端本身只需 Chromium/WebView2 现代内核 | `tests/test_shell_select.py` |
| 原生 `/api/pick` 系统对话框 | — | 未自动化点击系统对话框（会阻塞）；同旧版实现未改 | — |

补充：本机桌面在 P8 抓图时处于锁屏，`ImageGrab` 只能抓到锁屏壁纸，因此真实窗口改用 `PrintWindow(PW_RENDERFULLCONTENT)` 抓取（见 D26）；这是验证手段调整，不影响产品代码。

如后续环境变化（CI 缺少 Chromium 或 npm registry 不可达），构建产物已入库，`clone` 后无需联网即可打包；只有改前端源码才需要 `npm install`。
