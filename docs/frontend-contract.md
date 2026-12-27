# 旧前端契约与隐性行为清单（P0 冻结）

> 来源：`web/index.html`（838 行）、`web/app.css`（486 行）、`web/app.js`（3231 行）、`web_app.py`（WebBridge / Handler）。
> 冻结基线：git tag `web-legacy-v2.8.0`（旧 `web/` 一字不动，保留可一键回滚）。
> 新前端（`web-next/`）只通过 `src/api.ts` 访问下列契约；路径 / 方法 / 参数名 / JSON 字段 / SSE 帧格式 / 语义动作名均不改。

## 1. HTTP 端点（由 `web_app.py` Handler 冻结）

| 方法 | 路径 | 用途 / 请求 | 响应（关键字段） |
|---|---|---|---|
| GET | `/api/state` | 全量界面快照 | `{title, geometry, vars, widgets, source_list, ftp_profiles, ftp_active, ranges, version, runtime, recent_paths, last_run, last_run_text, data_dir, messages, sync}` |
| GET | `/api/events` | SSE 推送；**无名 `data:` 帧**，每帧是一份完整快照 JSON；无变化时 `: ping` 心跳 | `text/event-stream` |
| POST | `/api/invoke` | `{action, target?, value?, name?, payload?, path?, index?, indices?}` | 信封 `{ok:true, result}` 或 `{ok:false, error}` |
| POST | `/api/dialog` | 回答后端弹框 `{id, answer}` | `{ok:true}` |
| POST | `/api/pick` | 原生文件/目录对话框 `{kind, initial}`（kind: `source-file`/`source-dir`/`dest`/`dest2`/`logdir`）；阻塞到用户关框 | `{ok, path, cancelled}` 或 `{ok:false, error}` → 失败时前端须退回自绘 picker |
| GET | `/api/fs?path=..[&files=1]` | 自绘 picker 列目录（`files=1` 才列文件） | `{path, parent, dirs[, files]}` 或 `{ok:false, error}` |
| GET | `/api/fs/drives` | 盘符列表 | `["C:\\", ...]` |
| GET | `/api/ftp?path=..` | 真连远端列目录（FTP 远程浏览器） | `{path, parent, dirs, files:[{name,size}]}` 或 `{ok:false,error}` |
| POST | `/api/ftp/test` | `{host,port,user,password,remote_dir}` 纯网络测试 | `{ok, message}` |
| POST | `/api/sftp/test` | 同上 + `compress` | `{ok, message}` |
| POST | `/api/settings/save` | `{values:{key:value,...}}` 草稿一次保存 | `{ok, persisted, errors?}`（失败 `errors` 逐键给中文；`persisted:false` 表示仅本次生效写盘失败） |
| GET | `/api/failed?limit=200` | 最近失败条目 | `{ok, items:[{name, at, src, error}]}` |
| GET | `/api/last_run` | 上次无头任务结果 | 同 `last_run` |
| GET | `/api/sync/plan?offset=&limit=&category=&hide_equal=1` | 分页计划行（`limit` 旧版每页 5000） | `{ok, total, rows:[{pair_id, rel, l_size, l_mtime, r_size, r_mtime, category, category_label, action, action_label, status, error, reason, can_resolve, choice, l_exists, r_exists}]}` |
| GET | `/api/sync/thumb?pair_id=&side=left\|right&rel=` | 图片缩略图（失败时 img onerror 移除） | 图片二进制 |
| GET | `/api/diagnostics.zip` | 诊断包下载（服务端 attachment） | zip |
| POST | `/api/open_folder` | `{which:"data"\|"log"}` 打开目录 | `{ok}` / `{ok:false,error}` |
| POST | `/api/quit` | 退出程序（后端异步收尾，可能先关服务） | `{ok:true}` |
| POST | `/api/hello` / `/api/bye` | 页面存活报到/告别 `{client}`；`bye` 用 `navigator.sendBeacon("/api/bye", CLIENT_ID)` 裸字符串 | `{ok:true}` |
| GET | `/api/ping` | 第二实例探活 `{ok, app:"transfer", version, mode, port}` | JSON |
| GET | `/api/dialog` | 后端口径的对话（旧版保留在路由表） | — |
| GET | `/`、`/static/*` | `WEB_DIR/index.html` 与 `WEB_DIR/<rel>` 静态文件（防目录穿越） | 文件 |

## 2. `/api/invoke` 动作（TS 常量表 + 运行时校验，禁止拼错静默失败）

- 动作 `INVOKE_ACTIONS = click | invoke | set_var | select_list | semantic`
  - `click`/`invoke`：`target` = 后端控件名（调用其 command）。
  - `set_var`：写 Tk 变量；`{target?, name?, value}`（旧代码两种都出现过：传输页用 `target`，最近路径用 `name`）。
  - `select_list`：`{target, index}` 或 `{target, indices:[...]}`（源列表多选用 indices）。
  - `semantic`：`{name, payload}`；后端 `payload = req.payload or req`（**payload 为空对象 `{}` 是 falsy，会退回整个信封**；新前端对无参语义动作统一发 `payload:{}`，依赖后端既有兜底，不改变行为）。
- 后端 `_semantic` 全部动作名（38 个，`src/api.ts::SEMANTIC` 常量表）：
  `add_source, add_source_text, remove_source, source_move_up, source_move_down, source_dedupe, clear_log, reset_syncpoint, export_log, export_log_text, refresh_sched, sched_reload, profile_new, profile_edit, profile_delete, profile_set_active, sched_form, sched_save, sched_delete, sched_copy_cmd, sync_pair_save, sync_plan_page, sync_export_plan, sync_cleanup_preview, sync_cleanup_confirm, sync_conflict_choice, sync_custom_rules_save, sync_job_select, sync_job_new, sync_job_save_as, sync_job_delete, sync_browse_dirs, sync_swap_pair, sync_job_rename, sync_job_import_ffs, sync_job_export_ffs, sync_exclude_rel, sync_file_action`
- 语义返回（历史行为，不能只看信封 `ok`）：`semantic()` 取 `j.result !== undefined ? j.result : j`；如 `sched_save` 成功 `{ok:true}`、失败 `{ok:false,error}`。

### 载荷形状（从旧 app.js 逐字抄录）
- `add_source`: `{path}`；`add_source_text`: `{path, share?}`（共享入口 `share:true`）
- `profile_new/profile_edit`: `{name, host, port, user, password, remote_dir, tls_mode, allow_selfsigned, compress}`
- `sched_form`: `{mode:"new"|"edit"|"sync", sync_job}` → `{initial, params, types:[[code,label]], day_codes, preview}`
- `sched_save`: `{type, time, days, every_hours, date, name, initial, params}`
- `sync_pair_save`: `{id, left:{kind,path,profile}, right:{kind,path,profile}, include_patterns, exclude_patterns}`
- `sync_browse_dirs`: `{kind, profile, path}` → `{ok, path, parent, dirs}`
- `sync_swap_pair`: `{pair_id}`；`sync_job_select/delete/rename`: `{job_id[, name]}`；`sync_job_new/save_as`: `{name}`；`sync_job_import_ffs/export_ffs`: `{path[, job_id]}`
- `sync_conflict_choice`: `{pair_id, rel, choice:"l2r"|"r2l"|"both"|"skip"}`
- `sync_exclude_rel`: `{pair_id, rel}`；`sync_file_action`: `{action:"copy"|"reveal"|"open"|"command", pair_id, side:"left"|"right", rel[, command]}`
- `sync_cleanup_confirm`: `{targets:[{pair_id, rel}]}`；`sync_custom_rules_save`: `{rules:{left_only,right_only,left_newer,right_newer,conflict}}`
- `sync_export_plan`: `{}` → `{ok, text, filename}`（前端 Blob 下载 CSV）

## 3. 变量（`snapshot.vars`，46 个）

`source_type, dest_path, dest_type, multi_dest, dest_path2, transfer_mode, file_filter, flatten, thread_count, log_level, log_export_dir, ftp_timeout, retry_count, reconnect_count, db_keep_days, purge_overwrites, date_template,`
`sync_variant, sync_compare, sync_tolerance, sync_threads, sync_allow_delete, sync_delete_mode, sync_empty_dirs, sync_version_keep_days, sync_version_keep_max, sync_version_keep_min, sync_version_naming, sync_version_dir, sync_verify_copied_files, sync_detect_moves, sync_background_priority, sync_cancel_on_error, sync_lock_directories, sync_custom_use_changes, sync_vss, sync_copy_permissions, sync_long_paths, sync_symlink_mode, sync_file_filter, sync_include_patterns, sync_exclude_patterns, sync_min_size_kb, sync_max_size_kb, sync_min_age_days, sync_max_age_days`

- 仅 **设置页 7 项 + purge_overwrites** 走「草稿」（旧 `data-draft`）：`log_level, log_export_dir, thread_count, ftp_timeout, retry_count, reconnect_count, db_keep_days, purge_overwrites`；其余 `set_var` 即时生效。
- `ranges` 给数值控件合法区间来源（`thread_count/ftp_timeout/retry_count/reconnect_count/db_keep_days`），前端不写死。

## 4. 控件模型（`snapshot.widgets`）使用点

- 列表：`source_listbox{items, selection(number|number[]|null)}`（多选）、`profile_listbox`（标量）、`sched_listbox`（标量）、`sync_pairs_list`（数组，可多选用于编辑/删除选中）。
- 按钮：`start_btn, pause_btn, stop_btn, retry_btn, export_log_btn, purge_btn, sched_toggle_btn, sched_banner_btn`—— `state` 含 `disabled` 即禁用；`text` 动态文案（暂停/继续、启用/停用、开始传输等）必须从模型取，不写死。
- 文本：`log_text.text`（全量日志）、`speed_label.text`、`sync_label.text`、`sched_banner_label.text`、`sched_detail.text`、`sched_cmd_text.text`、`sched_hint.text`、`profile_summary.text`。
- `progress.opts = {mode:"determinate"|"indeterminate", value, maximum}`。

## 5. `snapshot.sync` 字段（同步页）

`status, message, text, stale, plan_valid, plan{job_token, created_at, total, counts, actions, elapsed_s, dirs_to_create, dirs_to_delete}, plan_rev, result{status,copied,deleted,renamed,skipped,failed,bytes_done}, progress{phase,side,files,total,done,current,bytes,bytes_done,bytes_total}, pairs[], can_compare, can_start, can_stop, can_edit, can_cleanup, realtime, can_realtime, cleanup_items[], cleanup_total, variant, custom_rules, jobs[{id,name,pairs,variant,active}], active_job, log[]`。
- 计划行加载：`key = plan.job_token + "|" + plan.created_at`；key 变 → 重置（分类/排序/折叠/搜索/只看差异=true）并重新拉；`status` 变 → 非 `comparing/running/stopping` 且 key 存在则重拉；`plan_rev` 变 → 重拉；运行中且 `loaded<=3000` 每 250ms 重拉。
- 首屏规则：`maxRows` = 分类 equal 3000；分类或只看差异 5000；否则 3000；「加载更多」步长 equal 3000 / 分类或差异 50000 / 否则 3000。
- 分类 chips：全部 / 差异（diff=true 表示 `diffOnly && category===""`）/ 9 个非 equal 分类 / 相同；点击 `category=key; diffOnly = key==="" && c.diff` 并重拉。
- 排序：name/left/right/status 升降；树结构 `pair → 目录 → 文件`，多目录对才显示 pair 行；折叠 key `pair:<pid>` / `<pid>:<相对目录>`。
- 进度百分比 / 子文案口径照旧 `renderSync`（baseline/files|done/bytes；comparing 的 scan/sort/classify；done/partial=100%）。

## 6. 隐性行为（必须保留）

1. **设置草稿保护**：改动先入 `drafts`（不立即 set_var）；键存在草稿时**所有同键控件**忽略快照刷新；保存走 `/api/settings/save`；成功后清草稿并立即拉一次 `/api/state`；`persisted:false` 时 toast + 持久 notice；失败逐键 `errors` 标红并保留草稿；`放弃改动` 清草稿；有草稿时 `beforeunload` 拦截离开、`退出程序` 先确认、设置页签显示未保存圆点。
2. **toast 2.5s 不被连接状态覆盖**：通知 2.5 秒自动消失；连接状态徽章与 toast 分离，`setConnected` 不影响 toast；错误/警告通知额外保留在顶部 notice（手动「知道了」关闭）；后端 `messages` 里非 `needs_answer` 的每条按 id 只提示一次。
3. **logClearedTo 增量渲染**：日志正文 = `log_text.slice(clearedTo)`；当全量日志长度 < clearedTo（后端清空/变短）自动归零；筛选（关键字 + 只看错误正则 `/失败|错误|异常|警告|error|fail|exception/i`）只作用于显示；「清屏」调 `clear_log` 语义并归零截断点；「导出日志」调 `export_log_text` 取完整正文（未清空前）——筛选不影响导出。
4. **SSE 断开回退轮询**：优先 `EventSource('/api/events')` 无名 message 帧整份快照替换 + 坏帧丢弃；`onerror` 且 `readyState===2` 置断开；独立 5 秒定时器仅在 `!eventSource || readyState!==1` 时 `tick()`；`tick()` 单飞（in-flight 不重入）；初始 `tick()` 一次；`beforeunload` 与页面关闭发 `bye`，打开发 `hello`，`CLIENT_ID` 每页随机、不用 sessionStorage（复制标签页不能共享）。
5. **后端弹框**：`messages` 中第一条 `needs_answer && answer===null` 显示模态；按钮标签 `askyesno/askquestion→[是,否]`、`askokcancel→[确定,取消]`、`askretrycancel→[重试,取消]`；**Esc / 遮罩不可静默关闭**（后端在等答复）；应答 `POST /api/dialog {id,answer}`；同一条已显示时不重置输入。
6. **目录选择双路**：先 `POST /api/pick`；`ok!==true` 或请求异常 → 自绘 picker（列盘符/目录/文件，files 仅 `source-file`）；`dest2` 选中后自动 `multi_dest=true`；`source-*` 是**追加**源不是覆盖。
7. **FTP 远程浏览**：源类型 ftp 时「浏览」→ FTP picker；目标类型 ftp 时浏览 → FTP picker；起始路径取 `ftp://host/dir` 中 `/dir`；选中拼 `ftp://<当前激活配置 host><path>`；源则 set_var + add_source，目标 set_var dest_path；FTP picker 内「FTP 设置」关闭后打开当前激活配置编辑。
8. **FTP 编辑器**：编辑时名称只读；保存错误显示在弹窗内不关窗；Enter 在文本框内保存；测试 FTP/SFTP 结果写提示行；`⚙` 打开**当前激活**配置（先 select_list 对应行，避免旧选中偏差）。
9. **源「浏览」三分路**：本地 → 三项菜单（选择文件…/选择文件夹…/手动输入路径…）；FTP → 远程 picker；共享 → 单行文本输入（提示语含 UNC 示例，`share:true`）。
10. **定时任务**：`sched_form` 动态 types/days；按类型只显示对应输入组（daily 时间；weekly 星期+时间；hourly 间隔+时间；once 日期+时间）；`sched_save` 错误显示在表单 hint 不关窗；删除作用于列表选中项且先 select_list（二次确认由后端 askyesno 走前端模态）；「复制命令」先写剪贴板再调 `sched_copy_cmd`（补日志）；「定时同步…」打开 `mode=sync` 表单初值为当前同步任务名。
11. **同步任务管理**：切换（非当前项显示）/ 重命名（askText）/ 删除（仅多个任务时显示、confirm）/ 新建任务 / 导入 FFS XML / 导出当前 FFS XML / 关闭；`至少保留一个任务`。
12. **目录对**：卡片左蓝条右绿条、圆形交换（不二次确认，旧行为）/ 顶部「交换左右」按钮（有 confirm）；编辑/删除先 `select_list` 当前卡片索引；`添加目录对` 默认右端 kind = 有 FTP 配置则 ftp 否则 local；远端端 profile 首次默认选第一个配置；保存错误显示在表单 hint。
13. **同步设置弹窗**：三页签（同步/过滤/高级）切换显示；所有字段 `set_var` 即时写入；关闭 = 标题栏关闭 / 底部「知道了」；旧版因 `sf-close` id 重复导致标题关闭失效，已在旧 `web/` 修复（改名 `sf-sync-close`），新前端用统一 Modal 关闭。
14. **自定义规则**：五种分类桶 × 六种动作（`none/copy_l2r/copy_r2l/delete_l/delete_r/skip`），当前值取 `sync.custom_rules`，缺省 `skip`；保存失败 toast。
15. **清理备份独有**：只列出 `sync.cleanup_items`（前 N 项），全选/全不选、逐项勾选、确认 `targets:[{pair_id,rel}]`；未勾选提示；`cleanup_total` 大于列表时提示可分批清理。
16. **同步任务日志**：`sync.log[]` 整段显示，追加时滚到底；折叠/展开。

## 7. 事件、键盘、焦点、拖放、右键菜单（P0 补充要求 A）

### 事件监听（旧 app.js 全部）
`DOMContentLoaded, click, change, input, keydown, contextmenu, dragenter, dragover, dragleave, drop, pagehide, beforeunload, window focus? (无), EventSource.onmessage/onerror, 弹窗按钮 click, 列表 li onclick/ondblclick, 菜单 button onclick`。

### 键盘快捷键与焦点
- **Ctrl/Cmd+S**：仅当设置页激活时 `preventDefault` 并保存草稿；其他页不拦截浏览器保存。
- **Escape**：依次关闭最上层：`ask-text` → `sched-form` → `profile-form` → `ftp-picker` → `picker` → `src-menu`；再次为隐藏最近路径/右键菜单（点击外部关闭）；**`#dialog`（后端待答）不可 Esc 关闭**。
- **Enter**：FTP 编辑表单各输入框 → 保存；自绘 picker 路径框 → 转到；FTP picker 路径框 → 加载；ask-text 输入框 → 确认（Escape 取消）；`at-close` 取消。
- **焦点**：打开 FTP 表单：新建聚焦名称、编辑聚焦服务器地址；定时任务表单聚焦任务名；askText 聚焦输入框；目录对编辑/新增不强制；模态打开后焦点留在弹窗内（Radix Dialog 焦点陷阱；新前端统一用 Radix Dialog，`onOpenAutoFocus` 对通用 Modal 关闭自动聚焦，FTP/Ask/定时任务手动 autoFocus 到指定字段保持一致）。
- **双击**：FTP 配置列表项 = 选中后打开编辑；FTP 远程浏览器目录/文件列表文件双击 = 选中并确认；源列表无双击；同步计划行无双击。

### 右键菜单
- **源列表**：`contextmenu` 弹「最近用过的源路径」菜单（`state.recent_paths.source`）→ 点选 `set_var name=source_path value=路径`（旧行为不弹对话框，直接写变量）。
- **目标输入框**：同上，`recent_paths.dest` → `set_var name=dest_path`。
- **同步计划文件行**（`tr.ffs-file-row`）：
  1. 排除此文件 → `sync_exclude_rel {pair_id, rel}` 成功 toast「已排除，请重新对比」并重拉计划；
  2. 复制完整路径 → `sync_file_action action=copy`（side 由行 `l_size` 是否有值决定 left/right）→ 写剪贴板（失败 toast）；
  3. 打开所在文件夹 → `action=reveal`；
  4. 用默认程序打开 → `action=open`；
  5. 运行外部程序… → askText（提示宏 `%file% %dir% %name% %rel% %side% %pair%`）→ `action=command, command` → 成功 toast「已启动外部程序」。
- 点击任意处/Esc 关闭右键菜单与最近路径菜单；右键菜单不冒泡到浏览器原生菜单。

### 拖放（路径）
- 工具函数：`text/uri-list` 或 `text/plain`；多行分隔、忽略 `#` 注释；`file://` URI 转 Windows 路径（UNC `file://host/share` → `\\host\share`）。
- **源列表**：拖入有效路径 → 逐个 `add_source_text {path}`（静默，失败 toast 错误）；空路径 toast「浏览器拿不到文件夹完整路径；请拖路径文本，或用「浏览…」选择文件夹」。
- **目录对卡片区**：拖入路径 → 打开「添加目录对」表单，左端 local = 第一个路径，右端 local 空。
- **目录对表单左/右路径输入框**：`dragover` 标记 `.is-drop`；`drop` 取 `text/plain`，若匹配盘符/UNC/`/` 开头则写入输入框并把该端 kind 置 local；否则 toast 提示用「浏览…」或粘贴。
- 高亮类 `.is-drop` 在 dragleave/drop 清除。

### 其它交互细节
- 源列表多选：单击单选；Ctrl/Cmd 点切换；Shift 点连续区间；发送 `indices` 数组；普通点击不发 Ctrl 键。FTP 列表与定时任务列表为单选，发送 `index`。
- 目标「浏览」按 `dest_type` 分叉；`dest2` 无 FTP 分叉。
- 速率/进度文本：暂停/继续按钮文字、启/停文字必须随模型更新。
- 滚动：日志在底部时新内容自动滚到底；同步任务日志同样；计划表重载保留旧滚动态（新实现由虚拟列表自身保持，切分类/搜索时回到顶部）。
- 旧版 `alt`：`log-err-only` 复选框筛选只影响显示；`recents` 输入框 `datalist#recent-dest` 由 `recent_paths.dest` 填充。

## 8. 旧前端 DOM 参考（仅作回归对照，不要求新前端保留）
- 弹窗 id：`picker, profile-form, ftp-picker, sched-form, ask-text, dialog, sync-pair-form, sync-cleanup-form, sync-rules-form, sync-remote-browser, sync-jobs-form, sync-filter-form`
- 交互控件 id：见 `web/index.html`；`data-click` 17 个：`start_btn, stop_btn, pause_btn, retry_btn, export_log_btn, purge_btn, sched_toggle_btn, sched_banner_btn, sync_sched_btn, sync_realtime_btn, sync_remove_pair_btn, sync_compare_btn, sync_start_btn, sync_stop_btn, sync_reset_btn, sync_prev_page_btn, sync_next_page_btn`（后两个隐藏按钮未绑定，保留不迁移）。
- 语义 `data-semantic` HTML 绑定 6 个：`remove_source, source_move_up, source_move_down, source_dedupe, clear_log, refresh_sched`。
- 旧版已修复缺陷：`sf-close` 重复 id（定时任务表单与同步设置弹窗共用，导致同步设置标题栏关闭无效），修复见提交 `5ba940e`。
