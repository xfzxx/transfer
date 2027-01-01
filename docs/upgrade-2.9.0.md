# 2.9.0 传输增强说明

本版为传输页功能升级（同步页与既有传输路径保持兼容），新增以下能力：

| 功能 | 位置 | 说明 / 边界 |
|---|---|---|
| 传输预检（试运行） | 传输页 ⏱ 预检（试运行） | 只扫描并统计：待传/可跳过/未稳定/将覆盖/读取失败/目标剩余空间；不写状态库、不复制。**仅支持本地/共享源**，FTP 源提示直接开始传输 |
| 稳定文件检测 | 传输选项「稳定检测」分钟 | mtime 距今不足 N 分钟的文件本轮跳过（默认 0=关闭）；日志提示一次；下一轮自动补传；FTP 源拿不到 mtime/精度时不跳过 |
| 运行历史 | 传输页「运行历史」 | 每次传输/重传/手动同步结束追加一条 JSONL（`data/.ftp_transfer_history.jsonl`）；最多 1000 条 / 90 天；支持按类型/结果筛选与导出 CSV |
| 配置包导出/导入 | 设置 → 维护与诊断 | ZIP 含 FTP 配置、界面默认参数、定时任务、同步任务、传输方案；默认口令置空，可选含口令（明文，二次确认）；导入前自动备份到 `data/backups/`，导入后需重启程序 |
| 口令加密（DPAPI） | 配置存储 | `.ftp_transfer_config.json` 与同步任务里的 password 用 Windows DPAPI（当前用户）加密落盘；旧明文启动时自动迁移；换机器/换用户后需重填口令 |
| 限速与时间窗 | 传输选项「限速」「允许传输时段」 | 限速作用于 FTP 上传/下载（多线程共享一份令牌桶）；时间窗支持跨午夜，窗口外点开始会被拒绝，运行到窗口外自动暂停、回到窗口内自动继续 |
| 失败清单增强 | 传输页「失败清单」 | 后端按错误文本归类（磁盘满/认证/源不存在/占用/权限/网络/协议/其他），前端可筛选、导出 CSV；`retry_backoff` 可按任务设定重试退避秒列表（默认 1,3,9） |
| 传输方案模板 | 传输页「传输方案」 | 保存/套用/删除当前传输页设置（源列表、目标、模式、过滤、线程、稳定/限速/时间窗/退避等）；与定时任务参数共用同一白名单 |

## 新变量 / 参数 / 接口

- 新传输变量（快照 `vars`、任务参数、UX 状态）：`min_file_age_min`、`speed_limit_kbps`、`window_start`、`window_end`、`retry_backoff`。
- 新语义动作：`preflight_start`、`preflight_cancel`、`preset_save`、`preset_apply`、`preset_delete`、`history_clear`。
- 新 HTTP：`GET /api/history`、`GET /api/config/export?secrets=0|1`、`POST /api/config/import`。
- 新模块：`transfer_policy.py`、`secure_store.py`、`run_history.py`、`transfer_presets.py`、`config_pack.py`、`transfer_preflight.py`。

## 测试

- `tests/test_transfer_upgrade.py`：策略函数/限速/DPAPI/历史/方案/预检/配置包。
- 既有冒烟：`smoke_p1` 20/20、`smoke_p2_p6` 32/32、`smoke_layout` 12/12。
- 全量 pytest：375 passed / 4 skipped / 1 既有 ACL 环境失败。
