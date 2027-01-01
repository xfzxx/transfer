# 2.9.1 说明：无头同步历史 + 按历史重传失败项

本版在 2.9.0 的「运行历史」基础上补齐两件事：

## 1. `--run-sync` 接入运行历史

- `--run-sync <任务名>` 与 `--run-sync-file <json/xml>` 每次真实执行结束（成功/部分失败/失败/已停止）都会写一条
  `kind=sync`、`trigger=headless` 的历史记录（`data/.ftp_transfer_history.jsonl`）。
- 记录字段：`id`（记录唯一标识）、`job_id`（同步任务 id）、`task`（任务名）、`sources`（目录对数）、
  `copied` / `skipped` / `failed`、`elapsed_s`、`summary`、`failed_items`（失败项 `{pair_id, rel, error}`，
  最多保留 500 条，超出 `failed_truncated=true`）。
- 同步任务不存在 / 起不来 / 执行抛异常也会写一条 `status=failed` 记录（`failed_items` 为空）；因已有任务在运行
  而让路（退出码 2）不写历史，避免刷屏。
- 手动同步（同步页「同步」）、`--run-sync`、「按历史重传」统一走 `run_history.append_sync_result()`，口径一致。

## 2. 按历史重传失败项

- 同步历史记录保存失败项明细后，支持只重传这些失败项（不会重新跑整个计划）：
  - **运行历史弹窗**：`sync` 记录里 `failed_items` 非空的记录新增「重传失败项 (N)」按钮
    （悬停可看前几条失败原因；没有明细的旧记录显示「无明细」）。
  - **同步页**：上次执行有失败时，结果行出现「按历史重传失败项」按钮，自动取当前任务最近一条带失败明细的记录。
  - 同步页任务栏新增「运行历史」入口。
- 点击后二次确认 → 后端语义动作 `sync_retry_history`：
  - 按记录里的 `job_id`（旧记录回退 `task` 名称）定位同步任务，必要时切换到该任务；
  - 用当前任务设置重新扫描对比 → 只挑出历史失败项 `(pair_id, rel)` 对应的当前可执行动作
    （复制/删除/改名/保留两份）→ 构造只含这些项的计划执行；
  - 支持停止；运行中走正常状态/进度/日志（状态栏可见），结束后写一条 `trigger=retry` 的历史；
  - 重传前的旧计划标记为失效（需重新「对比」才能再整体同步）。
  - 失败项当前已不需要处理（已修复/已删除/变成手动冲突）时给出提示并不执行。

## 新接口 / 数据

- 语义动作：`sync_retry_history`（payload：`{id}` 指定历史记录，或空对象取当前任务最近一条失败记录）。
- 运行历史记录新增字段：`id`、`job_id`、`failed_items`、`failed_truncated`（旧记录读取时自动补空值，向后兼容）。
- 前端：`SEMANTIC.syncRetryHistory`；运行历史弹窗新增「操作」列与重传确认；同步页结果行新增重传按钮与「运行历史」按钮。

## 测试

- `tests/test_sync_history_retry.py`：历史字段/查找；`--run-sync` 成功与失败写历史；
  手动同步失败 → 历史带 `failed_items` → 按历史只重传失败项（成功项不重做，写 `trigger=retry` 历史）。
- `web-next/e2e/smoke_sync_history_retry.py`：真实浏览器里制造失败项 → 对比/同步 → 同步页运行历史 →
  「重传失败项」→ 确认 → 只重传该项并写历史（15/15）。
- 回归：pytest 379 passed / 4 skipped / 1 既有 ACL 环境失败；smoke_p1 20/20、smoke_p2_p6 32/32、布局 12/12。
