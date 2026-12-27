# transfer 同步功能设计（FreeFileSync 式）

- 状态：设计草案 v1，2026-12-25；**一期已按本文实现**（实现记录与偏差见 §13）
- 基线：`main` @ `0474e9e`，APP_VERSION 2.6.1
- 代码基线验证：2026-12-25 实跑 `pytest -q` → **151 passed**
- 本文只出方案，不含代码改动

---

## 0. 已确认的决策

| 项 | 决定 |
|---|---|
| 用途 | 备份/镜像 + 双向同步都要；不缩小验收范围，分三阶段交付、每阶段可独立验收使用 |
| 两端 | 本地磁盘/UNC 共享 + FTP/FTPS（一期）；SFTP 二期（`paramiko`）；云盘不做；**FTP↔FTP 不支持**，至少一端是本地 |
| 界面 | 新增独立「同步」页（传输 / 设置 / 定时任务之后的第四页），现有传输页行为不动 |
| 删除 | 默认不删；显式开启，删前确认，被删/被覆盖的文件进**版本目录** |
| 比较 | 默认时间+大小；内容哈希可选；时间容差可配。FTP 端内容比较要读远端文件（默认不选，手动选了接受慢） |
| 备份型语义 | 源删 → 备份留；备份删 → 从源补回；备份端修改 → 被源覆盖（旧版入版本目录）；另提供显式「清理备份独有文件」 |
| 双向 | 按 FreeFileSync 标准做：谁改传谁；一端删除且另一端未改 → 传播删除；两端都改 → 冲突必须人工选（左→右 / 右→左 / 保留两份 / 跳过）。删除传播同样受「默认关闭 + 版本目录」约束 |
| 参考来源 | FreeFileSync（GPLv3，只借鉴行为不抄代码）、rclone（MIT，借鉴安全设计）、Unison（GPLv3，状态库思路）；运行期只加成熟组件：`watchdog`（APACHE-2.0，三期）、`paramiko`（LGPL-2.1，二期），测试用 `pyftpdlib`（MIT） |

> 「按正常的做」按 FreeFileSync 标准双向语义理解，写进 §3。若不对请指出来，改的是这一节。

---

## 1. 目标与非目标

### 1.1 做完之后用户看到什么

- 多一个「同步」页：左边是目录对列表（可加多对），中间是同步模式与选项，点「对比」出计划预览，
  点「开始同步」按计划执行；有进度、当前文件、速度、日志、失败统计。
- 备份型同步、镜像同步、更新同步（一期）；双向、自定义规则（二期）；
  实时同步、命名批处理任务、命令行、接入现有定时任务（三期）。
- 删除永远要用户显式开启并确认，被删/被覆盖的文件能在版本目录里找回来。

### 1.2 非目标

- 不抄 FreeFileSync 代码（GPLv3 与项目 MIT 不兼容；它是 C++/wxWidgets）。
- 不做云盘（Google Drive / OneDrive / Dropbox / S3…）、MTP 手机、macOS/Linux、商业版专属功能。
- 一期不引入任何新的运行期第三方依赖；`pyftpdlib` 只进 `requirements-dev.txt`。
- 不改现有传输页 / 设置页 / 定时任务页的既有行为。唯一共享改动是任务锁（见 §8.5）。
- 不支持 FTP↔FTP 目录对（页面保存时就拒绝）。

---

## 2. 术语

| 词 | 含义 |
|---|---|
| 目录对 pair | 左端（left）+ 右端（right）。备份/镜像/更新模式下左端是源，右端是备份/目标 |
| 同步任务 job | 一套设置 = 多对目录 + 模式 + 比较口径 + 选项 + 过滤。持久化成一个 JSON 对象 |
| 基线 baseline | 上次成功同步后两端文件的样子（大小/时间/精度，可选哈希），存 SQLite 的 `sync_state` 表 |
| 计划 plan | 一次「对比」得到的逐条结果：分类 + 将执行的动作 + 原因 |
| 运行 run | 执行计划 |
| 版本目录 | 各端根目录下的 `.transfer_versions\`，被覆盖/被删文件先移到那里 |
| `.part` / `.__transfer_tmp__` | 传输临时文件后缀/前缀，扫描时跳过（保留名） |

---

## 3. 同步语义

### 3.1 五种模式

| 模式（code） | 阶段 | 一句话 | 源端删除 | 目标端删除 | 目标端修改 |
|---|---|---|---|---|---|
| 备份 `backup` | 1 | 左→右；右端**永不因为左端删除而删** | 右端保留 | 从源端补回 | 被源端覆盖（旧版入版本） |
| 镜像 `mirror` | 1 | 把右端做成左端的精确副本；多余文件删除受 `allow_delete` 管控 | 删右（需 allow_delete） | 从源端补回 | 被源端覆盖 |
| 更新 `update` | 1 | 左→右只增改：不删右、不补回右端已删的、右端较新不覆盖 | 右端保留 | **不补回** | 保留 |
| 双向 `two-way` | 2 | 对称同步；冲突必须人工解决；删除传播需 allow_delete | 传播删除 | 传播删除 | 谁改传谁 |
| 自定义 `custom` | 2 | 按分类逐条指定动作（FreeFileSync 的 Custom 规则） | 按规则 | 按规则 | 按规则 |

说明：
- `backup` 是本项目预设（FreeFileSync 内置只有 Two way / Mirror / Update / Custom），
  它 =「镜像的复制行为 + 永不删除目标端独有文件 + 目标端缺失自动补回」。
  **右端比左端新时不覆盖右端**：保留右端原文件，把左端内容另存为
  `原名_YYYYMMDD.扩展名`（同日不同内容依次 `_1`、`_2`；同日已存在同内容副本则跳过）。
- FreeFileSync 的 Update 语义按官方手册：源删备份留；备份删了也不再复制回去（我们按同一口径）。
- 镜像关闭 `allow_delete` 时退化为备份型；备份型永远不删。

### 3.2 分类

对每个相对路径（两端并集）给出唯一分类：

| 分类 | 含义 |
|---|---|
| 相同 | 两端都有，按所选比较口径判为相同 |
| 仅左端（新） | 左有右无，基线里没有过（新文件） |
| 仅左端（右端曾删除） | 基线里两端都有过，现在右端没有 |
| 仅右端（新） | 右有左无，基线里没有过 |
| 仅右端（左端曾删除） | 基线里两端都有过，现在左端没有 |
| 左端较新 | 两端都有且不同；基线显示只有左端变过，或（无基线时）左端 mtime 更新 |
| 右端较新 | 对称 |
| 冲突 | 两端都有且不同但无法判断谁更新（mtime 相同/在容差内）；或基线显示两端都变过且内容不同；或双向下一端删除、另一端也改过 |
| 时间不可用 | 缺 mtime（FTP 服务器不给时间）且比较口径需要时间 |
| 错误 | 读不到 / 没权限 / 路径非法 |

判断规则见 §4.2。**比较口径**：

| 口径（code） | 判定 | 备注 |
|---|---|---|
| 时间+大小 `time_size`（默认） | 大小相等 且 mtime 差 ≤ 容差 | 精度兜底：任一端精度是 `min` → 有效容差至少 60s；`s` → 至少 1s |
| 内容 `content` | 两端 SHA-256 相等 | 每次都比；FTP 端流式读取远端（不落盘） |
| 仅大小 `size` | 大小相等 | 最快、最粗 |

- 容差 `mtime_tolerance_s` 默认 **2**（可配 0..3600）。
- 有基线时优先用基线判「谁变了」，不能只看 mtime（§4.2）。
- 非内容模式遇到「两端都变过」时按需算一次哈希：相等就判相同（避免假冲突），不等才是冲突。

### 3.3 动作表

记：`L→R` = 从左复制到右；`R→L` = 从右复制到左；`删R` = 把右端文件移到右端版本目录；
`删L` = 移到左端版本目录；「版本」= 覆盖前先把被覆盖的旧文件移到该端版本目录。

| 分类 | 备份（一期） | 镜像（一期） | 更新（一期） | 双向（二期） |
|---|---|---|---|---|
| 相同 | 无 | 无 | 无 | 无（刷新基线） |
| 仅左端（新） | L→R | L→R | L→R | L→R |
| 仅左端（右端曾删除） | L→R（补回） | L→R（补回） | **跳过**（不补回） | 右端删 → 删L（需 allow_delete）；左端也改过 → 冲突 |
| 仅右端（新） | 保留 | allow_delete ? 删R : 保留 | 保留 | R→L |
| 仅右端（左端曾删除） | 保留 | allow_delete ? 删R : 保留 | 保留 | 左端删 → 删R（需 allow_delete）；右端也改过 → 冲突 |
| 左端较新 | L→R | L→R | L→R | L→R |
| 右端较新 | **另存日期副本**（保留右端原文件） | L→R（源为准） | 跳过（不覆盖较新右端） | R→L |
| 冲突 | L→R（源为准） | L→R（源为准） | 跳过并报 | 必须人工选（见下） |
| 时间不可用 | L→R | L→R | 跳过并报 | 当冲突，人工 |
| 错误 | 跳过并报 | 跳过并报 | 跳过并报 | 跳过并报 |

- 所有「覆盖已有文件」的动作都带「版本」：先把目标端旧文件移到该端版本目录，再写新内容。
- 所有「删L/删R」只有在 `job.allow_delete = true` 时才会出现在计划里；否则该行显示「保留（删除未开启）」，不动数据。

**双向冲突的人工选项**（二期）：

| 选择 | 结果 |
|---|---|
| 左→右 | 右端变成左端内容；右端旧版进右端版本目录 |
| 右→左 | 左端变成右端内容；左端旧版进左端版本目录 |
| 保留两份 | 左端内容保留原名 `P`，右端内容另存为 `P.conflict-<YYYYMMDD-HHMMSS>`（同名规则用 `名字.conflict-时间戳.扩展名`），并把两份同步到两侧；旧版进版本目录 |
| 跳过 | 两边都不动，基线不动，下次对比仍是冲突 |

未解决的冲突行，开始同步时默认**跳过并计数**；界面提示「还有 N 条冲突未处理」。

### 3.4 删除保护（三条硬规则）

1. `allow_delete` 默认 **false**；要删除必须用户勾选「允许删除（镜像/双向）」。
2. 即使勾了，开始同步前还要一次明确确认：弹窗写清「本次将删除 X 项（左端 a / 右端 b），
   删除的文件先移到版本目录」。取消就不开始。
3. 任何删除/覆盖都是「先移进版本目录」。移版本失败 → 这一条失败、**原文件保留、不动数据**（fail-safe）。

另外：「清理备份独有文件」是单独按钮、单独预览、单独确认，不随同步自动做。

### 3.5 版本目录

- 位置：**各端根目录下** `.transfer_versions\<运行时间戳>\<相对路径>`；
  运行时间戳形如 `20261225-104500-<run_id>`，避免同秒撞名；重复路径追加 `-1`、`-2`。
  例：`D:\backup\.transfer_versions\20261225-104500-17\IM_0001.dcm`。
- 本地端：同卷 `os.replace` 移入（跨设备才退回复制+删除）。
- FTP 端：用 `RNFR`/`RNTO` 远端改名移入。**服务器不支持改名或改名失败 → 该条失败，绝不做「直接覆盖/直接删除」**。
- 覆盖流程：旧版移入版本目录 → 写新内容（本地用同目录临时文件 + `os.replace`；FTP 复用现有
  `.part` 原子上传）。写新失败时旧版仍在版本目录，目标路径缺失 = 下次对比会补回，不丢数据。
- 扫描时**跳过** `.transfer_versions` 目录、`*.part` 文件、`.__transfer_tmp__` 临时文件。
- 版本目录**永不自动清理**；界面只显示路径，清理由人手工做（二期可加保留期）。
- 占用空间：版本目录和正常文件一样占盘；一期不做自动空间预检（风险见 §11）。

### 3.6 清理备份独有文件

- 入口：「清理备份独有文件…」按钮（备份/镜像模式可用），必须在一次「对比」之后。
- 预览：列出所有「仅右端」条目（新 + 左端曾删除），按大小/时间排序，可勾选。
- 确认后只做一件事：把选中项移到**右端版本目录**；不写任何内容。
- 不自动运行、不影响基线（基线原本也没有这些行）。

### 3.7 过滤与空目录

- 一期：沿用现有「文件类型过滤」语法（如 `.dcm,.txt`），两端一致应用；
  自动排除 `.transfer_versions`、`*.part`、`.__transfer_tmp__*`（保留名，不提供关闭）。
- 二期：FreeFileSync 式 include/exclude 通配符（`*.tmp`、`/cache/` 等）与按大小/时间过滤。
- 空目录：`sync_empty_dirs`（默认 **开**）→ 源端空目录也在另一端创建。一期**不删除**空目录
  （镜像也不删）；二期的删除传播再处理空目录。

### 3.8 时间与 FTP 的特别说明

- FTP 的 `MLSD`/`MDTM` 是 UTC，精度到秒；`LIST` 兜底按本地时间解释、精度到分钟（现有解析逻辑）。
- FTP 上传**不保证**保留源 mtime（现有 `FTPHelper.upload_file` 不设远端时间）。因此：
  - 上传成功后立即回读目标（SIZE + MDTM，取不到 mtime 就留空）写进基线；
  - 下次对比先看基线：只要两端还是基线里的样子，就判「相同」，不会被服务器时间戳误导；
  - 没有基线（首次）且第一次比的是已有的 FTP 目标，mtime 差异可能把文件显示成「右端较新」；
    用户看预览决定即可。`update` 模式首次建议先选「内容」或「仅大小」。
- 基线里的 mtime 比较同样走容差和精度兜底；mtime 为 `None` 时基线只按大小判「没变」。

---

## 4. 比较与基线

### 4.1 扫描

- 本地：`os.scandir` 递归；**不跟随符号链接/目录联接**（跳过并计数写日志）。
  得到 `rel_path`（统一用 `/`）、`size`、`mtime`（epoch 秒）、`precision`（`ns`/`s`）。
- FTP：复用 `ftp_client.FTPHelper.iter_files_recursive()` / `list_files_recursive()`（已有
  MLSD→LIST 降级与精度标注），得到路径、大小、规范化 mtime、精度。
- 两端分别扫描（2 条线程）；边扫边报进度（已发现 N 个 / X GB），日志阈值沿用现有做法。
- **扫描必须完整**：任一端根目录不可达、或扫描中有目录读失败 → 本次对比直接失败，
  不出计划、绝不因为「没扫到」去删任何东西。单个文件哈希失败 → 该行标「错误」，其余照常。
- 计划是内存里的列表（每条 `__slots__`：分类、rel_path、两端大小/时间、动作、原因），
  同时给界面分页查询用。规模上限先按实测再说（见 §11 内存风险）。

### 4.2 分类判定

单侧「有没有变」用 `同侧未变(当前, 基线) = 大小相等 且（mtime 在容差内；mtime 缺失时只比大小）`。

**没有基线**（首次 / 新文件）：
- 两端都有：按 §3.2 口径判 相同 / 左端较新 / 右端较新 / 冲突（mtime 相同或容差内但大小/哈希不同；
  哈希用的 `content` 模式下哈希不等且 mtime 分不出先后）。
- 只有一边：仅左端（新）/ 仅右端（新）。

**有基线**（该 pair_id + rel_path 有记录）：
- 两端都有：
  - 都没变 → 相同（即使 FTP 时间戳与本地不一致，以基线为准）；
  - 只有左变 → 左端较新；只有右变 → 右端较新；
  - 两端都变 → 算哈希：相等 → 相同；不等 → 冲突。
- 左有右无：
  - 基线在 → 仅左端（右端曾删除）；若左端也变过，记「左端也改过」标志（双向 → 冲突）；
  - 基线不在 → 仅左端（新）。
- 右有左无：对称。
- 两端都无：删掉该条基线（文件两边都没了）。

- 无基线时的「较新」按 mtime；时间不可用 → 分类「时间不可用」（备份/镜像左胜，更新跳过，双向冲突）。
- 双向、更新依赖基线；备份/镜像也会写基线（解决 FTP 时间戳问题，也给「谁改过」留证据）。

### 4.3 基线表（`state_db`，业务库）

新增表（`config._SCHEMA_DDL` 里 `CREATE TABLE IF NOT EXISTS`，`DB_SCHEMA_VERSION` 3 → **4**）：

```sql
CREATE TABLE IF NOT EXISTS sync_state (
    pair_id     TEXT NOT NULL,
    rel_path    TEXT NOT NULL,
    l_size      INTEGER, l_mtime INTEGER, l_precision TEXT,
    r_size      INTEGER, r_mtime INTEGER, r_precision TEXT,
    l_hash      TEXT, r_hash TEXT,
    last_action TEXT,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (pair_id, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_sync_state_pair ON sync_state(pair_id);
```

- `pair_id`：目录对的稳定 id（JSON 里生成的随机 id，不随路径编辑而变；改端点/删目录对时清该对基线）。
- `v3 → v4` 迁移：表由 `executescript` 的 `IF NOT EXISTS` 自动建好；迁移函数只把 `meta.schema_version`
  盖成 4（与现有逐级迁移同一入口 `MIGRATIONS`）。不备份、不动旧数据。
- `state_db.TransferStateDB` 增加方法：`load_sync_state(pair_id)`、`apply_sync_state_ops(pair_id, upserts, deletes)`、
  `clear_sync_state(pair_ids)`。与现有读/写连接规矩一致（读走 `_read()`，写走短连接事务）。
- 写基线由引擎的**批量写**（攒 200 条或 1 秒提交，收尾与停止时强制 flush），在运行结束前落盘。

**基线何时写**：

| 结果 | 基线动作 |
|---|---|
| 复制成功（L→R / R→L） | 回读两端，upsert 当前大小/时间（+ 已知哈希） |
| 判相同 | upsert（刷新） |
| 删除成功（移入版本目录） | 删该行 |
| 跳过 / 冲突未解决 / 失败 | 不动（下次还按原基线判） |
| 两端都没了 | 删该行 |

- 「重置同步记录」按钮：清该任务的基线行（二次确认）。删目录对 / 改端点：保存时清该 pair 的基线。
- 改模式/口径/容差/过滤：不清基线（基线是事实，不是设置）。

---

## 5. 配置持久化

新增 `config.SYNC_JOBS_FILE = DATA_DIR/.ftp_transfer_sync_jobs.json`、`SYNC_JOBS_VERSION = 1`，
读写复用现有原子写 `_write_json_atomic`。一期界面只用 active 任务；结构先按多任务存，三期加命名批处理不用改格式。

```json
{
  "version": 1,
  "active": "a1b2c3d4e5f6",
  "jobs": [
    {
      "id": "a1b2c3d4e5f6",
      "name": "默认同步",
      "variant": "backup",
      "compare": "time_size",
      "mtime_tolerance_s": 2,
      "allow_delete": false,
      "sync_empty_dirs": true,
      "threads": 2,
      "file_filter": ".dcm,.txt",
      "pairs": [
        {"id": "p-0a1b2c3d4e5f6",
         "left":  {"kind": "local", "path": "D:\\data\\src", "profile": ""},
         "right": {"kind": "ftp",   "path": "/backup/data", "profile": "默认"}}
      ]
    }
  ]
}
```

- FTP 端点只引用**设置页里的配置名** `profile`，不复制口令（不制造第二份秘密）。
  `path` 为空时用该配置的 `remote_dir`；否则用端点自己的远端绝对目录。
- 校验（`_clean_sync_config`）：非法枚举回默认值；丢弃认不出的键（与 `_clean_schedule`/`_clean_profile` 同口径）；
  目录对缺 id 时补一个；同一目录对两端完全相同、或两端都是 FTP → 拒绝保存并在界面报原因。
- 默认值：`variant=backup`、`compare=time_size`、`mtime_tolerance_s=2`、`threads=2`（范围 1..8）、
  `allow_delete=false`、`sync_empty_dirs=true`、`file_filter=""`。
- 改动什么时候写盘：加/改/删目录对立即写盘；选项在点「对比」「开始同步」时校验并写盘。

---

## 6. 模块与改动清单

### 6.1 新模块

| 模块 | 层 | 职责 |
|---|---|---|
| `sync_rules.py` | 0 | **纯规则**：分类枚举、`classify(左属性, 右属性, 基线, 口径, 容差)`、各模式动作表、删除门控、版本路径生成、过滤匹配、时间/精度容差。不碰 IO，单测可全覆盖 |
| `sync_core.py` | 2 | **引擎**：端点适配（本地/FTP）、扫描、构建计划、执行、版本移动、基线读写、任务锁与心跳、进度/日志回调。复用 `ftp_client` 的低层能力，**不 import `transfer_core`**（避免把两套编排焊死） |
| `sync_tab.py` | 6 | Tk「同步」页：构建控件、读变量、按钮回调、定时从引擎取状态刷新；Web 档由 `web_kit` 自动换成替身 |
| `tests/test_sync_*.py` | — | 规则、本地、FTP、配置、绑定（见 §10） |

层号需登记进 `_checks/_verify_shared_instance.py` 的 `LAYERS`（该目录 `.gitignore`，不在仓库里；
本地若没有这份脚本，就只更新 `PROJECT_STATE.md §0` 的层表并在交付说明里写明「外部判据未跑」）。
新模块要加进 `tests/test_imports_and_bindings.py` 的 `MODULES` 与 `web_kit._TARGET_MODULES`。

### 6.2 改现有文件

| 文件 | 改什么 |
|---|---|
| `config.py` | 同步任务 JSON 常量 + load/save/clean；`DB_SCHEMA_VERSION=4`；`_SCHEMA_DDL` 加 `sync_state` |
| `state_db.py` | `MIGRATIONS["3"]`；`sync_state` 三个方法 |
| `ftp_client.py` | **修既有缺口**：`FTPPooledConn` / `FTPConnectionPool` 目前不接收 `tls_mode/allow_selfsigned`，池路径的 FTPS 会退化成明文；加这两个参数并透传（同步的 FTPS 必须走对）。另加一个流式哈希辅助（`retrbinary` 喂 hashlib，不落盘） |
| `file_transfer.py` | `_build_ui` 加第四个 tab；暴露 `self._sync`（属性/委托按现有风格）；不再新增 70 个代理——Web 侧改为把 `_sync` 加进 `_collect` 的来源 |
| `app_bootstrapper.py` | 构造 `_sync = sync_tab.SyncTab(...)`（在 `_build_ui` 之前，拿到 `root/_db/_ui`）；`_build_ui` 调 `attach`；关闭时先停同步再关库；以后 `--run-sync` 也挂这里 |
| `web_app.py` | `_collect` 来源加 `_sync`；`_snapshot` 加 `sync` 摘要；新端点 `GET /api/sync/plan`（分页/分类）；`_semantic` 新分支（§7.3） |
| `web_kit.py` | `_TARGET_MODULES` 加 `"sync_tab"` |
| `web/index.html` / `app.js` / `app.css` | 新 tab 按钮 + pane；目录对列表/计划表/进度/日志；目录对模态框；按 §7.3 调语义动作与取计划页 |
| `ui_dialogs.py` | Tk 目录对编辑对话框（左/右：本地|FTP、路径、FTP 配置名；本地可浏览） |
| `tests/test_imports_and_bindings.py` | `MODULES` 加 `sync_rules/sync_core/sync_tab`（`sync_core` 需在 `web_kit.install` 前能被 import；它是纯 Python，不碰 Tk） |
| `requirements-dev.txt` | 加 `pyftpdlib`（仅测试） |
| `*.spec` | 新模块被 `app_bootstrapper` 正常 import，PyInstaller 会自动收集；二期 `paramiko`、三期 `watchdog` 若走懒加载要补 `hiddenimports` |
| `README.md` / `README_FINAL.md` / `PROJECT_STATE.md` | 新页签、模式、版本目录、已知边界、层表/模块表、决策记录 |

---

## 7. 界面

### 7.1 Tk 与 Web 同一套控件名（三处规则）

新增变量（Tk `Var` + `web/index.html` 的 `data-var`，名字逐字一致）：

| 变量 | 控件 |
|---|---|
| `sync_variant` | 下拉/单选：备份 / 镜像 / 更新（二期加 双向 / 自定义） |
| `sync_compare` | 下拉：时间+大小 / 内容 / 仅大小 |
| `sync_tolerance` | 数字：容差秒（0..3600） |
| `sync_threads` | 数字：并发 1..8 |
| `sync_allow_delete` | 复选框：允许删除（镜像/双向） |
| `sync_empty_dirs` | 复选框：同步空目录 |
| `sync_file_filter` | 输入框：扩展名过滤 |

新增按钮/控件（Tk 控件名 = Web `data-click` 或 JS 按 id 绑定；语义动作走 `_semantic`）：

| 名字 | 作用 |
|---|---|
| `sync_add_pair_btn` / `sync_edit_pair_btn` / `sync_remove_pair_btn` | 目录对：加 / 改 / 删（选中行） |
| `sync_pairs_list` | 目录对列表（Treeview；Web 用表格） |
| `sync_compare_btn` | 对比（后台线程） |
| `sync_start_btn` | 开始同步 |
| `sync_stop_btn` | 停止 |
| `sync_cleanup_btn` | 清理备份独有文件… |
| `sync_reset_btn` | 重置同步记录 |
| `sync_prev_page_btn` / `sync_next_page_btn` | 计划表翻页 |
| `sync_plan_tree` | 计划表（分类 / 相对路径 / 左大小时间 / 右大小时间 / 将执行） |
| `sync_category_filter` | 分类筛选下拉 |
| `sync_export_plan_btn` | 导出完整计划 CSV（可选，一期带上） |
| `sync_progress` / `sync_status` / `sync_log` | 进度条 / 状态文字 / 同步页自己的日志框 |

- 计划数据**不进**每 3 秒一次的 `/api/state` 快照（可能几十万行）：快照只带摘要
  （状态、各分类计数、当前页号、是否可开始、是否过期）；表格每页用 `GET /api/sync/plan?offset=&limit=&category=` 取。
- 日志：同步页自带日志框（不共用传输页 `ui_channel` 的日志区，避免串台）；复用 `ui_channel._fmt_size` 等
  模块级格式化函数。引擎只把日志行放进队列，由页面定时取。
- Tk 侧一个 `root.after(200ms)` 的 tick 轮询引擎状态并刷新按钮/进度/日志；Web 侧靠 SSE 快照 + 需要时取计划页。
- 窗口尺寸：继续保持 `888x717`；新增页必须让 `tests/test_layout_budget.py` 仍通过
  （`winfo_reqheight() <= 窗口高`）。装不下就把同步页做成滚动区或调整窗口并给证据。

### 7.2 同步页布局（两档一致）

```
同步任务: [默认同步 ▾]                          （三期加 新建/保存/删除）
目录对
  [Treeview: 左端(类型 路径) | 右端(类型 路径/配置)]   [添加目录对…] [编辑…] [删除]
同步设置
  模式 [备份 ▾]   比较 [时间+大小 ▾]   容差(秒) [2]   并发 [2]
  [ ] 允许删除（镜像/双向）   [x] 同步空目录   过滤 [.dcm,.txt]
操作
  [对比] [开始同步] [停止] [清理备份独有文件…] [重置同步记录]
  [进度条]  已对比 N 项 · 将复制 X · 删除 Y · 相同 Z · 冲突 W · 错误 E
计划（分类筛选 [全部 ▾]）
  [表格：分类 | 相对路径 | 左端 | 右端 | 将执行]   [上一页] 1/25 [下一页] [导出 CSV]
日志
  [日志框]
```

- 目录对模态框字段：左端（类型 本地/FTP、路径、FTP 配置名、浏览…）；右端同。校验见 §5。
- 按钮可用性：没有计划 → 「开始同步/清理」灰；对比中 →「对比/开始」灰；运行中 → 只有「停止」可点；
  计划过期（设置改了/运行结束）→ 开始灰，提示「请重新对比」。

### 7.3 Web 语义动作与端点

| 动作名（`_semantic`） | 做什么 |
|---|---|
| `sync_compare` | 取当前表单 → 校验 → 后台开始对比 |
| `sync_start` | 校验计划 → 需要时弹确认（删除数）→ 后台开始执行 |
| `sync_stop` | 请求停止 |
| `sync_cleanup_preview` | 返回「仅右端」条目摘要/列表（或复用计划页 + 分类=仅右端） |
| `sync_cleanup_confirm` | 确认清理选中/全部 → 后台移版本目录 |
| `sync_reset_baseline` | 清当前任务基线（确认框） |
| `sync_pair_save` | 新增或编辑目录对（表单字段） |
| `sync_pair_delete` | 删选中目录对（确认框） |
| `sync_plan_page` | 返回计划一页（也可用 `GET /api/sync/plan`） |
| `sync_export_plan` | 导出 CSV 到用户选的目录（复用现有导出落点/日志目录） |

- 长操作（对比/执行/清理）一律后台线程，语义动作本身立刻返回；界面看快照状态。
- 删除确认、清理确认走现有对话框通道（Tk `messagebox` / Web 模态），不得绕过。
- `/api/sync/plan` 返回 `{ok, total, offset, limit, rows:[{category, rel, l_size, l_mtime, r_size, r_mtime, action, reason}]}`；
  快照 `sync` 字段返回 `{status, counts:{...}, can_start, stale, progress:{done,total,bytes,...}, last_error}`。

---

## 8. 执行流程

### 8.1 对比（compare）

1. 用户点「对比」→ `SyncTab` 读变量组装 job dict（当前 active 任务）→ 校验 → 写盘。
2. 引擎 `claim_task(src_type="sync", ...)` 抢任务锁；起心跳；扫描两端（2 线程）；构建计划；
   记 `plan_token = sha1(canonical(job))`；释放锁；状态 `ready`。
3. 失败（根目录不可达/扫描不完整/配置错）→ 状态 `error`，不出计划，界面显示原因。
4. 对比是只读的；不改两端、不改基线。

### 8.2 开始同步（start）

1. 校验：有计划、`plan_token` 与当前 job 一致、无运行中任务；取任务锁（拿不到 → 提示「已有任务在运行」）。
2. 若是同一个 job 的旧计划且 UI 变了 → 拒绝，提示重新对比。
3. 计算删除项数；`allow_delete=false` 时计划的删除动作已不存在；有删除则弹确认（§3.4）。
4. 状态 `running`；执行：
   - **顺序**：按目录对顺序；对先做「写入类」动作（新增/更新），再做「删除类」动作（迁移删除），
     减少「删了还没补」的窗口。每个文件开始前**重新 stat 两端**，与计划时的签名不一致就跳过并报
     「对比后已变化，请重新对比」。
   - **复制**：
     - 本地→本地：目标同目录临时文件 → `shutil.copy2`（保留 mtime）→ 校验大小 → `os.replace`；
       覆盖前先版本化旧目标。
     - 本地→FTP：先以版本化移走旧远端文件（若有）；`FTPHelper.upload_file`（`.part` + SIZE 校验 + 改名）；
       回读远端 SIZE/MDTM 写基线。
     - FTP→本地：`download_file` 到临时 `.part`（现有续传）→ 对齐 mtime → `os.replace` → 回读写基线。
   - **删除**：移 `.transfer_versions\<run stamp>\<rel>`；FTP 用远端改名；失败即该条失败、原文件保留。
   - 单条失败按现有退避（1/3/9 秒）重试 `retry_count` 次；仍失败 → 记错误、基线不动、继续下一条。
   - 并发：`threads` 个 worker；FTP 每种端点一个连接池（大小 = threads）。扫描连接独立一条。
   - 进度：完成数、字节数、当前文件、速度；每 200 条或 1 秒刷基线，收尾/停止强制 flush。
5. 收尾：flush 基线 → `finish_task` 写统计与结束原因 → 释放锁 → 状态 `done/partial/stopped/error`；
   日志汇总。运行结束后计划标记「已过期」（不自动重扫，用户再点「对比」）。

### 8.3 停止

- 置 `stop_event`；worker 做完当前文件即退出；不再开始新条目；已完成的基线照常落盘；
  状态 `stopped`；日志写明已完成/剩余。对比中停止 → 中止扫描，不出计划。

### 8.4 失败与重试

- 失败条目留在计划里（红色/ERROR 分类），日志给「相对路径 + 原因」；界面统计失败数。
- 再次点「对比」会重新判断；用户可再点「开始同步」只补失败项（计划里已成功的变相同）。
- 不自动无限重试；不把失败当「已同步」写基线。

### 8.5 与现有传输任务的互斥

- 复用 `TransferStateDB.claim_task` 的同一把任务锁：同步运行也插一行 `tasks`
  （`src_type="sync"`、`mode=variant`、`src_root=<任务名>`），用同一个心跳与
  `finish_task/abort_task`。效果：
  - 传输在跑 → 同步「开始」拿不到锁 → 提示「已有任务在运行」；
  - 同步在跑 → 传输页/计划任务的 `claim_task` 也会拿到 `TaskLockedError`，沿用现有提示；
  - 对比也占锁（扫描期间不让传输去改目标），结束后释放。
- 对比/执行都不与传输并发；关闭窗口时先 `stop_event` 再等线程收尾（同现有收尾顺序）。

---

## 9. 阶段计划与验收

### 一期（本次设计要确认的范围）

- 配置与基线：JSON 任务读写、`sync_state` 表 + v3→v4 迁移、`reset`。
- 引擎：本地/FTP 端点、扫描、分类、计划、备份/镜像/更新、删除门控与确认、版本目录、清理备份独有、
  重试/停止/进度/日志、任务锁。
- 界面：新「同步」页（Tk + Web）、目录对编辑、计划表分页/筛选、CSV 导出、确认弹窗。
- 测试与文档：见 §10。
- **不做**：双向、自定义规则、重命名检测、通配符/大小/时间过滤、SFTP、实时同步、命名批处理、命令行、定时。

验收（做完能演示）：
1. 本地↔本地：备份模式五条语义各跑一遍（新增/改/源删/备份删/备份改），版本目录里能找到旧版；
2. 本地→FTP（含 FTPS）：新建、更新、远端删除补回、远端改名版本化；
3. 镜像开启删除：右端多余文件进版本目录；关闭删除：等于备份型；
4. 更新模式：不删右端、备份端删了不补回、右端较新不覆盖；
5. 清理备份独有：预览 + 确认 + 进版本目录；
6. `对比` 后改设置 → 开始被拒；运行中 → 传输被锁；停止后状态与计数正确；
7. Tk 与 Web 两档界面一致，`check_bindings` 无 ERROR，`test_layout_budget` 仍通过。

### 二期

- 对称双向：基线必用、删除传播（受 allow_delete）、冲突人工选择（四个选项、保留两份命名规则）、
  冲突 UI（行内选择/弹窗）。
- 自定义规则（分类 → 动作的表格）。
- 重命名检测（需要稳定 file id；本地有、FTP 没有 → 自动退回 copy+delete）。
- 过滤增强：include/exclude 通配符、大小/时间过滤。
- SFTP（`paramiko`，LGPL-2.1；放进 `requirements.txt` 并做懒加载/打包 hiddenimports）。
- 可选：远程目录浏览（复用 FTPBrowserDialog）。

### 三期

- 实时同步（`watchdog`，Apache-2.0；本地端监控 + 防抖；FTP 端只能轮询；需常驻）。
- 命名批处理任务（新建/保存/加载/删除）+ 命令行 `--run-sync <name>`（退出码沿用现有约定）。
- 接入现有定时任务页（写 Windows 计划任务、无头运行、结果通知）。
- 通知/托盘气泡、日志导出等外围。

粗估（只做参考，按现有「三处 UI + 测试 + 文档」纪律）：一期 8～12 人日，二期 10～15 人日，三期 5～8 人日。

---

## 10. 验证方案（prove-it）

### 10.1 命令

```powershell
$py = "D:\AI\08-env\python312\python.exe"
& $py -m pytest -q
& $py -m ruff check .
& $py -m compileall -q .
& $py tools\check_bindings.py
```

### 10.2 新增测试

| 文件 | 覆盖 |
|---|---|
| `tests/test_sync_rules.py` | 纯规则：无基线/有基线分类（含 mtime 缺失、精度 `min`、容差边界）；各模式动作表；删除门控；版本路径；过滤；冲突判定；哈希相等去冲突 |
| `tests/test_sync_config.py` | JSON 往返、坏数据清理、默认值、pair id 稳定、FTP↔FTP / 两端相同被拒、改端点清基线 |
| `tests/test_sync_local.py` | 临时目录端到端：备份五条语义、镜像删/不删、更新三条语义、版本目录内容与扫描排除、基线更新、计划过期/变更保护、停止、清理备份独有 |
| `tests/test_sync_ftp.py` | `pyftpdlib` 起真 FTP 服务器（`127.0.0.1` 随机端口）：本地→FTP 上传、FTP→本地下载、远端删除补回、远端改名版本化、远端不支持改名时 fail-safe、`mtime` 不保留时基线防重复上传、内容比较走流式哈希；TLS 参数透传用伪 `FTPHelper` 断言（不连外网） |
| `tests/test_state_db_schema.py`（扩） | `sync_state` 表存在、v3→v4 迁移、基线读写/清理 |
| `tests/test_imports_and_bindings.py`（扩） | 新模块 import；`check_bindings` 无 ERROR |
| `tests/test_layout_budget.py`（跑） | 新页装得下 |

### 10.3 手工冒烟（每期交付前）

- `python web_app.py --tk`：加目录对 → 对比 → 看计划 → 开始 → 看进度/日志 → 版本目录。
- `python web_app.py --c4`（或默认壳）：同样流程点一遍；确认 Web 计划表分页、确认弹窗、刷新后配置还在。
- FTP：对本地起的测试 FTP 或真实 FTP 跑一次；FTPS 用它配置的显式/隐式模式各跑一次（如无环境如实说明）。
- 记录：命令、输出、失败/与预期不符的地方。没有跑过的不能写成「通过」。

### 10.4 当前基线

- `pytest -q` → 151 passed（2026-12-25，本机 `D:\AI\08-env\python312\python.exe`）
- 本设计未改动任何代码，以上基线未受影响。

---

## 11. 风险与已知边界

| 风险/边界 | 影响 | 应对 |
|---|---|---|
| **现有 FTP 连接池不传 TLS 参数**（`FTPConnectionPool`/`FTPPooledConn` 构造器没有 `tls_mode/allow_selfsigned`） | 池路径 FTPS 退化为明文；同步如果用池会踩中 | 一期先修 `ftp_client.py` 并加测试；同步扫描/执行只走带 TLS 参数的连接 |
| FTP 上传不保存 mtime、LIST 时间受服务器时区/精度影响 | 「按时间+大小」会误判新/旧 | 基线优先；精度兜底；提供内容/仅大小口径；预览要人确认 |
| 服务器不支持 RNFR/RNTO | 不能做版本移动 | 该条 fail-safe 失败，不覆盖/不删除；日志写原因 |
| FTP 内容比较要读整个远端文件 | 慢，占用带宽/连接 | 默认不选；界面提示；进度可见 |
| 计划/基线内存随文件数线性增长 | 百万文件可能吃内存 | 先实测（10 万/50 万）；必要时后续改流式/分片；一期写明上限 |
| 扫描不完整（目录读失败、根不可达） | 误判「另一端独有」而删除 | 对比直接失败、不出计划；错误行不执行 |
| 对比后文件又变了 | 按旧计划覆盖/删除新内容 | 执行前逐条重新 stat，签名不一致就跳过并提示重新对比 |
| 磁盘空间：版本目录 + 传输临时文件 | 写满导致失败 | 传输失败保留旧版、报错；一期不做自动预检，二期可加 |
| 符号链接/目录联接 | 递归环/重复 | 不跟随，跳过并计数 |
| Windows 大小写不敏感、保留名、长路径 | 同名不同大小写冲突/路径过长 | 大小写冲突标错误不覆盖；沿用现有限制 |
| `*.part` / `.transfer_versions` 是保留名 | 用户同名文件被跳过 | 文档写明；日志报跳过数 |
| 双向删除传播被误开 | 误删 | 默认关；开启+确认；版本目录；`allow_delete` 不随模式自动开 |
| 多进程/外部改动 | 不感知 | 任务锁只拦本工具；外部改动靠执行前 stat |
| 一次性删除/覆盖很多文件 | 版本目录暴涨 | 清理由人确认；保留「跳过」选项 |

---

## 12. 默认取值（如无异议按此实施）

1. 「按正常的做」= FreeFileSync 标准双向（传播删除、冲突人工），见 §3。
2. 版本目录默认在各端根目录下 `.transfer_versions\<时间戳>\<相对路径>`，不额外让用户配路径。
3. 默认：容差 2 秒、并发 2、同步空目录开、允许删除关。
4. 一期不新增运行期依赖；测试加 `pyftpdlib`；二期加 `paramiko`、三期加 `watchdog`。
5. 一期同步页只使用「当前同步任务」（自动持久化），命名任务/命令行/定时在三期。

---

## 13. 一期实施记录（2026-12-25）

### 13.1 新增/改动

| 文件 | 内容 |
|---|---|
| `sync_rules.py`（新） | 纯规则：分类、动作表、时间容差/精度、版本相对路径、保留名、扩展名过滤、冲突副本命名 |
| `sync_core.py`（新） | 引擎：本地/FTP 端点、扫描、`build_plan`、`execute`（备份/镜像/更新）、版本目录、基线批量写、任务锁/心跳、`cleanup_backup_only`、本地↔本地按 `threads` 并发 |
| `sync_tab.py`（新） | Tk「同步」页 + 后台线程调度 + 目录对对话框 + 清理勾选对话框 + CSV 导出 + `public_state()`（Web 快照用） |
| `config.py` | 同步任务 JSON 读写/清洗（`SYNC_JOBS_FILE` 等）；`DB_SCHEMA_VERSION` 3→4；`sync_state` 表 |
| `state_db.py` | `MIGRATIONS["3"]`（v3→v4）；`load_sync_state` / `apply_sync_state_ops` / `clear_sync_state`；`heartbeat_short` / `finish_task_short`（同步没有 db-writer 线程，心跳与收尾必须走短连接） |
| `ftp_client.py` | 连接池/池连接接收并透传 `tls_mode` / `allow_selfsigned`；`hash_file` / `mtime` / `rename` / `list_dir_strict` |
| `ftp_transfer.py` / `maintenance_worker.py` | 所有建池/建连接处补传 TLS 参数（修既有的「池路径 FTPS 退化成明文」） |
| `file_transfer.py` | 第四个 Tab「同步」；`_on_close` 先确认并停止同步 |
| `app_bootstrapper.py` | 构造 `SyncTab`；启动恢复：上次 `src_type='sync'` 的残留任务只标中止并提示，不套用传输回填 |
| `web_app.py` | `_collect` 扫 `_sync`；快照加 `sync`；`GET /api/sync/plan`；语义动作 `sync_pair_save` / `sync_plan_page` / `sync_export_plan` / `sync_cleanup_preview` / `sync_cleanup_confirm` |
| `web_kit.py` | `_TARGET_MODULES` 加 `sync_tab` |
| `web/index.html` / `app.js` / `app.css` | 同步页、目录对模态框、清理勾选模态框、计划表（分页/筛选/CSV 下载）、日志/进度渲染 |
| `tests/test_sync_*.py` 等 | 规则/配置/本地/ FTP 集成测试 + FTP TLS 透传测试；`MODULES` 加新模块 |
| `requirements-dev.txt` | 测试依赖 `pyftpdlib==2.2.0`（运行时无新依赖） |

### 13.2 与设计文的偏差 / 说明

1. **Tk 的计划表与目录对列表用 `Listbox`**（一行一条、格式化的文本），Web 档是真正的 `<table>`；
   数据与分页逻辑同源（引擎的 `plan.page()`）。`Treeview` 在 Web 替身层没有对应方法，用 Listbox 避免在 Web 档炸。
2. **并发**：`threads` 只对「本地↔本地 的复制」生效（LocalEndpoint 无状态，可共享）；FTP 端点持有连接，
   仍按顺序执行；删除永远在复制之后、串行。界面标签写「并发(仅本地)」。
3. **清理备份独有文件**：勾选对话框（Tk `Listbox` 多选 / Web 复选框列表），一次最多列出/勾选 500 项；
   更多时提示分批。确认后只把选中的移到版本目录。
4. **扫描严格性**：FTP 扫描新增 `list_dir_strict`（原 `list_dir` 为流式传输设计，读不到就返回空目录）；
   「读不到」绝不当成「空目录」而生成删除计划。
5. **心跳/收尾走短连接**：`state_db.heartbeat_short` / `finish_task_short`（同步没有 db-writer 线程；
   原 `heartbeat`/`finish_task` 要求先 `db.open()` 的写连接）。
6. **版本目录固定**在各端根目录 `.transfer_versions/<stamp>/<rel>`；`.transfer_versions`、`*.part`、
   `.__transfer_tmp__*` 为保留名，扫描跳过。
7. **Web 快照**只带 `sync` 摘要（状态/计数/进度/最近日志/清理候选≤500）；计划行不进 3Hz 快照，
   走 `GET /api/sync/plan`。同步页自己的日志/进度不共用传输页的 `ui_channel`。
8. **`_clean_sync_job`** 允许 `two-way` / `custom` 存进配置，但引擎一期会明确拒绝运行
   （「二期才实现」），不会静默当备份跑。
9. 设计文提到的 `_checks/_verify_shared_instance.py`（层号表）不在仓库内（`_checks/` 被 `.gitignore`），
   本次没有运行/修改它；本地架构判据由 `tests/test_imports_and_bindings.py`、`tools/check_bindings.py`、
   `tests/test_layout_budget.py` 覆盖。

### 13.3 本次验证结果（2026-12-25 实跑）

- `python -m pytest -q` → **222 passed**
- `python -m ruff check .` → All checks passed
- `python -m compileall -q .` → 通过
- `python tools/check_bindings.py` → **ERROR 0 / WARN 0**
- `node --check web/app.js` → 通过
- 真 WebBridge 冒烟（`web_app.build()` + 本地目录对）：保存目录对 → 对比（2 项 left_only）→ 执行（done，2 份复制）
  → `GET /api/state` 的 `sync` 字段与 `GET /api/sync/plan` 正常返回 → 语义动作 `sync_pair_save` /
  `sync_export_plan` 正常。脚本在 `D:\AI\99-temp\sync_web_smoke.py`（临时）。
- 未跑真实 GUI 人工点击（Tk/Web 窗口）与真实 FTPS 服务器；FTPS 参数透传由单测断言，FTP 端到端用本机
  `pyftpdlib` 明文服务器验证。真实 FTPS 建议上线前补一次现场验证。

---

## 14. 二期实施记录（2026-12-25）

### 14.1 已实现（按本次交付）

| 项 | 实现 | 验证 |
|---|---|---|
| 双向同步 | `two-way` 变体放行；基线判「谁变了」；一端删除且另一端未改 → 传播删除（受 `allow_delete` 门控）；两端都改/删了又改 → 冲突必须人工选 | `tests/test_sync_local.py` 新增 9 例；Tk 冒烟（真实窗口装配）跑通冲突「保留两份」 |
| 冲突人工选择 | `PlanItem.choice` / `SyncPlan.set_choice()`；左→右=让右端变成左端的样子、右→左=让左端变成右端的样子（所选端缺失时=把缺失传播到另一端，仍受 `allow_delete`）；「保留两份」=.conflict-时间戳 副本到两侧；未解决的冲突开始前确认提示、执行时跳过 | 本地 9 例 + SFTP keep-both 1 例；Web 快照带 `choice/manual/can_resolve` |
| 保留两份 | 右端原名先版本化；右端原内容另存 `P.conflict-<时间戳>` 再同步到左端；本地、FTP、SFTP 端点均支持（远端副本经本机临时文件中转，下载/上传完即删临时文件） | `test_two_way_conflict_keep_both`、`test_sftp_two_way_keep_both` |
| 自定义规则 | `custom_rules` 五桶（仅左/仅右/左新/右新/冲突），六动作（无/左→右/右→左/删左/删右/跳过）；`config._clean_sync_job` 补默认并清洗；删动作仍受 `allow_delete` 门控；Tk「自定义规则…」对话框，Web 模态框 | `test_custom_rules_execute`、`test_custom_rules_buckets_and_delete_gate`、`test_clean_sync_job_custom_rules` |
| 过滤增强 | 新增 include/exclude 通配符（逗号/分号/换行分隔，按相对路径、不区分大小写）、大小上下限（KB）、年龄上下限（天）；年龄过滤遇 mtime 未知保守排除；Tk「高级过滤…」/Web 模态框；原扩展名过滤保留 | `test_advanced_filter_rules`、`test_plan_advanced_filters` |
| SFTP 端点 | 新 `SftpEndpoint`（paramiko，密码认证，主机密钥首次自动信任）；上传 `.part` → 校验 → 改名；下载校验；严格目录列举；哈希；版本改名；双向保留两份；Tk/Web 端点类型加 `sftp` | `tests/test_sync_sftp.py` 7 例（用本地目录假装的 SFTP 客户端，**未连真实 SSH/SFTP 服务器**） |
| 重命名检测 | **内容哈希版**（没走 file id）：基线旧路径消失 + 出现「大小、mtime 与基线一致」的新路径，另一端旧路径还在且没变、新路径不存在，且新旧内容 SHA-256 相同 → 认作重命名；左端改名 → 右端跟随（backup/mirror/two-way），右端改名 → 左端跟随（仅 two-way）；`update` 不做（它只增不删）；改名同时改内容/大小/时间则退回原来的复制+删除 | `test_rename_detection_backup_left_rename`、`test_rename_detection_two_way_right_rename`、`test_rename_detection_skipped_for_update`、`test_rename_detection_requires_same_content` |
| UI | 模式下拉新增 双向/自定义；双向冲突行内选择（Tk 计划列表框双击冲突项出对话框；Web 表内 `<select>`）；`sync_conflict_choice` / `sync_custom_rules_save` 语义动作；`plan_rev` 让选择后刷新计划 | `check_bindings` ERROR 0/WARN 0、`node --check`、Tk 双向冒烟 |

### 14.2 还没做的（明确记录，不假装已做）

- **重命名检测的范围**：已用「大小+mtime+内容哈希」实现，不依赖 file id（所以本地/FTP/SFTP 都可用）。
  它不是 file id 级检测：**改名同时改了内容/大小/mtime 就识别不出**，会退回复制+删除；`update` 模式不做；
  镜像/备份模式下即使 `allow_delete=False` 也会跟随改名（改名是移动不是删除）。
- **真实 SFTP 服务器端到端**：未跑。`SftpEndpoint` 用 paramiko 的真实 API，但测试用假 SSHClient/SFTP；
  paramiko 的 SFTP 个别服务器差异（rename 覆盖、listdir_attr 的 st_mode 是否给全）需要现场验证。
  `SftpEndpoint.scan` 对 `st_mode==0` 有 stat 兜底。
- **FTP/SFTP 并发**：`threads` 仍只对本地↔本地复制有效；FTP/SFTP 端点一次只用一个连接、按顺序传。
- **真实 FTPS/SFTP 服务器上的保留两份**：逻辑与本地/FTP 同源，但未在真实服务器验过「远端副本经本机临时文件中转」。
- **重命名检测 / 真实服务器验证** 之外，设计里的二期项（自定义/过滤/SFTP/双向）均已落码。

### 14.3 本次验证结果（2026-12-25 实跑）

- `python -m pytest -q` → **248 passed**（一期 222 + 二期新增 26）
- `python -m ruff check .` → All checks passed
- `python -m compileall -q .` → 通过
- `python tools/check_bindings.py` → ERROR 0 / WARN 0
- `node --check web/app.js` → 通过
- Tk 真实窗口装配冒烟：双向首轮同步 → 两端都改 → 冲突 → `set_conflict_choice(...,"both")` → 执行 →
  两侧都出现原名（左端内容）与 `.conflict-<时间戳>` 副本（右端内容），状态 done
- `requirements.txt` 新增 `paramiko==5.1.0`（运行期，懒导入）；`requirements-dev.txt` 仍只有 `pyftpdlib` 等测试依赖

---

## 15. 三期实施记录（2026-12-25，版本 2.7.0）

### 15.1 已实现

| 项 | 实现 | 验证 |
|---|---|---|
| 命名同步任务 | `SyncTab` 增加 新建 / 另存为 / 删除 / 切换（`select_job` 等）；任务名唯一、非法字符沿用原规则；另存为会生成新的任务 id 与目录对 id（基线从头开始）；Tk 用任务下拉框 + 对话框，Web 用下拉框 + `askText` + 语义动作 `sync_job_select/new/save_as/delete` | Tk 真窗口冒烟（新建/另存/切换）；绑定检查 0/0 |
| 命令行 | 新 `sync_cli.py`：`--run-sync <任务名>`（也认 `--run-sync=名字`）；不建窗口、直接调引擎；退出码沿用 0/1/2/3/4；日志写 `data\.ftp_transfer_logs\sync-<任务>.log`；写回对应同步计划任务的上次结果 | `tests/test_sync_cli.py` 7 例 |
| 接入 Windows 定时任务 | 同步页「加入定时任务」→ 生成 `kind="sync"` 的定时任务记录（默认每天 02:30，名字 `同步-<同步任务名>`），复用现有 `sched_tab` 注册/`schtasks`；`config.schtasks_run_command` 对同步任务用 `--run-sync <job>`；`定时任务` 页可编辑时间/启停/删除；编辑同步任务时不覆盖它的 job/params | 记录清洗 / argv 断言在 `test_sync_cli.py`；未在真实系统计划任务里跑过到点触发 |
| 实时同步 | 新 `sync_realtime.py`（watchdog 7.1.1，Apache-2.0）：递归监控**左端本地目录**，防抖 2 秒后自动跑一次 compare+execute；只盯左端；忽略 `.transfer_versions`/临时文件/`.part`；同步运行期间的变化会在结束后丢弃（不循环触发）；实时监控期间禁止手动对比/编辑；开始前若开了「允许删除」会再次确认 | `tests/test_sync_realtime.py` 2 例（PollingObserver）；Tk 冒烟：源端新增文件 → 自动复制到右端；停止后状态回 idle |
| 并发扩大 | `threads` 现在对**所有复制动作**生效（本地/FTP/SFTP）；FTP/SFTP 端点改为每线程一条连接（线程本地 + 统一 close），删除/改名/保留两份仍串行；界面标签改「并发(复制)」 | FTP 3 线程 6 文件集成测试；SFTP keep-both 仍通过；原有本地线程测试 |
| 通知 | 手动同步结束调 `notify_win.notify`（成功/失败）；无头 CLI 与实时同步不弹通知（避免计划任务/实时刷屏） | 冒烟/代码路径；没有自动断言（系统托盘无法在 CI 验） |

### 15.2 仍未做 / 已知边界

- **空目录删除**：仍未做（镜像/双向不会删除目标端多出来的空目录；只创建缺失的空目录）。
- **实时同步只盯左端本地目录**：右端改动不会触发；左端是 FTP/SFTP 的同步任务不能开实时监控；没有常驻服务/开机自启（仅界面打开时）。
- **FTP/SFTP 的真实服务器现场验证**：仍未跑；FTPS/SFTP 均有真实协议代码但只用假客户端/本机明文 FTP 验证过。
- **file id 级重命名检测**：仍是内容哈希启发式；改名并改内容/时间识别不出。
- **版本目录自动清理**：没有保留期/自动回收。
- **同步页的 FTP/SFTP 远程目录浏览**：仍是手填。
- 定时同步默认每天 02:30，没有在「加入定时任务」时就地选时间（到「定时任务」页改）；真实 plan 任务到点执行未在本轮实测。

### 15.3 本次验证结果（2026-12-25 实跑）

- `python -m pytest -q` → **260 passed**
- `python -m ruff check .` → All checks passed
- `python tools/check_bindings.py` → ERROR 0 / WARN 0
- `node --check web/app.js` → 通过
- Tk 真窗口冒烟：命名任务新建/另存/切换、实时监控触发复制、停止监控均通过
- 版本号 `config.APP_VERSION` 2.6.1 → **2.7.0**（安装包名与 exe 版本资源随之）

---

## 16. 2.7.1 补全（2026-12-25）

### 16.1 四个尾巴

| 项 | 实现 | 验证 |
|---|---|---|
| 空目录删除 | 镜像/双向在 `allow_delete=True` 时，计划多一份 `dirs_to_delete`：**右端（目标端）存在、左端没有的目录**，文件操作完成后按深度倒序 `rmdir`（本地 `os.rmdir`、FTP `RMD`、SFTP `rmdir`）。非空/失败一律返回 False、不删文件、不中断同步；`allow_delete=False` 时计划里不出现。只处理右端，左端独有目录照旧在右端创建。 | `test_mirror_deletes_extra_empty_dirs`、`test_two_way_deletes_extra_empty_dirs_on_right`；`test_delete_guard` 已登记那处 `os.rmdir`（只删空目录） |
| 版本目录自动清理 | 新任务字段 `version_keep_days`（默认 **30**，范围 0..3650，0=不清理）；每次同步成功后、按版本目录名的时间戳（`YYYYMMDD-HHMMSS-...`）判断，超过保留期的版本子目录递归删掉（本地/FTP/SFTP 都支持：列目录→删文件→删目录）。清理失败只记日志，不影响本次同步结果；`RunResult.versions_purged` 记录清掉的版本目录数。界面放在「高级设置…」里。 | `test_version_retention_cleans_only_old_stamps`（0 不清理 / 30 清旧留新） |
| 同步页 FTP/SFTP 目录浏览 | 新 `sync_core.list_remote_dirs(kind, profiles, profile, path)`；Tk 目录对对话框「浏览…」对 FTP/SFTP 弹出远程浏览（上级、转到、双击进入、选择此目录）；Web 目录对模态框同样（`sync_browse_dirs` 语义动作 + 远程浏览模态框）。只读、不建目录。 | `test_ftp_list_remote_dirs`、`test_sftp_list_remote_dirs`；绑定检查 0/0 |
| file id 级重命名检测 | `sync_state` 加 `l_file_id/r_file_id`（`DB_SCHEMA_VERSION` 4→5，`_migrate_v4_to_v5` 就地 ALTER）。本地扫描存 `st_dev:st_ino`（**Windows 的 `DirEntry.stat()` st_ino 是 0**，改用 `os.stat`）；FTP/SFTP 没有稳定 id 留空。重命名匹配：旧基线文件 id == 新文件 id **或** 大小+mtime 相等，再要求两端内容 SHA-256 一致；所以「改名并改了 mtime（file id 未变、内容未变）」也能认出。 | 原 4 个重命名用例 + `test_rename_detection_uses_file_id_when_mtime_changed`（真 Windows file id）；`test_migrate_v4_to_v5_adds_file_id_columns` |

### 16.2 仍未做 / 边界

- 空目录删除只做**右端**（镜像/双向）；不追踪左端独有空目录的删除传播（左端独有的空目录仍会在右端创建）。
- 版本清理按版本目录名里的时间戳，不按文件 mtime；手工改过目录名的时间戳可能误判（无周期自动清理，只在同步成功后顺带清）。
- file id 只对本地有效；FTP/SFTP 仍走「大小+mtime → 内容哈希」的匹配。
- 真实 FTP/FTPS/SFTP 服务器现场验证仍未做；FTP 端到端用本机 pyftpdlib 明文服务器、SFTP 用假 SSHClient/SFTP。
- 实时监控仍只盯左端本地目录；无头 CLI 不发托盘通知。

### 16.3 验证结果（2026-12-25 实跑）

- `python -m pytest -q` → **267 passed**
- `python -m ruff check .` → All checks passed
- `python tools/check_bindings.py` → ERROR 0 / WARN 0
- `node --check web/app.js` → 通过
- 版本号 2.7.0 → **2.7.1**（重新打 exe 与两个安装包）

---

## 17. Web 同步页深度改版（FreeFileSync 式，2026-12-25，v2.7.2）

### 17.1 范围

用户选了「深度仿制」+「Web 先改」。**Tk 档这轮不改**（保持可用、旧布局）。Web 档（默认的
WebView2/浏览器界面）重排为 FFS 式：

- 顶部「任务条」：同步任务下拉 + 新建/另存为/删除/管理…；模式、比较、规则…、设置…、允许删除标记
- 「文件夹对」卡片：每对左右并排路径卡（左蓝边、右绿边）+ 交换左右 + 编辑 / 删除；路径文本可拖入（见 17.3）
- 主操作条：大号「对比」「同步」+ 停止；底部整体进度条（优先字节百分比，其次文件计数）、当前文件、
  已复制的字节；清理备份独有 / 重置同步记录放次操作列
- 比较结果：
  - 分类徽章（全部 / 差异 / 每个非零分类 / 相同），带数量与颜色；默认「只看差异」
  - 搜索框（名称/相对路径，客户端过滤已加载条目）
  - 列排序：名称 / 左侧大小 / 右侧大小 / 状态（表头 ▲▼）
  - **目录树**：按 `pair → 目录 → 文件` 分组，文件夹可折叠/展开，显示「N 项不同，N 项；冲突/删除」；全部折叠/展开
  - 动作用颜色 + 图标徽章（绿色＋新增、蓝色↑更新、红色✕删除、橙色!冲突、紫色↪改名、灰色·保留/相同）
  - 左右端各显示大小 + 日期；状态列显示分类 + 行状态（待处理/完成/失败/跳过/进行中）+ 原因/错误
  - 冲突行仍为行内下拉（左→右/右→左/保留两份/跳过）
  - 默认每次加载最多 3000 条（每页 1000），有「加载更多」；超出时显示提示
  - 底部汇总：计划总数、差异、将复制/将删除/将改名/冲突、建目录/删空目录、对比耗时、上次执行统计
  - 运行中：每 250ms 左右重拉计划页，让每行显示完成/失败/跳过/当前进行中（有当前文件高亮）
  - 日志改为可折叠卡片
- 「设置…」收进带三个页签的对话框：同步（容差/并发/允许删除/同步空目录/版本保留）、过滤（扩展名/包含/排除）、
  高级（大小上下限/年龄上下限）；改完直接关闭、下次对比生效（沿用 data-var 即时保存）
- 「管理…」任务管理器：列出每个任务的名称/模式/目录对数量/当前标记，可切换、重命名、删除、新建
- 交换左右端：`SyncTab.swap_pair()`（语义 `sync_swap_pair`）对调该对左右并把该对同步基线清空（避免按旧方向误判），提示重新对比
- 任务重命名：`SyncTab.rename_job()`（语义 `sync_job_rename`），只改名字；改名当前任务会让计划失效重新对比
- 计划 API 未改，仍是 `/api/sync/plan`（分页）；Web 端循环拉多页拼树

### 17.2 验证（实跑）

- `pytest -q` → **267 passed**；`ruff check .` → 通过；`check_bindings` → **ERROR 0 / WARN 0**；`node --check web/app.js` → 通过
- 起了源码 Web 宿主（`web_app.py --c4 --port 8790 --no-browser`，数据目录 `99-temp/ui-test/data`），
  用 **Playwright + 本机 Edge（headless）**真开页面、真点控件：
  - 默认只看差异：8 条计划→9 行（2 目录 + 7 文件）；点「全部」→10 行（相同项出现）
  - 搜索 `new1` →2 行；徽章「仅左端（新）」→4 条计划/6 行；回到「差异」→9 行；按左侧大小排序生效
  - 点文件夹折叠→行数 9→6；点「展开全部」→9 行且按钮文字变回「折叠全部」
  - 设置模态框三个页签切换正常；交换左右两次后路径恢复；交换后计划清空、提示重新对比
  - 实际执行（5 个文件）：状态 done；摘要显示「上次执行：完成 / 复制 5 / 跳过 3」；
    再放 300 个 300KB 文件执行：完成后 302 个文件行出现「完成」状态（`rowsWithStatus=908` 含相同项）
  - 「管理…」任务管理器：列表显示「备份 · 1 对目录 · 当前」；重命名→下拉即时变成「界面演示2」；改回「界面演示」
  - 页面无 JS 异常（console 只报 favicon 404）
- 截图：`99-temp/sync-ui-2.png`（对比后）、`sync-ui-3.png`、`sync-ui-done.png`、`sync-ui-jobs.png`、`sync-ui-settings.png`

### 17.3 已知边界（这轮没做/做不到）

- **拖入文件夹**：WebView2/浏览器出于安全拿不到从资源管理器拖入文件夹的完整路径；Web 端只接受作为文本拖入的路径
  （或右键复制路径后粘贴）；文件夹仍用「浏览…」。没有假装支持资源管理器拖拽。
- **每项字节级进度**：引擎只按文件上报 `done/current/bytes_done`；Web 行内显示的是每个条目的状态
  （完成/失败/跳过/进行中高亮）+ 整体字节进度，不是每个文件单独的百分比条。
- **Tk 档仍是旧布局**（用户选了 Web 先改）；两档功能语义仍一致（设置、规则、交换左右只在 Web 有卡片的两个新语义；
  Tk 端交换左右/管理模态框未加）。
- 拖入/搜索只覆盖已加载的前 3000 条；更大计划用分类筛选或「加载更多」。

---

## 18. Tk 同步页对齐（2026-12-25，v2.7.3）

用户要求「Tk 档也同步下」后，按 Web 的新结构把 Tk 同步页补到同一套心智模型（Tk 控件受
web_kit 替身层限制：仍用 Listbox，不引入 Treeview）：

- **目录对卡片**：`Canvas` + 内部 `Frame` 做可滚动卡片；每张卡显示「目录对 N · 左→右」、
  左/右路径、以及 `⇄ 交换`、`编辑`、`删除` 按钮；点卡片选中；原子 Listbox 保留为选中模型（隐藏）
- **任务管理**：新增「管理…」按钮 → Tk 对话框列出 `名称 · 模式 · 目录对数量 · [当前]`，
  可 切换 / 重命名… / 删除 / 新建… / 关闭；复用 `job_list`/`select_job`/`rename_job`/`delete_job`/`new_job`
- **计划区**：
  - Listbox 内按 `pair → 目录 → 文件` 分组的**目录树**（▾/▸ 文件夹行、灰色底、每行可点折叠/展开）
  - 默认**只看差异**；搜索框（名称/相对路径，客户端过滤）；排序下拉（名称/左侧大小/右侧大小/状态，各 ↑↓）
  - 分类筛选沿用下拉；行首图标/颜色与 Web 同一套映射（＋/↑/✕/!/⇄/↪/·/＝）；文件行显示 左侧大小 / 右侧大小、动作、分类、行状态（✓ 完成 / ✖ 失败 / – 跳过 / … 进行中）
  - 一次最多加载 3000 条（1000/页循环拉）；hidden 的旧翻页按钮保留、改为 no-op；上限/显示数写进 pagelabel（轮询状态文字）
  - 运行中每 ~0.8s 重画当前列表，让每行显示完成/失败/跳过/当前高亮（Web 是 0.25s 轮询）
  - 进度条优先按 bytes 百分比；状态文字补「MB / MB」
  - 比较/同步/停止/清理/重置等按钮保留；「定时…」「实时监控」按钮缩短文字
- 设置对话框、自定义规则、远程目录浏览、版本保留、高级过滤等沿用（之前已实现）

### 18.1 验证（实跑）

- `pytest -q` → **267 passed**；`ruff check .` → 通过；`check_bindings` → **ERROR 0 / WARN 0**；
  `node --check web/app.js` → 通过；`tests/test_layout_budget.py` → 窗口 717 高度内通过
- 真 Tk 窗口冒烟（`99-temp/sync_tk_ui2_smoke.py`，临时数据目录）：
  - 1 张卡片；对比后计划 5 条；Listbox 5 行：目录行 `▾ sub1 (3 项不同，3 项)` + 4 个文件行
  - 行颜色：目录 `#343a40`、新增 `#23721a`、保留 `#7e8081`
  - 搜索 `new1` → 2 行；清空 → 5 行；排序下拉生效
  - 折叠 → 5→2 行、按钮变「展开全部」；展开 → 5 行、按钮变回「全部折叠」
  - 交换左右 → 路径对调、计划清空；再交换 → 恢复；Tk 任务管理对话框打开/关闭不报错
- 截图/Playwright 的 Web 回归沿用 §17（这次只改 Tk 与文档/版本）

### 18.2 边界

- Tk 仍是 Listbox 文本行（不是真列、不能点表头排序；用排序下拉代替）；每项字节进度仍只有整体进度 + 行状态
- Tk 不支持拖入路径（Web 仅文本路径拖入）；Tk 目录对远程浏览按原样（FTP/SFTP 浏览对话框已支持）
- 超过 3000 条时 Tk 同样只显示前 3000；没有 Web 那样的「加载更多」按钮（用分类/搜索）

---

## 19. 扫描提速（2026-12-25，v2.7.4）

用户反馈「扫描速度感觉比 FreeFileSync 慢很多」，并确认场景是 **本地 ↔ 本地**、比较方式 **时间+大小**，
要求三项优化都做。

### 19.1 做了什么

1. **FTP/SFTP 目录并行扫描**（`_scan_chunk` / `_scan_parallel`）
   - `FtpEndpoint.scan(..., workers=N)` / `SftpEndpoint.scan(..., workers=N)` 新增参数；`_plan_pair` 传
     `min(job["threads"], 4)`（默认 2）。每个扫描线程走线程本地连接（前面并发复制已经改成线程本地）。
   - 用 `ThreadPoolExecutor` + `wait(FIRST_COMPLETED)` 动态提交发现的子目录；文件过滤、保留名、进度、
     错误收集、停止语义与串行版一致；扫描现在也受「并发」数字影响（最多 4 条扫描连接）。
   - 同时修了 `FtpEndpoint.stat`：父目录还不存在（新嵌套目录尚未创建）时返回 None 而不是抛错；
     之前 FTP 上传到**新嵌套目录**会在预检阶段失败，并行测试暴露了这个老问题。
2. **记住 MLSD 不支持**：`FTPHelper._mlsd_ok`，同一条连接第一次 MLSD 失败后后面直接用 LIST，
   不再每个目录都白试一次 MLSD（省 1 个往返/目录）。
3. **本地扫描不再对每个文件 os.stat**：
   - Windows `DirEntry.stat()` 的 st_ino 是 0；以前为了 file id 对每个文件 `os.stat`。现在扫描只用
     `DirEntry.stat()` 拿 size/mtime（来自 FindFirstFile 缓存），file id 在 `_build_pair_items` 里**按需**补：
     基线同一路径且该侧 size/mtime 未变 → 复用基线 file id；新增/改过的文件才 `os.stat`。
   - **另一个大头**：`LocalEndpoint.scan` 原来对每个文件都调 `_is_junction(de.path)`（Windows 上是 lstat）；
     junction 只可能是目录，现在只对目录检查，文件不再做这个 syscall。
4. 界面「并发(复制)」标签改成「并发(扫描/复制)」。

### 19.2 验证（实跑）

- `pytest -q` → **270 passed**；`ruff` 通过；`check_bindings` → ERROR 0 / WARN 0；布局测试通过
- 新增测试：`test_ftp_parallel_scan_nested_dirs`（3 线程列嵌套目录并上传）、
  `test_ftp_helper_remembers_mlsd_unsupported`（MLSD 只试一次）、
  `test_file_id_reuse_skips_stat_for_unchanged`（未改文件不调 fill_file_id）
- 本机合成基准（6000 个文件 / 60 个目录，源码直接调用引擎）：
  - 本地纯扫描：**0.43s → 0.06s**（去掉文件上的 junction lstat 后）
  - 首次 build_plan：**1.23s → 0.79s**（含一次性 file id）
  - 无基线的第二次 build_plan：**1.15s → 0.80s**（真实场景第二次有基线还会再复用 file id）
- 删除守卫登记行号随代码移动更新为 `sync_core.py:437`。

### 19.3 边界

- 本地扫描仍是 Python 单线程；FTP/SFTP 才并行。6000 个全相同文件 build_plan 约 0.8s，仍比 C++ 的
  FreeFileSync 慢；想再快需要减少 equal 项的对象/to_dict 开销（未做）。
- 第一次同步仍要为每个文件取一次 file id（建立基线）；之后未改文件不再 stat。
- FTP/SFTP 扫描并行最多 4 条连接；「并发」默认仍 2。如果服务器怕连接多，把并发设 1 即退回串行扫描。

---

## 20. 原生计划热路径 + 深挖耗时点（2026-12-25，v2.7.5）

用户要求"再快一个数量级"，确认接受「计划 5～10x、复制 2～4x」后继续深挖。原生分类原型单独只带来
约 1.2x（因为分类只占 ~0.02s），随后按 profile 把真正耗时的地方逐个处理：

1. **原生分类（C++ / pybind11）**：`sync_native.cpp` → `sync_native.cp312-win_amd64.pyd`
   - `classify_batch(...)` 用 C++ 实现 time_size / size 两种比较、backup/mirror/update/two-way 的动作表、
     `_baseline_dirty` 语义、`needs_hash`（冲突且同大小→Python 再算哈希）。content 与 custom 回退纯 Python。
   - `sync_core._native_classify` 组装数组调用；异常/缺 pyd 自动回退。
   - `tests/test_sync_native.py` 用 4 模式 × 2 比较 × 2 删除门控 × 13 状态组合逐项对比纯 Python 结果。
   - 构建：`python setup_native.py build_ext --inplace`（MSVC BuildTools + pybind11 3.1.0，仅开发/打包侧）。
     打包 spec 的 hiddenimports 加 `sync_native`；pyd 随 exe 一起带，最终用户不需要编译器/额外安装。
2. **本地扫描不再调用过滤函数**：`build_filter` 没有任何过滤条件时返回 None；四种 scan 路径只在非 None 时调
   `passes_filter`，不再每文件 1 次函数+字典判断。
3. **保留名只看 entry 名字**：`is_reserved_name(name)`（只要父目录不是保留名——扫描时本来就从不进入
   `.transfer_versions`）替代每文件 `is_reserved_rel(rel)` 的 normalize/split/any。
4. **对比不再抢写任务锁**：`build_plan` 改用 `_compare_guard()` —— 只读 `find_active_task()` 检查是否有别的任务，
   不 `claim_task`、不写 SQLite；真正执行时 `execute` 仍用 `_task_lock` 抢锁。每次点「对比」省掉一次事务。
5. **「只看差异」下推到 API**：`SyncPlan.page(..., hide_equal=True)` 在服务端就过滤相同项；`/api/sync/plan`
   支持 `hide_equal=1`；Web 默认只看差异时请求带 `hide_equal=1`，Tk `_load_all_plan_rows` 同样传；点「全部」/
   取消只看差异时重新拉全量。等于/相同项不再进入 JSON / 前端树 / Tk Listbox。

### 20.1 实测（本机合成：6000 文件 / 60 目录，有基线，重复对比）

| 阶段 | v2.7.4 | 现在 |
|---|---|---|
| 本地扫描（两侧） | ~0.06s | ~0.03～0.05s |
| 生成计划（build_plan，有基线） | ~0.61s | **~0.13～0.17s**（约 3.5～4.5x） |
| 原生分类本身 | — | ~0.02s |

- 6000 文件纯扫描 0.05s 左右；`build_plan` 首次（无基线、含全量 file id）约 0.5～0.9s（波动大，受杀软影响）。
- Web 实际页面（908 个文件的演示数据，默认只看差异、服务端过滤）：点击「对比」到新计划出现约 0.43s
  （含快照推送等待，非纯引擎时间）。
- **复制段这轮没做原生**：纯 `copy2` 2 线程的地板约 3.83s/6000 小文件，当前引擎首次同步约 8.96s；
  原生批处理复制留待下一轮（目标仍是 2～4x）。

### 20.2 验证（实跑）

- `pytest -q` → **271 passed**；`ruff` 通过；`check_bindings` → ERROR 0 / WARN 0；`node --check web/app.js` 通过
- 原生分类与纯 Python 规则组合等价测试通过；FTP/SFTP/本地同步测试通过
- 删除守卫登记行号随代码移动更新为 `sync_core.py:456`

### 20.3 边界

- 3.5～4.5x 是**重复对比、有基线、数据全相同**的引擎时间；首次全量/差异多时提升更小（采集+建 PlanItem 仍在）。
- 计划对象仍是逐项 `PlanItem`；没有做 equal 项懒加载/完全对象化跳过——那是下一步才能继续往上推的点。
- 复制段未原生化；FTP/SFTP 的扫描并行与 MLSD 缓存、本地过滤跳过等沿用 §19。
- 原生扩展只构建 Windows x64 / CPython 3.12；其他 Python 版本需重新编译（缺 pyd 时自动回退纯 Python）。

---

## 21. 原生批量复制（本地↔本地新文件，2026-12-25，v2.7.6）

补上 §20.1 里留下的复制段：`sync_native.copy_new_files(tasks, workers, tmp_tag)`
（`CopyFileExW` 到目标同目录的临时文件 → 大小校验 → `MoveFileExW` 不覆盖改名 → 复核源文件 → 返回
目标 size/mtime/file_id），多线程在 C++ 侧跑。**只处理计划时目标不存在（`r_size is None` / `l_size is None`）
的本地↔本地新文件**；目标已存在（覆盖/进版本目录）、源文件变了、目标刚出现、复制失败都返回非 0，
留给原来的 Python 通用路径重新校验后执行；所以删除/版本/基线写回语义不变。

- 执行前 Python 只为这批任务建一次父目录（去重），并按 200 个文件分块调原生；每块结束更新进度/状态。
- 目标 file id 用 C++ 的 file index + Python 目标根目录的 `st_dev` 拼回与 `_file_id_of()` 完全相同格式。
- 原生结果逐项走 `_apply_outcome`（写基线、计数、进度）；被原生处理的项目从待办列表移除（修了首次接入时
  `_run_serial(ordered)` 重复跑的问题）。

### 21.1 实测（6000 个 1 字节文件 / 60 目录，首次同步，含建计划/建目录/写基线）

| 配置 | 之前（v2.7.5 通用路径） | 现在（原生批量） |
|---|---|---|
| 并发 2 | 8.96s | **6.53s**（约 1.37x） |
| 并发 4 | — | **5.45s**（约 1.64x） |
| 并发 8 | — | **5.37s** |

- 纯 `copy2` 2 线程地板 3.83s/6000；也就是说复制段的磁盘/杀软地板很近，原生把引擎从 8.96s 拉到
  5.4～6.5s，**没有达到最初说的 2～4 倍**，如实记录。
- 只加速「新文件」；覆盖/版本目录仍走 Python，因此日常增量（大量覆盖）提升更小。

### 21.2 验证

- `pytest -q`（见最终报告）→ 全部通过；本地同步测试 42 例全过
- 删除守卫行号、ruff、bindings、node --check 均继续通过

### 21.3 仍未做

- equal 项懒加载 / 减少逐文件 PlanItem —— 计划段 3.5～4.5x 后未继续。
- 覆盖类复制原生批处理；FTP/SFTP 复制仍走连接逐文件。

---

## 22. equal 项懒加载（2026-12-25，v2.7.7）

### 22.1 做了什么

- `SyncPlan` 拆成 `_real_items`（差异/冲突/错误，以及 content/custom 回退路径里的相同项）+
  `_equal_rows`（紧凑 tuple：pair_id、rel、两侧 size/mtime/precision、两侧 file id、baseline_dirty）。
- `SyncPlan.items` 改为属性：只有真正访问它时才把 `_equal_rows` 物化成 `PlanItem`，并按
  (目录对顺序, 相对路径) 合并排序；`real_items` 属性只给非懒项。
- `recount()` / `summary()` / `total()` 不物化 equal 项；`page(hide_equal=True)` 只过滤 `_real_items`；
  `category="equal"` 或「全部」（`hide_equal=False`）才物化（用户明确要看全部时）。
- `set_choice()` 用 `_real_items`；`execute` 的工作队列用 `_real_items`，懒 equal 行直接按
  `result.skipped += len(_equal_rows)` 计数，并在 baseline_dirty 时用 `_row_from_equal(t)` 写基线
  （不建 PlanItem）。清理备份独有列表与 Tk 摘要改用 `real_items` / `plan.total()`。
- 只有原生分类路径产出的 equal 行会懒加载；content 比较 / custom 模式回退 Python，仍为真实 PlanItem。

### 22.2 实测与结论（6000 文件 / 60 目录，有基线重复对比）

- `build_plan` 仍然约 **0.13～0.17s**（与 v2.7.6 同一量级）。原因：
  PlanItem 创建本来只占约 0.02s，equal 项主要成本在扫描 / 基线读取 / 原生数组与 Python 循环，
  懒加载省掉的不是大头。**这一项没有带来新的计划段加速**，如实记录。
- 收益在内存与界面：「只看差异」默认不建 equal PlanItem；只有点「全部/相同」或导出 CSV / 测试访问
  `plan.items` 时才物化；执行时 equal 行不再进工作队列。
- 全部测试通过（见 §22.3）；没有改变同步语义。

### 22.3 验证

- 本地/FTP/SFTP/CLI/native 等价测试 91 例通过；全量见最终报告

---

## 23. Web 状态即时推送（2026-12-25，v2.7.8）

- `WebBridge._state_wakeup = threading.Event()`；SSE 循环的 `time.sleep(0.3)` 改为
  `bridge._state_wakeup.wait(0.3)` + `clear()`，状态没变时仍按 0.3s 轮询，变了立刻醒。
- `SyncTab._notify_state()`：通过 `host.root.bridge._state_wakeup` 唤醒 SSE（Tk 档没有 bridge 自动 no-op）；
  在「开始对比 / 对比完成 / 对比停止 / 开始同步 / 同步完成 / 出错」时 set。
- 实测（908 文件演示数据、默认只看差异）：点击「对比」→ 新计划出现从 v2.7.7 的约 **0.43s** 降到
  约 **0.31s**（含快照链路；引擎本身的计划时间很短）。对 6000 文件的大计划，差距主要在引擎时间。
- `pytest`（本地/HTTP/CLI）54 例通过；ruff 通过。

### 23.1 仍未做/边界

- Tk 的 `_TICK_MS` 仍是 250ms（没有改成事件唤醒）；超大计划仍会受 Tk Listbox 重画限制。
- 计划段 CPU 瓶颈（扫描 / SQLite 基线读取 / Python 循环）不是这次改动的目标。

---

## 24. 网络盘（UNC / 映射盘）扫描卡慢（2026-12-25，v2.7.9）

用户反馈别的电脑（v2.7.8，右端是网络盘）扫描右端卡住、整体很慢。本地扫描路径对网络盘有两个
系统性劣势：

1. `_fill_side_file_ids` 对本地端每个新增/改动文件做 `os.stat` 取 file id；在 SMB 上每次 stat 都是
   一个网络往返。首次同步基线为空 → 右端每个文件都 stat，看起来像卡死。
2. 本地扫描是串行 `os.scandir`；在 SMB 上每个目录的列举也有往返，目录多时延迟叠加。

### 24.1 改动

- 新 `_is_network_path(path)`：`\\\\`/`//` 前缀，或 Windows `GetDriveTypeW` == `DRIVE_REMOTE`（映射盘）。
- `LocalEndpoint.fs_remote` 标记；网络盘侧 **跳过 `_fill_side_file_ids` 的逐文件 os.stat**（file_id 留空；
  重命名检测仍按大小+mtime→内容哈希工作，不依赖 file id）。
- 网络盘侧的本地扫描复用 `_scan_parallel`（`_scan_chunk` 增加 local 分支：线程池并行 `os.scandir` 子目录，
  仍不跟随符号链接/junction，保留原过滤与保留名逻辑）。
- 固定本地磁盘不受影响（仍单线程扫描、仍按需取 file id）。

### 24.2 验证

- 新增 3 测试：UNC 路径识别、`fs_remote=True` 时本地并行扫描、网络盘侧不调用 `fill_file_id`；
  本地同步测试 45 例通过
- 说明：只在本机模拟 `fs_remote=True` + 临时目录验证并行路径；没有真实 SMB/UNC 环境做端到端测速

### 24.3 边界

- 如果网络盘本身不可达/断线，`os.scandir` 仍会在系统调用里阻塞无法被 Stop 打断（Windows SMB 超时），
  这不是本次改动能消除的；先把网络盘连上或临时选本地目录。
- 并行扫描受「并发(扫描/复制)」控制（默认 2，最多 4 条扫描线程）；如果服务器/网络盘怕并发，可设 1。
- 网络盘侧 file id 为空，重命名检测退化为大小+mtime+内容哈希（本地固定盘仍用 file id）。

---

## 25. 原生本地/UNC 扫描器（2026-12-26，v2.7.10）

### 25.1 A 方案落地

- `sync_native.scan_local(root, workers, version_dir, tmp_tag, part_suffix)`（C++/Win32）：
  - `FindFirstFileExW`（`FindExInfoBasic` + `FIND_FIRST_EX_LARGE_FETCH`）递归目录；
  - C++ 线程池并行处理子目录（`workers` = 并发数，最多 4；沿用 `_scan_parallel` 的队列/等待模型）；
  - 不跟随 symlink/junction（只按 reparse tag 0xA000000C / 0xA0000003 判，其他 reparse point 按普通目录/文件处理，
    避免误跳过 OneDrive 之类的占位目录）；保留名跳过；返回 files/dirs/reserved/links/errors。
- `LocalEndpoint.scan` 优先调用原生扫描（任何异常自动退回 Python 扫描）；Python 侧只做过滤、建 Entry、
  进度回调；固定盘和 UNC/映射盘都走原生（不再区分）。
- 原生扫描期间没有逐目录进度回调（只在结束后报总数）；`stop_event` 只能在扫描返回后生效，这是当前边界。

### 25.2 实测（本机 6000 文件 / 60 目录）

| 阶段 | v2.7.9 | v2.7.10 |
|---|---|---|
| 本地纯扫描（一侧） | 0.03～0.05s | **约 0.01s** |
| build_plan（有基线，重复对比） | 0.13～0.17s | **约 0.14s**（变化不大，扫描已不是大头） |

### 25.3 B 的现状

- v2.7.6 已有 `copy_new_files` 原生批量（本地新文件）；本轮保留。
- 覆盖类原生复制之前试过一版，实测比 Python 通用路径慢（6000 覆盖：Python 22.6～25.2s，
  原生 29.7～32.4s），已回退，未在 v2.7.10 中启用；B 的覆盖/版本路径仍走 Python。
- 后续若继续做 B：需要重新设计版本目录批量迁移（当前逐文件 MoveFileEx 是瓶颈），不是简单把
  CopyFileEx 换进来。

### 25.4 验证

- 本地同步 + 原生等价测试 46 例通过；全量见最终报告
- 说明：本机没有真实 SMB 环境；原生扫描只在本机临时目录/模拟 UNC 标志下验证，真实网络盘速度需现场测。

---

## 26. 大计划差异列表加载（2026-12-26，v2.7.11）

用户现场：计划共 4,413,538 项，差异 15,757 项；Web 只加载 3000 项。原来差异列表也受 3000 上限限制，
且「全部/相同」会 `plan.items` 全量物化 equal 行（数百万 PlanItem）导致卡死。

### 26.1 改动

- Web：默认只看差异时 `maxRows` 上限从 3000 提到 **100,000**（差异/分类筛选）；「全部」（含 440 万 equal）
  和「相同」分类仍只加载 3000 起步，点「加载更多」按 50,000/3000 增长。
- Tk：只看差异/分类筛选时 `_load_all_plan_rows` 上限 100,000；全部/相同仍 3000。
- `SyncPlan.page` 不再为了「全部/相同」全量物化 equal：
  - `category="equal"` 直接切 `_equal_rows` 的当前页（只有极少数 real equal 时才归并）；
  - `category=""` 且 `hide_equal=False` 时用 `_page_merge` 按 (目录对, 相对路径) 归并真实项与紧凑行，
    只物化当前页；
  - `plan._items_cache` 仍保持 None，只有测试/CSV/显式 `.items` 才物化。
- 大差异（>3000 行）运行中不再每 250ms 全量重拉计划行（Web/Tk 都跳过运行中的逐项刷新），
  完成后统一刷新一次，避免 15k 行时轮询把界面拖死。

### 26.2 验证

- 新增 `test_lazy_equal_page_does_not_materialize_all`：50 个相同文件，`page(category="equal")`、
  `page(hide_equal=False)` 都只返回当前页且 `_items_cache is None`；`hide_equal=True` 返回空。
- `pytest` 目标测试 + CLI/native 9 例通过；ruff、node --check 通过。

### 26.3 仍未解决（下一步）

- **内存**：4.4M 的 equal 行仍全部是 Python 紧凑 tuple（约 GB 级）；baseline 仍 `load_sync_state`
  全量 dict；更大（千万级）需要磁盘化/流式计划与 baseline。
- 首次同步若 baseline 为空，`execute` 仍会为所有 equal 行写基线（4.4M 行）；本次未跳过。
- 100,000 行 DOM/Listbox 的渲染性能尚未压测；超过 10 万差异仍受上限。

---

## 27. 大计划 equal 行磁盘溢出（2026-12-26，v2.7.12）

### 27.1 改动

- 新增 `_EqualRows`（list 兼容）：默认收集 equal 紧凑行；超过 **200,000 行** 时创建临时 SQLite
  （`DATA_DIR\.sync_equal_*.sqlite`，`journal_mode=OFF / synchronous=OFF`，2000 行一批）并把已有行写入，
  之后的 equal 行直接落盘，不再常驻 Python tuple 列表。
- `build_plan` 把同一个 `_EqualRows` sink 传给 `_plan_pair` / `_build_pair_items`；小计划仍是纯 list 行为。
- `SyncPlan.page` 的 `_page_merge` 改为迭代 equal 行（store 只顺序读当前页所需行），不再依赖下标；
  相同/全部/合并分页都能走 SQLite；`plan._equal_rows` 仍支持 `len/iter/slice`。
- `execute` 的 skipped 计数与 baseline 写回直接遍历 `_equal_rows`（磁盘行逐条读），**没有跳过 baseline**。
- `SyncPlan.close()` 关闭并删除临时 SQLite；Tk 替换旧计划时释放。
- 边界：`build_plan` 的扫描结果 `lres/rres.files` 与 `baseline` 仍为内存 dict；本次只解决计划返回后的
  equal 行常驻内存，尚未做扫描/基线的流式 SQLite。更大规模还需要下一阶段。

### 27.2 验证

- 新增 `test_equal_rows_spill_to_sqlite_and_page`：20 行、threshold=3 触发溢出；`len/iter/slice`、
  `page(category=equal)`、`page(hide_equal=False)` 均正确，`_items_cache is None`。
- 全量 `pytest` → 276 passed；ruff 通过。

---

## 28. 大计划扫描/基线流式化（2026-12-26，v2.7.13）

### 28.1 改动

- `sync_native.scan_local(..., out_path)` 新增二进制输出模式：
  每个文件写 `uint32 rel 长度 + rel + int64 size + int64 mtime`；不再在 C++/Python 间传 4.4M 元组列表。
- 本地↔本地（含 UNC）扫描改走 `scan_stream_file`：
  - 扫描总数 ≤ 20 万：读回临时文件成 `ScanResult`，走原来的内存分类路径；
  - > 20 万（`_LARGE_PLAN_FILES`）：走 `_build_pair_items_large`，不建 `lres/rres.files` 字典、不 `load_sync_state`：
    - 扫描二进制逐条写临时 SQLite 的 `l` / `r` 表；
    - `ATTACH` 状态库，`sync_state` 直接在 SQL 里 JOIN（不再把 4.4M 基线读成 dict）；
    - 按 `(rel)` 逐行分类，仅差异项建 `PlanItem`；equal 行进 `_EqualRows`（超 20 万再溢盘）；
    - 重命名检测只用差异项 + 差异项基线行，保留原语义，不扫全表；
    - 目录创建/删除、基线消失、case 冲突（SQL `lower()` 近似，ASCII 覆盖）都在 SQL/差异集上完成。
- 大计划执行时：工作队列仍只有差异项；equal skipped 计数和 baseline 写回逐条读 `_EqualRows`（磁盘/列表），**没有跳过 baseline**。
- 小计划（≤20 万）也走二进制扫描再读回；实测 6000 文件扫描写文件+读回的开销可接受。

### 28.2 实测（本机 6000 文件 / 60 目录，强制 `_LARGE_PLAN_FILES=0` 走大路径）

- 大路径首次 build_plan：**0.81s**（小路径约 0.14s；大路径慢在 SQLite 建表/JOIN，但内存不再随文件数增长）
- 大路径有基线重复对比（全 equal）：**0.45s**
- 强制大路径执行 6000 拷贝：8.73s（与之前一致）
- 全量本地测试（48 例）在强制大路径下通过（含大小写冲突、重命名、覆盖、双向）

### 28.3 验证与边界

- `pytest -q` → **277 passed**；ruff 通过
- 本机无 4.4M 真实数据；20 万阈值以上的大路径只验证了 6000 文件强制分支与小阈值 spill 单测。
- 大路径分类仍是 Python 逐行（未用 C++ classify），4.4M 的耗时可能数分钟；但内存不再因 scan dict/baseline dict 线性爆炸。
- `case_errors` 大路径用 SQLite `lower()`（ASCII），非 ASCII 大小写冲突检测可能弱于内存版 `casefold()`。
- CSV 导出 / `plan.items` 仍会全量物化 equal 行；大计划不要点导出全部（下一步可改流式 CSV）。

---

## 29. 大路径 C++ 分类 + 首次 baseline 批量写入（2026-12-26，v2.7.14）

### 29.1 C++ 分块分类

- `_build_pair_items_large` 不再逐行调用 Python `R.classify`：每 5000 行组成一个 chunk，调用
  `_native_classify`（复用 `sync_native.classify_batch`），只有 `needs_hash`/content 模式或 native 不可用时
  才逐行走 Python；结果与内存路径一致（大小写冲突仍覆盖为 error）。
- 大路径仍是流式 SQLite 读取，只把 5000 行临时放进 `ScanResult`；不会重新建全量 dict。

### 29.2 首次 440 万 baseline 写入

- 没有跳过任何 equal 行的基线；改为专用批量路径：
  - `state_db.upsert_sync_equal_rows(rows)`：直接消费紧凑 equal tuple，不再每行构造 dict；
    每 5000 行一次 `executemany`，单事务提交；
  - `_EqualRows.iter_dirty()` / `_EqualSQLite.iter_dirty()` 只取 `baseline_dirty=1` 的磁盘行；
  - `execute` 在 equal 行 > 10 万时先 flush 其他基线操作，再流式调用上述方法；
  - `apply_sync_state_ops` 也从逐行 `conn.execute` 改为 `executemany`（通用基线写入也更快）。
- 大路径 equal 行仍逐条写（4.4M 行会真实写入，不会丢），但少了 Python dict 物化/逐句 SQL 执行。

### 29.3 验证

- `test_equal_baseline_bulk_path`：强制 `_EQUAL_BASELINE_BULK=0`，左右各 2 个 equal 文件、无基线首次同步，
  验证基线 2 行 `last_action=equal`，随后删除左端文件能识别为 `right_after_left_delete`（说明基线确实写进去了）。
- 全部本地测试（48 例）在 `_LARGE_PLAN_FILES=0` 强制大路径下通过；全量 `pytest` → **278 passed**；ruff 通过。
- 6000 文件强制大路径：build_plan **0.81s→0.69s**；有基线重复对比 **0.43s**；执行 6000 拷贝 7.59s。
- 仍未在 440 万真实数据上验证；大路径 `case_errors` 仍用 SQLite `lower()`（ASCII 近似）。

---

## 30. 4.4M 合成压测 + 收口（2026-12-26，v2.7.15）

### 30.1 改动

- 大路径大小写冲突改为 **Unicode `str.casefold()`**：写入 `l/r` 表时存 `cf` 列，按 `cf` 分组找重复；
  不再用 SQLite `lower()` 的 ASCII 近似。
- CSV / `all_rows()` 改为 `SyncPlan.iter_rows()` 流式归并（真实项 + equal 行），Tk `plan_csv_text` 逐行产出，
  不再为导出先建 4.4M 个 `PlanItem`；CSV 文本本身仍是一次性字符串（极大时内存仍高，但不再是 PlanItem 对象）。

### 30.2 合成压测（`D:\AI\99-temp\scale_large_plan.py`，仅元数据，不落真实文件）

- 直接生成 4.4M 条二进制扫描记录（左右各一份）+ 空 baseline，调用 `_build_pair_items_large`，全部 equal：
  - 20 万：12.56s
  - 100 万：86.31s
  - **440 万：310.30s**（约 5.2 分钟；items=0，equal=4,400,000，已溢到临时 SQLite）
- 4.4M equal baseline 批量写回（`upsert_sync_equal_rows`，真实 SQLite 临时库）：
  **67.88s**，写入 4,400,000 行（**没有跳过任何行**）。
- 注意：这是元数据合成测试，不含真实磁盘/网络扫描、hash、文件复制；但证明分类与 baseline 路径在 440 万行规模下可完成。

### 30.3 验证

- 强制 `_LARGE_PLAN_FILES=0` 的本地测试 49 例通过（含大小写冲突，现在用 casefold）。
- 全量 `pytest` → **278 passed**；ruff 通过。
- 仍未做 440 万**真实文件/网络盘**端到端测试；真实扫描/复制耗时另计。

---

## 31. 4.4M 大路径性能再压（2026-12-26，v2.7.16）

- `_iter_scan_bin` 改用 `mmap` + `struct.unpack_from`，减少 4.4M 条记录的 3 次 `read` 调用。
- 大路径 SQL：
  - `l` / `r` 改 `WITHOUT ROWID`；`INSERT` 不再 `OR REPLACE`；
  - 主查询改 `l FULL OUTER JOIN r` + `COALESCE(l.rel,r.rel)`，去掉 `UNION` 临时表；
  - 大小写冲突改用 `l JOIN r ON l.cf=r.cf AND l.rel<>r.rel`（不再全表 GROUP BY）。
- 批量阈值：扫描二进制→SQLite 20000 行/批、C++ 分类 20000 行/chunk、equal 溢盘 20000 行/批；
  `upsert_sync_equal_rows` 默认 batch 20000。

### 31.1 合成压测（同 §30 脚本，全 equal、空 baseline）

| 规模 | v2.7.15 | v2.7.16 |
|---|---|---|
| 20 万 | 12.56s | **8.88s** |
| 100 万 | 86.31s | **35.11s** |
| 440 万 | 310.30s | **116.70s**（约 2.66x） |

- 4.4M equal baseline 批量写入：67.88s → **64.99s**（batch 20000）。
- 仍是合成元数据；真实磁盘/网络扫描、复制未含。
- 全量 `pytest` → 278 passed；强制大路径本地测试 49 例通过；ruff 通过。

---

## 32. 大路径 raw chunk 分类（不建 equal Entry）（2026-12-26，v2.7.17）

- `_build_pair_items_large` 的 chunk 不再为每个 equal 行创建 `Entry`：
  - 主查询后只保存原始 `(rel, l_size,l_mtime,l_prec,l_fid, r_..., base_row)`；
  - 新增 `_native_classify_raw`：直接由原始行构建 C++ 数组，不建 `ScanResult`/Entry；
  - 只有 `needs_hash`、大小写错误、非 equal 差异项或 content/custom 回退时才创建 Entry。
- 4.4M 全 equal 合成压测（同 §30 脚本）：
  - 20 万：8.88s → **4.54s**
  - 100 万：35.11s → **23.89s**
  - 440 万：116.70s → **105.37s**
- 仍未取得 FreeFileSync 同场景实测（安装程序需要交互/UAC，未能本机安装）；
  `pytest` 278 passed、强制大路径 49 例通过、ruff 通过。

---

## 33. 大路径 baseline 延迟建 dict（2026-12-26，v2.7.18）

- 主查询后不再为每一行把 `sync_state` 的 12 列 `dict(zip(...))`；chunk 保存原始 tuple：
  - `_native_classify_raw` 直接从 tuple 构造 C++ 基线数组；
  - 只有 `nat is None`（content/custom）、大小写错误、非 equal 差异项或重命名检测需要时才建基线 dict；
  - 基线 file id 复用（l/r size+mtime 一致）也从 tuple 下标判断。
- 这样有 4.4M baseline 的常见场景不再为全部 equal 行分配 440 万个 dict。
- 合成压测：
  - 20 万空 baseline：约 7.3s（本机稳态；之前一次性 4.54s 受缓存影响）
  - 20 万已有 baseline：**9.67s**（items=0，equal=200000；含 JOIN 与 tuple 解析）
  - 4.4M 空 baseline：仍为 **105.37s**（v2.7.17 同路径，本轮未重测 4.4M baseline）
- 全量 `pytest` → 278 passed；强制大路径本地测试 49 例通过；ruff 通过。
- FreeFileSync 同机基准仍未取得（安装程序需要交互/UAC）；目标未标记完成。

---

## 34. 空 baseline 查询裁列（2026-12-26，v2.7.19）

- 大路径在 attach 状态库后，不再只看“表存在”，而是查
  `SELECT 1 FROM base.sync_state WHERE pair_id=? LIMIT 1` 判断该目录对是否真有 baseline。
- 没有 baseline 时，主查询不选 12 个 baseline 列，也不建 12 个 NULL 的 `base_vals` 元组；
  `_native_classify_raw` / `_flush_chunk_raw` 全程按 `None` 处理 baseline。
- 有 baseline 时行为不变（仍按 tuple 延迟建 dict）。
- 本机基准波动较大：
  - 20 万空 baseline：4.42～6.81s
  - 100 万空 baseline：23.89～41.47s
  - 440 万空 baseline：105.37～168.31s（最新一次 168.31s）
  波动可能来自磁盘/杀软/多次压测后的系统状态，不能把最新一次当稳定收益。
- 全量 `pytest` → 278 passed；强制大路径 49 例通过；ruff 通过。
- FFS 安装仍受阻：14.14 使用 Inno Setup 7.1.1，innoextract 1.9 与 innounp 2.67 均不支持；
  `/DIR` 在免费版会弹“仅商用版有效”的对话框。目标仍未完成。

---

## 35. FreeFileSync 14.14 同机基准（2026-12-26，v2.7.20）

### 35.1 环境与数据

- 用户授权将 FreeFileSync 免费版安装到默认 `C:\Program Files\FreeFileSync`；实际安装 **14.14**。
- 数据：`D:\AI\99-temp\ffs-bench`，左右各 150,000 个 1 字节文件（50 目录/侧），共 300,000 文件。
- 模式：两侧完全相同；比较 = **时间+大小**；FFS Mirror（无差异）；本工具 backup + time_size、空 baseline。
- FFS batch 配置经修正（`<Include><Item>*</Item></Include>`、`SizeMin/Max Unit="None"`、`TimeSpan Type="None"`、
  `Differences` 四方向属性、`Batch` ErrorDialog/PostSyncAction）后，日志确认“找到 300,100 个项目”。

### 35.2 实测

| 工具 | 300k 文件（150k 两侧）对比/生成计划 |
|---|---|
| FreeFileSync 14.14 | **1.52 / 1.57 / 1.65s**（3 次，日志确认 300,100 项） |
| 本工具 v2.7.19/20 | **2.75～4.50s**（多次，受磁盘/杀软影响） |

结论：**本工具目前比 FFS 慢约 1.7～3 倍，未达到“不慢于 FreeFileSync”。**

### 35.3 本轮小优化

- 无 baseline 时，`_native_classify_raw` 不再构造 7 个空的基线数组，直接传空向量；
  C++ `classify_batch` 支持 `base_has` 为空（全按无 baseline 处理）。
- 这是为缩小差距做的局部优化；基准波动大，尚未证明它单独能改变上述结论。
- 全量 `pytest` → 278 passed；ruff 通过。

---

## 36. 50 万以内大路径改用内存 SQLite（2026-12-26，v2.7.21）

- `_build_pair_items_large` 在总文件数 ≤ 50 万时用 `sqlite3.connect(":memory:")` 做 l/r 表与 JOIN，
  不再落磁盘临时库；>50 万仍用临时 SQLite 文件（保证 4.4M 级内存可控）。
- 300k 文件（150k 两侧）实测本工具 build_plan：**2.75～2.89s**；FFS 14.14 同数据 **1.52～1.65s**。
  仍比 FFS 慢约 1.7～1.9x，目标未达成。
- 无 baseline 时 C++ `classify_batch` 接受空 `base_has` 向量，Python 不再构造 7 个空基线数组。
- 全量 `pytest` → 278 passed；ruff 通过；本机已装 v2.7.21。

---

## 37. 60 万以内改走原生扫描 + 内存 PlanItem（2026-12-26，v2.7.22）

- C++ `scan_local` 新增 `collect_limit`：worker 先收集内存列表；超过上限才把已有项写入二进制临时文件并继续落盘；
  返回 files 列表 + count。避免 30 万级文件先写二进制再读回。
- `scan_stream_file(..., collect_limit)`；`LocalEndpoint.result_from_list()` 把内存列表直接建成 `ScanResult`。
- 本地↔本地：两侧均未溢出且合计 ≤60 万时走内存路径（`_build_pair_items`，`fill_ids=False`），
  >60 万才走二进制 + SQLite 的大路径；≤20 万仍填 file id，20～60 万不填（大路径本来也只给差异项填）。
- 300k（150k 两侧）实测本工具 build_plan：**2.58～2.78s**（v2.7.21 为 2.75～2.89s）；
  FFS 14.14 同数据仍为 1.52～1.65s，**未达标**。
- 全量 `pytest` → 278 passed；ruff 通过；本机已装 v2.7.22。

---

## 38. 无 baseline 的内存 raw 分类（2026-12-26，v2.7.23）

- 20～60 万、无 baseline、time_size/size 的本地↔本地走 `_build_pair_items_mem`：
  - 直接用原生扫描的 files 列表建 `rel→(size,mtime)`，不建 `ScanResult/Entry`；
  - 分块调用 `_native_classify_raw(has_base=False)`；equal 行直接 append，差异才建 PlanItem；
  - 小计划（≤20 万）仍保留 file id 填充，避免破坏 file id 复用测试；
  - 有 baseline 或 content/custom 仍走原 `_build_pair_items`。
- 避免 raw 路径前重复 `result_from_list` 建 30 万个 Entry；casefold 映射改为字符串/列表混合，减少 15 万个临时 list。
- 300k 文件实测 build_plan：**1.81～1.87s**（v2.7.22 为 2.58～2.78s）；FFS 14.14 同数据 1.52～1.65s。
  **仍慢约 1.1～1.2 倍，目标未达成。**
- 全量 `pytest` → 276 passed / 2 skipped；ruff 通过；本机已装 v2.7.23。

---

## 39. raw 内存分类去掉重复 dict 查找（2026-12-26，v2.7.24）

- `_build_pair_items_mem` 的 chunk 先存 `(rel, l, r)`，分类循环不再二次 `lmap.get/rmap.get`；
  30 万行省约 60 万次 dict 查找。
- 300k 文件实测（多次）：本工具 build_plan **1.11～1.20s**；
  FFS 14.14 同数据近期多次 **1.52～1.86s**（机器负载有波动）。
  **这一场景（本地↔本地、无 baseline、time_size、全相同、300k）本工具已快于 FFS 约 20%～35%。**
- 但 4.4M 级仍走 SQLite 大路径（v2.7.17 合成 105s，未在 4.4M 真实文件上对比 FFS），目标仍未完成。
- 全量 `pytest` → 278 passed；ruff 通过；本机已装 v2.7.24。

---

## 40. 把无 baseline 内存 raw 路径扩到 600 万（2026-12-26，v2.7.25）

- `_MEDIUM_SCAN_LIMIT` 300k→**300 万/侧**；`_MEDIUM_PLAN_FILES` 60 万→**600 万**（无 baseline 时）。
- 有 baseline 时仍只对 ≤60 万用内存路径；超过则走 SQLite 大路径，避免把 4.4M baseline 读成 dict。
  新增 `state_db.has_sync_state(pair_id)`（`SELECT 1 LIMIT 1`）用于快速判断。
- 300k 实测仍为 **1.23s** 左右，FFS 同数据近期 1.5～1.86s；该场景保持快于 FFS。
- **4.4M 无 baseline 现在会走内存 raw 路径**（如果两侧均未溢出）；但本机没有 4.4M 真实文件，
  未做实际测速/内存峰值验证。有 baseline 的 4.4M 仍走 SQLite 大路径，仍是短板。
- 全量 `pytest` → 278 passed；ruff 通过；本机已装 v2.7.25。

---

## 41. 4.4M raw 分类：equal 行内存阈值 + 减少逐行对象（2026-12-26，v2.7.26）

- `_EqualRows` 默认溢盘阈值 20 万→**250 万**：4.4M（两侧各 220 万）无 baseline 的 equal 行
  留在内存，不再为 220 万行反复 SQLite insert/commit。
- `_build_pair_items_mem` 不再为每行先建 `left_side/right_side` 元组；只有 Python 回退分支需要时才建。
- 合成元数据（两侧各一半，无 baseline，time_size，全 equal；**不含真实扫描**）：
  - 100 万：8.20s → **3.01s**
  - 440 万：42.31s → **14.69s**（equal=2,200,000，`store=False`）
- 300k 真实文件实测仍约 1.2s，FFS 同数据 1.5～1.86s。
- 注意：4.4M 是合成元数据，不含真实扫描/IO；FFS 4.4M 真实文件也未测（只测了 300k）。
  4.4M 有 baseline 仍走 SQLite 大路径；目标仍未完成。
- 全量 `pytest` → 278 passed；ruff 通过；本机已装 v2.7.26。

---

## 42. raw 路径跳过纯小写文件名的 casefold 映射（2026-12-26，v2.7.27）

- 无 baseline 内存 raw 路径在扫描文件时判断 `rel.islower()`：
  - 若两侧文件名全部为小写（不含大写字母），不可能出现“仅大小写不同”的冲突，跳过 2.2M 的
    casefold 字典构建与比对；
  - 有任何大写则仍走原 casefold 检测，语义不变。
- 合成元数据（不含真实扫描）：
  - 100 万：3.01s → **2.83s**
  - 440 万：14.69s → **13.39s**（equal=2,200,000，store=False）
- 300k 真实文件仍约 1.1～1.2s，FFS 1.5～1.86s；4.4M 真实文件仍未测，有 baseline 仍走 SQLite。
- 全量 `pytest` → 278 passed；ruff 通过；本机已装 v2.7.27。

---

## 43. 4.4M 真实文件同机实测（本地 + UNC/SMB，2026-12-26，v2.7.28）

### 43.1 数据

- `D:\AI\99-temp\ffs-bench-4m`：左右各 2,200,000 个空文件（50 目录/侧），共 **4,400,000 个真实文件**。
- 比较 = 时间+大小；两侧完全相同；FFS Mirror batch；本工具 backup + time_size。

### 43.2 本地磁盘

| 工具 | 耗时 |
|---|---|
| FreeFileSync 14.14 | **339s（5:39）**；日志找到 4,400,100 项 |
| 本工具 v2.7.27（无 baseline） | **28.63s**（build_plan） |

### 43.3 回环 UNC/SMB（`\\localhost\D$\...`）

| 场景 | FFS 14.14 | 本工具 |
|---|---|---|
| 无 baseline build_plan | 190.15s（3:09；日志 4,400,100 项） | **18.02s**（单独测） |
| 无 baseline plan+execute（写 2.2M baseline） | 190.15s（FFS 不写 baseline） | **55.91s**（plan 29.10 + execute 26.82） |
| 已有 baseline build_plan | 190.15s | **95.70s** |

- 首次同步端到端：本工具 **55.91s** vs FFS **190.15s** → 约 **3.4 倍快**（且本工具额外写了 220 万 baseline 行）。
- 已有 baseline 对比：本工具 **95.70s** vs FFS **190.15s** → 约 **2 倍快**。
- 修复：有 baseline 且文件数 >60 万时，扫描必须按 `_MEDIUM_BASELINE_PLAN_FILES/2` 的收集上限落二进制，
  不能沿用无 baseline 的 300 万上限（否则大路径读到空二进制）；现在 `has_base` 在扫描前判断。

### 43.4 边界

- UNC 是回环 SMB，不是真实局域网/广域网延迟；真实网络盘需要现场数据。
- “更大”（>4.4M）未测；无 baseline 内存 raw 路径理论上限 600 万（`_MEDIUM_PLAN_FILES`），
  超过会回落 SQLite 大路径。
- 4.4M 内存峰值未测。

---

## 44. 原生扫描/复制释放 GIL（2026-12-26，v2.7.29）

用户截图：v2.7.28，右端 `Z:\PACS-Data`（映射网络盘），「正在扫描两端… 0%」且窗口“未响应”。

- 根因：`sync_native.scan_local` / `copy_new_files` 在 C++ 线程池等待期间一直持有 Python GIL；
  Tk/Web 的主线程无法运行，窗口因此“未响应”，停止按钮也点不动。
- 修复：两处线程池的启动/join 用 `py::gil_scoped_release` 包住，C++ 工作线程不碰 Python 对象；
  返回前重新持有 GIL。
- 验证：在 Python 线程里扫描 `\\localhost\D$\...\ffs-bench-4m\left`（2,200,000 文件），主线程每 50ms
  tick 一次：扫描 2.01s，共 40 次 tick，最大间隔 **0.064s**（修复前会被 GIL 卡住整个扫描时间）。
- 注意：原生扫描仍没有逐目录进度回调，扫描结束前进度条可能停在 0%；Stop 也不能中断已经进入
  `FindFirstFileExW` 的原生扫描，只能等它返回。

---

## 45. 大计划分类阶段状态与百分比（2026-12-26，v2.7.30）

用户截图：右端已发现 4,397,781 个文件（2,327,735.8 MB），「扫描中」和 0% 不再变化。

- 这不是扫描还在跑：大路径先把二进制扫描结果插入 SQLite 的 l/r 表，`_rprog` 的最终计数就是
  4,397,781；之后进入 FULL OUTER JOIN + 分类，旧 `_status_text` 只识别 `phase="scan"`，
  分类阶段回落到固定 message，所以画面一直显示“扫描中：右端已发现 ...”，进度条也永远 0%。
- 修复：
  - `_build_pair_items_large` 分类开始立即发 `phase="classify"`，并带 `total=max(左,右计数)`；
  - 每 1000 行发已处理数量；内存 raw 路径也带 total；
  - `_status_text` 对 classify 显示“正在生成计划：已处理 x / y 个文件”；
  - Tk 进度条在 comparing/classify 阶段按 files/total 计算百分比。
- 大路径本身没有变慢；4.4M 有 baseline 的 UNC 实测仍需约 96s，期间界面现在能看到分类进度。

---

## 46. 900 万级测试构建（2026-12-26，v2.7.31）

- `_MEDIUM_SCAN_LIMIT` 300 万→**500 万/侧**；`_MEDIUM_PLAN_FILES` 600 万→**1200 万**（仅无 baseline）。
- `_EqualRows` 溢盘阈值 250 万→**500 万**：8.8M（两侧各 440 万）合成 raw 分类的 440 万 equal 行不再落 SQLite。
- 8.8M 合成元数据（无 baseline，time_size，全 equal，不含真实扫描）：
  - v2.7.30 路径会落 SQLite；改后 **28.87s**（equal=4,400,000，store=False）。
- 这是让用户先在那台 PACS 电脑上试的测试构建：只覆盖无 baseline 的 time_size/size raw 内存路径；
  有 baseline、custom/content 仍是 SQLite/Python 路径，**目标未完成**。

---

## 47. 有 baseline 的 raw 内存路径（2026-12-26，v2.7.32）

- `_build_pair_items_mem(..., baseline=...)`：把 baseline 行转成 `_native_classify_raw` 需要的元组，
  走 C++ 分类、equal 行直接进 `_EqualRows`；基线 dirty 由 C++ 返回。
- 仅对 `time_size/size` + backup/mirror/update/two-way 且 sync_native 可用时启用；
  custom/content/non-native 仍走原路径。
- 有 baseline 时扫描收集上限改为 `_MEDIUM_SCAN_LIMIT`（raw 可用时），超过 1200 万总文件才落二进制/SQLite。
- 4.4M 真实文件、回环 UNC/SMB、已有 baseline：build_plan **88.56s**（v2.7.31 大路径 95.70s），
  FFS 同数据 190.15s；**未覆盖 9.2M 真实数据与 custom/content，目标未完成**。
- 全量 `pytest` → 278 passed；ruff 通过；本机已装 v2.7.32。

---

## 48. 原生扫描实时进度 + 默认扫描线程翻倍（2026-12-26，v2.7.33）

- C++ `scan_local` 增加全局原子计数 `scan_status()`（文件数/字节）；worker 每扫一批目录更新。
- Python `scan_stream_file(..., progress=)`：有 progress 时在后台线程调 native，主线程每 0.2s 读
  `scan_status()` 并调用 progress；扫描结束再补一次最终计数。
- `_plan_pair_local_stream` 把 `_lprog/_rprog` 传给原生扫描，所以界面在原生扫描期间显示
  “扫描中：左/右端已发现 N 个文件（M MB）”，不再固定 0 文件。
- 扫描 worker：默认 `threads*2`、上限 8（原为 threads、上限 4）；复制 worker 仍按 threads。
- 验证：2.2M 文件 UNC 扫描 1.20s，收到 5 次进度事件；全量测试 278 passed。

---

## 49. 所有模式共享 raw 内存路径（2026-12-26，v2.7.34）

- `raw_ok` 不再限制 compare/variant：备份、镜像、更新、双向、自定义以及 content/time_size/size 都进入
  `_build_pair_items_mem`（本地↔本地、两侧未溢出、≤1200 万总文件）。
- `_build_pair_items_mem` 的 Python 分支支持 content 哈希、custom 动作和 baseline；
  equal 行条件改为 `cat == CAT_EQUAL`，content equal 的哈希结果不再把 equal 行误转成 PlanItem。
- 仍未解决：>1200 万回退 SQLite；content/custom 会逐文件在 Python 分支（不做 C++ 分类）；
  同步执行没有批处理加速。全量 `pytest` 278 passed；ruff 通过；目标未完成。

---

## 50. 复制 worker 翻倍（2026-12-26，v2.7.35）

- 本地批量复制（新文件原生 `copy_new_files`）worker 从 `threads`（上限 8）改为 `threads*2`（上限 8）；
- 覆盖/删除/版本仍走通用 Python 路径；只提高新文件复制并发，不改变语义。
- 全量 `pytest` 278 passed；ruff 通过；目标未完成。

---

## 51. 无上限流式重构（2026-12-26，v2.7.36，内部验证版；未做用户现场验收）

### 51.1 架构

- **本地/UNC 对比只剩一条热路径**：原生扫描 → 外部排序（每块最多 50 万条，块数随总量增长，
  内存不随文件数线性增长）→ 原生三路归并（两侧已排序扫描流 + SQLite baseline 顺序流）→
  C++ 分类 → equal / diff / gone 紧凑二进制计划文件。扫描与合并不按模式或文件数切换路径。
- **所有五种模式共用**：verdict/action 表由 Python 按 `sync_rules.action_for` 生成后传给原生合并，
  因此 backup / mirror / update / two-way / custom 与 time_size / size / content 都走同一流式合并；
  content 模式只在规则确实需要时由 C++ 计算两端 SHA-256（baseline 证明两端未变时不重读文件）。
- **删除固定阈值**：本地路径不再有 `_MEDIUM_SCAN_LIMIT`、`_MEDIUM_PLAN_FILES`、
  `_MEDIUM_BASELINE_PLAN_FILES`、`_LARGE_PLAN_FILES` 或 `_LARGE_SQLITE_MEMORY` 的文件数/模式分支；
  非 Windows / 无原生扩展时只有一个流式二进制 + SQLite 兜底路径。
- **equal 行不建 Python 对象**：`_BinaryEqualRows` 只持有临时数据/索引文件；分页按索引 seek。
  baseline 写回用原生 `write_equal_baseline`（一条事务 + 预处理语句；无 baseline 的首次写用
  `INSERT OR REPLACE`，兼顾并发窗口），
  不再把 460 万行元组搬进 Python。
- **执行端批处理**：本地/UNC 的新增与覆盖走 `copy_local_batch`；覆盖先由
  `prepare_overwrite_batch` 校验两端并按单线程移入版本目录（Windows 上并发改名严重退化），
  再并发复制；删除走 `move_to_version_batch`（单线程移版本目录）。
- **备份日期副本**：backup 模式右端较新时不再覆盖右端，而是保留右端原文件，把左端内容另存为
  `原名_YYYYMMDD.扩展名`；同日同内容已存在则跳过，不同内容依次 `_1`、`_2`。
  本地批量走 `copy_dated_batch`，其他端点走 `_copy_dated_item`。
- **真实进度与取消**：原生扫描/排序/合并/写基线/复制/删除都提供原子计数；Python 轮询并回调
  `phase=scan|sort|classify|baseline|run`；Tk/Web 在扫描期显示已发现数量/字节并跑马灯，
  排序、生成计划、写基线、复制删除按真实计数显示百分比；停止按钮调用原生取消标志，
  `CopyFileExW` 复制过程中也可取消。

### 51.2 实测（本机，Windows / NTFS；PACS 真实路径不存在，以下不是用户现场验收）

- **已有 4.4M 真实文件（每侧 2.2M），回环 UNC/SMB**：
  - 无 baseline 计划：v2.7.35 16.88s → v2.7.36 **16.21s**（同机波动 11.9～16.2s）；
  - 已有 2.2M 行 baseline 计划：v2.7.35 **82.23s** → v2.7.36 **19.79s**（同机波动 13.1～19.8s）；
  - 有 baseline 计划+执行（全 equal）：19.59s + 0.13s = **19.71s**；
  - 无 baseline 计划+执行（首次写 2.2M 行 baseline）：16.42s + 13.82s = **30.24s**。
- **9.2M 合成扫描记录（两侧各 4.6M，非真实文件系统扫描；用来覆盖 920 万项目规模）**：
  - 两侧外部排序：6.78s + 6.82s；
  - 无 baseline 合并：backup/time_size 17.05s；五种模式 × time_size/size 共 10 组 16.71～18.59s；
  - 4.6M 行 baseline 合并：五种模式 × time_size/size 23.13～28.29s；
  - 有 baseline 的 content 模式（两端相对 baseline 未变，不触发哈希）：五种模式 23.13～26.08s；
  - 首次写 4.6M 行 equal baseline（plain INSERT）：40.91s。
  - **边界**：合成 9.2M 测的是排序/合并/分类与 baseline 流，不含真实 9.2M 文件系统扫描；
    真实文件扫描只验证到 4.4M，不能把 9.2M 合成结果当作真实 9.2M 端到端验收。
- **本地批量执行（1 万文件、10 目录）**：
  - 新增复制 8.48s；覆盖+版本化 11.85s；删除（移版本目录）7.77s；
  - 备份日期副本 1 万文件首次 19.75s，第二次同内容跳过约 16.2s（该值在跳过时不再重复写 baseline 前测得）。
- **全量测试**：`pytest -q` → **282 passed, 1 skipped**；`ruff check .`、`compileall -q`、
  `tools/check_bindings.py`（ERROR 0 / WARN 0）、`node --check web/app.js` 均通过。
  `v2.7.36` exe 已重建，安装包已生成（完整版 SHA256 `28a108ec...`，轻量版 `65b522ff...`）。

### 51.3 仍未覆盖 / 未完成

- 用户现场 `D:\BL-PACS\PACS-Data` / `Z:\PACS-Data` 不可达；9.2M 合成不是现场真实数据。
- FTP/SFTP 端点仍走 Python 逐条路径，未纳入原生批处理；本次目标是本地/UNC PACS 网络盘。
- diff 行仍以 PlanItem 列表进入 Python；equal 行已不建对象，但“差异数本身达到 920 万”的极端场景
  仍会线性占用 Python 内存，未做磁盘化 diff 存储，不能宣称所有 920 万全差异场景已达标。
- 9.2M 无 baseline 的 content 模式需要真实文件哈希，未做 920 万规模实测；有 baseline 未变时已验证不重读。
- 未重新打包/安装 exe，未做 Tk/Web 人工点击冒烟。

---

## 52. 现场反馈后的执行进度与写基线修复（2026-12-27，v2.7.37，未现场验收）

### 52.1 现场反馈（v2.7.36，用户截图）

- 4,745,539 项（相同 4,399,781、仅左端新 345,758），对比耗时 92.754s；
- 同步中显示 `3690 / 345758（复制 0，删除 0，失败 0）0.0 / 172712.4 MB`、0%；
- 用户反馈右端查询慢、期间有卡顿、同步速度慢。

### 52.2 已定位并修改

1. **进度假 0**：原生批处理只上报 `done`，`copied/bytes/deleted/versioned` 要等 5000 项
   Python 批次结束才回填。现 C++ 增加 `g_batch_copied/bytes/failed/deleted/versioned`，
   `batch_status()` 一次返回，`_run_native_batch` 实时合并到界面进度。复制成功每项即增加
   已复制数与字节数，不再等整批结束。
2. **同步写基线过慢**：同步执行原来沿用 `DB_BATCH_SIZE=200`，35 万项会做约 1700 次
   小事务。现 `_BaselineBatch` 支持独立批大小，执行阶段用 **5000 条/事务**；配置/清理等
   小操作仍用 200。100k 新增文件实测 **84.65s → 51.42s**。
3. **复制并发**：默认 `threads=2` 时复制 worker 从 4 提到 **8**（`min(max(threads*2,8),24)`）。
   回环 SMB 5,000×64KB 实测：4 worker 22.20s、8 worker 19.77s、16 worker 18.52s、
   32 worker 16.95s；网络吞吐仍是主要瓶颈，不能靠继续加线程线性提速。
4. **扫描并发回退**：曾尝试把远程扫描 worker 从 4/8 提到 8/16，结果回环 UNC 4.4M
   计划从约 18.6s 退化到 104.46s（SMB 目录列举争用）；已恢复 `threads*2`、上限 8。
   因此“右端比左端慢”不能靠加扫描线程解决，保持原并发。
5. 本机复测：10k 新增 8.48s→**5.67s**；10k 覆盖+版本化 11.85s→**9.55s**；
   10k 删除移版本 7.77s→**3.50s**；4.4M UNC 无 baseline 计划约 **18.6s**（波动 16～19s）。

### 52.3 仍未解决

- 现场 168GB / 34.5 万文件的实际复制吞吐受 SMB 与磁盘限制，未在本机同数据验证；
  需用户在目标机用 v2.7.37 重跑并回传进度截图/日志。
- 右端查询慢（92.75s）仍未达到与 FFS 同数据持平的证明；本机无法访问现场 Z:。
- 仍未做 Tk/Web 人工点击冒烟与现场验收。
- v2.7.37 已构建 exe / 完整安装包 / 轻量版到 `delivery\文件传输工具-v2.7.37\`
  （完整版 SHA256 `be602ae3...`，轻量版 `d8220880...`），未在用户现场运行。

---

## 53. 运行日志与停止后续跑（2026-12-27，v2.7.38，未现场验收）

### 53.1 运行日志

- 每次对比/同步生成独立日志：`data\.ftp_transfer_logs\sync-<任务名>-<YYYYMMDD-HHMMSS>-<compare|run>.log`
  （打包 exe 在 Program Files 不可写时落到 `%LOCALAPPDATA%\文件传输工具\data\.ftp_transfer_logs\`）。
- 日志内容：版本、模式、比较方式、容差、线程、目录对数；扫描/排序/生成计划/写基线/执行阶段
  每秒一条进度，带已处理数、字节、MB/s、文件/s、耗时；结束写总耗时、总字节、总速度、复制/删除/
  失败/跳过计数；异常写 traceback。界面日志第一行显示本次日志完整路径。
- 自动清理：每次新运行前清理 `sync-*.log`，保留规则为 **14 天、最多 80 个文件、总计最多 20MB**，
  超出的旧日志自动删除。无头 CLI 的 `sync-<任务名>.log` 超过 2MB 自动改名归档后再写新文件。

### 53.2 停止后继续

- 点停止后保留同一份计划且 `_plan_valid=True`，界面提示“已停止，可点「开始同步」继续”。
- 再次开始只处理 `pending` 项：`done`/`skipped` 直接跳过，`failed` 重置为待处理再试；
  equal 行的 baseline 写回只做一次（`plan.equal_baseline_done`），停止时不会重复写。
- 覆盖项若已把旧目标移入版本目录但还没复制新内容：把该侧计划属性清空，续跑时当“新增”复制，
  不会把旧目标再次版本化。
- 原生批处理因取消产生的 `code=5` 项保持 pending；取消发生时已由其他 worker 完成的成功项仍会
  写回结果和 baseline，不会出现“文件已复制但计划不知道”的漏记。
- 本机 10,000 项实测：同步约 1,277 项后停止（`status=stopped`，done=1277，pending=8723）；
  对同一 plan 再执行一次，复制剩余 **8723** 项，最终右端 10,000 个文件，`status=done`。

### 53.3 验证

- `pytest -q`：**284 passed, 1 skipped**；`ruff check .` 通过。
- 仍未做用户现场验收；日志清理按文件名/时间/大小执行，未在 920 万文件现场验证。
- v2.7.38 已构建 exe / 完整安装包 / 轻量版到 `delivery\文件传输工具-v2.7.38\`
  （完整版 SHA256 `bc39d65d...`，轻量版 `de5577fc...`），未安装、未现场验收。

---

## 54. 现场运行日志分析后的对比收尾与网络复制并发（2026-12-27，v2.7.39，未现场验收）

### 54.1 现场 v2.7.38 日志

- 对比日志：4,745,541 项 / 4,405,947 相同 / 339,594 仅左端新，总耗时 **96.884s**。
  拆分：左扫描 9.2s、左排序 8.5s、右扫描约 25s、右排序 8.1s、合并分类约 12s、
  **合并后 Python 计划收尾约 32.8s**。
- run 日志：339,594 项；停止时 9,368 项、5,109.7 MB、240.900s；
  平均 **21.2 MB/s**、**39 文件/s**。按 168.66GB 外推约 2.2 小时。
- 结论：UI 实时进度已正常；同步吞吐受现场 Z: 网络/服务端能力限制，当前 8 worker 仍偏慢；
  对比的 32.8s Python 收尾是明确可优化项。

### 54.2 已修改

1. **差异文件读取改 mmap 零拷贝解析**：`_read_diff_bin` 不再逐字段 `read` + 函数调用；
   4,260,406 条差异记录（极端全差异合成）读取 **79.84s**（约 5.3 万条/s），
   339,594 条约 6.4s；原实现同类 339,594 条现场收尾约 32.8s。空差异文件直接返回。
2. **网络盘复制并发**：执行时若任一端点 `fs_remote`，Copy worker 默认 **24**
   （线程数只影响本地）；回环 SMB 512KB×2000 实测：4→60.1 MB/s、8→81.2、
   16→64.8、24→96.9 MB/s（单次波动大，但 24 最好）。本地盘仍 8～16。
3. 进程/运行日志已确认落盘于 `D:\Program Files\文件传输工具\data\.ftp_transfer_logs\`
   （该安装目录可写）；12/27 现场日志显示实时 `run` 进度与最终汇总均正常。

### 54.3 未解决

- 现场 21.2 MB/s 仍远低于千兆网络理论上限；24 worker 能否把现场流量提上去必须重测。
- 即使提高到 40 MB/s，168GB 仍需约 72 分钟；这不是单靠线程数就能变成几分钟的任务。
- 未获得 FFS 同数据同步耗时，不能判断 21.2 MB/s 是否已接近服务器/链路实际上限。
- 仍未做现场验收。
- v2.7.39 已构建到 `delivery\文件传输工具-v2.7.39\`
  （完整版 SHA256 `aa8d6c23...`，轻量版 `3aeaa1e4...`），未现场验收。

---

## 55. 对比阶段并行扫描/排序与差异项 file-id 跳过（2026-12-27，v2.7.40，未现场验收）

- **扫描拓扑**：只有“一侧本地盘、一侧网络盘”才并行扫描（本地/网络资源重叠）；
  两侧同为 UNC 时串行，因为回环 UNC 4.4M 实测并行扫描从约 18s 退化到 **131s**（SMB 目录列举争用）。
  原生扫描状态分两个槽，互不覆盖；并行仅在混合拓扑生效。
- **排序并行**：左右排序各用独立槽位/进度，同时跑；4.4M 实际 UNC：
  - 无 baseline 计划：**17.75s → 10.99s**；
  - 本地左端 + UNC 右端混合：**17.82s → 10.64s**；
  - 已有 baseline 计划：13.15～22.32s（波动较大，至少不慢于此前）。
- **差异项 file-id 跳过**：只有存在 baseline 差异行（重命名检测候选）时才补 file ID；
  全为“仅左端新”的 339,594 项不再逐项 `os.stat`。测试同步改为验证无候选时不取 ID。
- 预计现场 v2.7.38 的 96.884s 对比会下降：扫描重叠约省 9s、排序并行约省 8s、
  mmap 差异读取约省 26s；但这是按本机拆分推算，**没有现场实测，不能当验收数字**。
- 复制端 v2.7.39 已把网络盘 worker 提到 24；v2.7.40 未改变复制算法。
- 全量回归 284 passed / 1 skipped，ruff 通过。
- v2.7.42 已构建到 `delivery\文件传输工具-v2.7.42\`
  （完整版 SHA256 `7d1c432b...`，轻量版 `e76475d6...`），未现场验收。

---

## 58. 界面点击/对比完成卡顿（2026-12-27，v2.7.43，未现场验收）

### 58.1 现场 v2.7.41 数据

- 对比 **60.784s**；扫描两端已并行（右端从 1.2s 起与左端交错），排序并行，
  合并后计划收尾约 5.6s。
- 同步日志确认 `复制并发：24（网络/跨卷）` 已生效；2,171 项/1,158MB/56.0s =
  **20.7 MB/s、39 文件/s**。24 worker 下仍约 20MB/s，说明当前 Z: 链路/服务端吞吐是上限。
- 用户反馈：点击「对比」「同步」会卡一下，对比完成时也会卡几下。

### 58.2 定位与修改

- 对比结果表默认一次加载 **100,000 行**（Web DOM 树），对比完成时 `loadSyncPlan` 逐页拉取并
  多次重绘 10 万行；新对比时还要先清空旧 10 万行 DOM。浏览器主线程被树渲染占用，表现为点击/
  对比完成卡顿。
- v2.7.43：Web 初始只加载 **5,000 行**，一次请求取回（后端单页上限已是 5000），只渲染一次；
  需要更多时点「加载更多」，每次再加 5000 行。Tk 档原本只按 200 行分页，不受影响。
- 状态刷新、同步日志、计划摘要的传输量未变；不再让首屏承担 10 万行 DOM。

### 58.3 边界

- 现场仍需验证点击响应与对比完成后的列表显示；本机无浏览器人工计时。
- 复制 20.7 MB/s 是 24 worker 下的结果，已到链路/服务端瓶颈判断；自动探测可能选择相近档位，
  不能突破物理带宽。
- v2.7.43 已构建到 `delivery\文件传输工具-v2.7.43\`
  （完整版 SHA256 `826eafdc...`，轻量版 `37b50375...`），未现场验收。

---

## 59. Tk 计划表 10 万行与并行排序进度互相覆盖（2026-12-27，v2.7.44，未现场验收）

- 用户截图（Tk 原生窗口）显示“正在排序扫描结果：已处理 4745551 / 4745551”且进度 100%，
  但右侧排序仍在跑、几秒后才进入 classify。原因：并行排序两个线程都回调同一个 progress，
  单个 `_progress` 被后到者覆盖；左排序完成时显示左总数 100%，右排序还有 8s。
  修改：并行排序维护两个 slot 的 (files,total)，对外合并成 `files=sum, total=sum` 再回调；
  左 4,745,551 + 右 4,419,211 = 9,164,762，左完成只到约 51.8%，右完成才 100%。
- 用户说的“点击对比/同步卡一下、对比完成那几下卡”发生在 Tk 窗口：Tk 的
  `_load_all_plan_rows` 在“只看差异”时一次读最多 **100,000 行**并逐行 `Listbox.insert`
  （Web 的 5,000 行修复覆盖不到 Tk）。v2.7.44 把 Tk 差异上限也改为 **3000 行**
  （与 Tk 其他分类/提示“上限 3000”一致）；搜索/分类可进一步缩小。
- 现场 v2.7.43 日志：对比 60.074s（原 96.884s），同步 24 worker 19.9～20.7 MB/s；
  自动探测选 8 worker（21.6 MB/s）后整批实际 19.9 MB/s/37 文件/s，说明现场 8/24 worker
  吞吐都在 20MB/s 左右，链路/服务端上限判断进一步成立。
- 全量回归见下；现场 UI 响应仍待最终确认。
- v2.7.44 已构建到 `delivery\文件传输工具-v2.7.44\`
  （完整版 SHA256 `fff6320b...`，轻量版 `7793ed63...`），未现场验收。

---

## 60. FFS 范围锁定与软件内定时同步表单（2026-12-27，v2.7.45）

- 用户确认范围：按 Windows 本地/UNC + FTP/FTPS/SFTP 文件同步功能对齐 FFS；Tk/Web 功能一致、Web 优先；
  **不做实时同步**；不要求云盘/MTP/macOS/Linux。清单见 `docs/ffs-parity.md`。
- 同步页「定时…」按钮不再只建默认 02:30 后让用户去另一个页改：
  - Tk：打开现有 `ScheduleDialog`，初值为当前同步任务已有计划或默认每天 02:30；
    保存调用同一套 `sched._sched_save`（立即写系统计划任务）。
  - Web：点击走 `sched_form` 的 `sync_job` 模式，复用现有定时表单（每天/每周/每 N 小时/单次、
    时间、启停），保存走 `sched_save`；按钮改名为「定时同步…」。
  - `ScheduleDialog`/表单保存仍由原本地计划任务体系执行 `--run-sync <任务名>`，关窗口仍可跑；
    用户不需要进入 Windows 任务计划程序。
- 本轮只做软件内配置闭环，真实到点触发仍需专门端到端验收；FFS 差距清单与优先级落在
  `docs/ffs-parity.md`，不把未做项写成完成。
- **真实 Windows 计划任务端到端（2026-12-27 10:37 本机）**：临时任务 `FTPTransferE2E-103657`
  在 10:37 到点调用 `transfer-e2e.exe --run-sync E2E-Sync`（临时 `FTP_TRANSFER_DATA_DIR`），
  退出码 **0**，右端得到 `scheduled.dcm`，临时数据目录生成 `sync-E2E-Sync.log`（721 bytes），
  测试任务随后已删除。证明“Windows 计划任务 → 打包 exe → 无头同步 → 写日志”链路可跑通。
  测试用直接 `schtasks /Create /SC ONCE`（本机中文系统 `/SD` 需 `yyyy/mm/dd`，而定时表单的
  单次日期仍按 `MM/DD/YYYY` 展示/清洗，单次任务的日期格式是本轮发现的待修项）。
- 已修：`config._format_schtasks_date` 用当前用户 locale 的短日期并补零，中文系统
  `09/20/2026` → `2026/09/20`；真实 `schtasks` 创建单次任务成功；配置/界面仍保存
  `MM/DD/YYYY` 不改。
- v2.7.45 已构建到 `delivery\文件传输工具-v2.7.45\`
  （完整版 SHA256 `d4c680bc...`，轻量版 `e2f2be0b...`），未现场验收。

---

## 61. FFS 版本命名三种方式（2026-12-27，v2.7.46，未现场验收）

- 新增 job 字段 `version_naming`：`time_folder`（默认，兼容原行为）、`time_file`、`replace`；
  Tk 高级设置与 Web 同步设置均有「版本命名」下拉。
- 路径规则（`sync_rules.version_rel_path` + 本地原生批次）：
  - time_folder：`.transfer_versions/<stamp>/<rel>`
  - time_file：`.transfer_versions/<rel> <stamp>.<ext>`（FFS 形状 `File.txt stamp.txt`）
  - replace：`.transfer_versions/<rel>`，同路径覆盖；碰撞加 `-1`/`-2`
- 本地原生覆盖/删除批次、FTP/SFTP 端点、保留两份、清理备份独有都接受同一 naming 参数；
  默认仍 time_folder，旧任务与旧版本文件不需迁移。
- `version_keep_days` 仍只自动清理 time_folder 的时间戳文件夹；time_file/replace 的清理策略
  是后续待做（当前不会误删）。
- 测试：路径规则、配置默认/非法回落、本地覆盖（time_file/replace）、镜像删除（time_file）
  全部通过；未在真实 FTP/SFTP 服务器复测。
- v2.7.46 已构建到 `delivery\文件传输工具-v2.7.46\`
  （完整版 SHA256 `8463d9c9...`，轻量版 `814482b1...`），未现场验收。

---

## 62. FFS 路径宏与卷标（2026-12-27，v2.7.47，未现场验收）

- `config.expand_local_path` + `LocalEndpoint.__init__` 展开本地/UNC 路径：
  - FFS 日期/时间宏：`%Date%`、`%Time%`、`%TimeStamp%`、`%Year%`、`%Month%`、
    `%MonthName%`、`%Day%`、`%Hour%`、`%Min%`、`%Sec%`、`%WeekDay%`、`%WeekDayName%`、`%Week%`
  - Windows 环境变量：`%TEMP%`、`%USERPROFILE%` 等（配置保存宏原文，对比/执行时展开）
  - `%csidl_Desktop%` / Documents / Pictures / Music / Videos / Downloads / AppData /
    LocalAppData / Profile / ProgramFiles / Windows / Favorites
  - `[卷标]\目录`：按 `GetVolumeInformationW` 查盘符；找不到保留原文交给校验报错
- `\\?\Volume{GUID}\...` 路径可交给 Windows；未做专门 UI/自动化测试。
- 测试：环境变量、日期/时间宏、未知宏保留、LocalEndpoint 根展开；全量回归见下。
- v2.7.47 已构建到 `delivery\文件传输工具-v2.7.47\`
  （完整版 SHA256 `66e6e22d...`，轻量版 `c47d7362...`），未现场验收。

---

## 63. CLI JSON 输出 + file ID 改名同时改内容（2026-12-27，v2.7.48，未现场验收）

- `sync_cli.run_sync_job` 结束（以及起不来/让路/失败）向 stdout 写一行 JSON：
  `ok/status/job/exit_code/duration_s` + `RunResult.to_dict()`（计数、字节、错误、时间）。
  原有日志与退出码不变；计划任务仍可用。
- 重命名检测：`_match_new` 先按 file ID 匹配，再按大小+mtime；file ID 命中时即使内容也改了
  也认定为改名。执行 `_rename_follow` 在改名后若两端大小/时间不同，先把目标端刚改名的旧内容
  版本化，再把源端新内容复制过去，避免基线把不同内容记成已同步。
- 限制：原生路径的“相同”基线行通常不保存 file ID（之前为性能跳过），所以实际多数用户仍走
  “大小/mtime + 内容哈希”回退；本机两条 file ID 测试因基线无 ID 被 skip，不能算完整验收。
- 全量回归 290 passed / 2 skipped；JSON 测试验证了真实 stdout 输出。
- v2.7.48 已构建到 `delivery\文件传输工具-v2.7.48\`
  （完整版 SHA256 `a9a4ba8f...`，轻量版 `bacc3932...`），未现场验收。

---

## 64. FFS 删除去向：版本目录 / 回收站 / 永久删除（2026-12-27，v2.7.49）

- 新增 job 字段 `delete_mode`：`version`（默认）/`recycle`/`permanent`；Tk 高级设置与 Web
  同步设置均有「旧文件去向」下拉。
- `version` 保持旧版/覆盖前先移入版本目录；`permanent` 直接删旧文件（不可恢复）；
  `recycle` 在本地固定/可移动盘通过 `SHFileOperationW(FOF_ALLOWUNDO)` 送入 Windows 回收站。
  UNC、FTP、SFTP 或回收站调用失败时**回退版本目录**（数据不丢）；永久删除同样作用于
  UNC/FTP/SFTP 的 `delete_rel`。
- 原生覆盖/删除批次新增 `mode` 参数（shell32 链接）；Python 端点走 `_dispose_endpoint`；
  保留两份、清理备份独有、改名同时改内容也遵循同一去向。
- 测试：永久删除覆盖/镜像删除、回收站覆盖（本机回收站可用时）、配置默认/非法回落、版本命名
  仍通过；全量回归见下。**回收站仅本机实测，未在真实 UNC/FTP/SFTP 目标复测。**
- v2.7.49 已构建到 `delivery\文件传输工具-v2.7.49\`
  （完整版 SHA256 `38a4a2ed...`，轻量版 `6c96b0aa...`），未现场验收。

---

## 65. SFTP 压缩选项与多连接现状（2026-12-27，v2.7.50，未现场验收）

- SFTP 配置新增 `compress`（默认 false）；`_clean_profile` 清洗、Tk `FTPSettingsDialog`
  与 Web profile 表单均可勾选「SFTP 启用压缩（FTP 忽略）」；SftpEndpoint 连接时传
  `paramiko.connect(..., compress=True)`。
- 多连接：SftpEndpoint 已经是 thread-local 连接（`_tls.sftp`，`_conns` 记录并统一关闭），
  扫描/复制 worker 各自建连接；本次没有改连接数上限。
- 测试：配置默认/True、fake SSHClient 收到 `compress=True`、原有 SFTP/FTP/FTPS 测试全过。
- 真实 SFTP 服务器的压缩吞吐与断线重连仍需现场验证；不能仅凭参数传递宣称提速。
- v2.7.50 已构建到 `delivery\文件传输工具-v2.7.50\`
  （完整版 SHA256 `061e4843...`，轻量版 `8d3a4872...`），未现场验收。

---

## 66. 原文件传输页本地复制端到端回归（2026-12-27，v2.7.50）

- 目的：验证同步模块/共享改动没有破坏原「文件传输」页的无头执行和本地复制。
- 临时数据目录 `D:\AI\99-temp\orig-transfer-e2e`，不碰用户现有配置；创建一个
  `kind` 为传输（非 sync）的临时定时任务 `E2E-Orig`，参数只用原传输页白名单
  （source_path/dest_path/transfer_mode=copy/thread_count=1 等）。
- 用 v2.7.50 打包 exe 执行 `--run-task E2E-Orig`：
  - 退出码 **0**
  - 右端 `orig.dcm` 内容 = `ORIGINAL-TRANSFER-OK`
  - 日志：`已套用 3 项任务参数`、`传输完成：复制 1 个，跳过 0 个`、`失败 0 个`
- 结论：原传输页的无头本地复制链路可用；FTP/FTPS/SFTP、续传、失败重试仍需各自
  的现场/定向回归，不能把这一条当成原功能全部验收。

---

## 67. FFS 每目录对本地过滤（2026-12-27，v2.7.51，未现场验收）

- 目录对新增 `include_patterns` / `exclude_patterns`；Tk 目录对对话框和 Web 目录对表单
  都有「本对包含 / 本对排除」。
- 语义：全局 include 与本对 include 都必须满足（AND）；全局 exclude 或本对 exclude 任一命中
  即排除；扩展名/大小/年龄仍用任务级设置。
- Python 扫描用 `passes_filter` 的 pair_include/pair_exclude；原生流式合并把两组列表传给
  `merge_plan`，C++ 同样执行 AND/OR 语义；旧的仅任务级过滤任务不受影响。
- 测试：规则组合、配置清洗、本地原生流式同步（全局 `*.dcm` + 本对 `a*`，只复制 a.dcm）。
- v2.7.51 已构建到 `delivery\文件传输工具-v2.7.51\`
  （完整版 SHA256 `b32ff507...`，轻量版 `af85441a...`），未现场验收。

---

## 68. FFS VerifyCopiedFiles（复制后二进制校验）（2026-12-27，v2.7.52，未现场验收）

- 新增 job 字段 `verify_copied_files`（默认 false）；Tk 高级设置与 Web 同步设置均有
  「复制后二进制校验（VerifyCopiedFiles，耗时翻倍）」。
- 标准复制/覆盖完成后：对源、目标重新读文件做 SHA-256（`left.hash_file/right.hash_file`），
  不一致抛 `复制后二进制校验失败`，该条记失败、不写基线；本地原生批量复制与
  Python/FTP/SFTP 复制路径均接入。
- 代价：多读一遍源和目标（FFS 手册也说明可能翻倍复制时间），默认关闭。
- 未接入：日期副本（copy_dated）、双向保留两份的副本校验；这些仍待后续核对/补。
- 测试：成功复制（校验通过）、人为让目标哈希不一致（失败且 copied=0）；配置默认/True。
- v2.7.52 已构建到 `delivery\文件传输工具-v2.7.52\`
  （完整版 SHA256 `c3d3c494...`，轻量版 `957f23b8...`），未现场验收。

### 68.1 v2.7.53 补齐日期副本/保留两份校验

- `_verify_pair` 支持左右不同相对路径：日期副本按“左源 rel ↔ 右日期文件名”比对，保留两份
  对原名与 conflict 副本分别比对；普通复制仍用同 rel。
- 测试新增日期副本 verify 通过；v2.7.53 全量回归见下。
- v2.7.53 已构建到 `delivery\文件传输工具-v2.7.53\`
  （完整版 SHA256 `a4995c54...`，轻量版 `088a4c01...`），未现场验收。

---

## 70. FFS Detect Moved Files：file ID 基线采集（2026-12-27，v2.7.54，未现场验收）

- 新增 job `detect_moves`（默认 false）；Tk 高级设置/Web 同步设置可勾选「检测移动文件
  （保存 file ID 到基线，需下次对比才生效）」。
- 勾选后，在本次同步写完相同行基线后，`_fill_equal_file_ids` 对本地非 UNC 的相同行补
  l/r file ID（逐文件 os.stat；4.4M 会额外耗时，默认关闭）；file ID 保存到 sync_state。
- 下次对比 `_match_new` 优先按 file ID 匹配；改名同时改内容时走 `_rename_follow` 的
  版本化+复制新内容路径。FTP/SFTP/UNC 无可稳定 file ID，继续走“大小/mtime+内容哈希”回退。
- 测试：首次同步后相同行确有 l/r file ID；改名并改内容后下一次对比识别为 rename，
  右端得到新内容、旧内容进版本目录；配置默认/True。
- v2.7.54 已构建到 `delivery\文件传输工具-v2.7.54\`
  （完整版 SHA256 `65164014...`，轻量版 `a4d61e96...`），未现场验收。

---

## 71. FFS 符号链接 Follow（2026-12-27，v2.7.55，未现场验收）

- 新增 job `symlink_mode`：`skip`（默认，保持原行为）/`follow`；Tk 高级设置与 Web 同步
  设置均可选「跟随链接目标」。`As link` 仍缺。
- `follow` 时本地端点 `follow_symlinks=True`：`stat/fill_file_id` 跟随目标；Python 扫描
  处理符号链接/junction：链接到文件按目标文件、链接到目录则遍历；用 `(st_dev,st_ino)`
  记录已访问目录防回环。
- 本地↔本地 follow 走 Python 枚举写原生扫描二进制 → 原生排序/合并/分类仍复用；默认 skip
  仍走 C++ 原生扫描，不影响大库性能。`_copy_local_to_local`/`_copy_explicit`/`_copy_within_endpoint`
  的 `shutil.copy2` 也按 follow 设置。
- 测试：junction 指向外部目录 + 回指源根的环路，follow 模式只复制目标文件且不递归；
  默认 skip 仍跳过；本机无文件 symlink 创建权限，文件符号链接未实测。
- v2.7.55 已构建到 `delivery\文件传输工具-v2.7.55\`
  （完整版 SHA256 `79e4970a...`，轻量版 `59362559...`），未现场验收。

---

## 72. FFS RunWithBackgroundPriority（2026-12-27，v2.7.56，未现场验收）

- 新增 job `background_priority`（默认 false）；Tk 高级设置/Web 同步设置可勾选
  「后台低优先级运行（RunWithBackgroundPriority）」。
- `build_plan`/`execute` 外层包装：勾选时调用 `SetPriorityClass(GetCurrentProcess(),
  BELOW_NORMAL_PRIORITY_CLASS=0x4000)`，finally 恢复之前的优先级；不改变任务语义。
- 修正 64 位下 `GetCurrentProcess` 句柄需 `restype=c_void_p`，否则伪句柄 -1 会被截断。
- 测试：真实 Windows 优先级设置/恢复；wrapper 在 plan/execute 期间设置并恢复。
- v2.7.56 已构建到 `delivery\文件传输工具-v2.7.56\`
  （完整版 SHA256 `80bb80ce...`，轻量版 `2b18921e...`），未现场验收。

---

## 73. FFS 自定义版本目录名（2026-12-27，v2.7.57，未现场验收）

- 新增 job `version_dir`（默认 `.transfer_versions`）；Tk 高级设置/Web 同步设置可填
  「版本目录名」。校验为单层相对目录名：不含 `\ / : * ? " < > |`、不能是 `.`/`..`，
  非法回落默认。
- 各端 Local/FTP/SFTP 端点有独立 `version_dir`；扫描保留名检查（Python 扫描、`_scan_chunk`、
  FTP/SFTP 扫描、原生 scan_local）都使用端点自己的版本目录，避免自定义版本目录被再次扫描。
- Python 端点 `move_to_version`、`_purge_endpoint_versions` 与原生批次（`version_target`/
  `version_rel`/`dispose_file`/三个 batch）都带 `version_dir` 参数；默认值保持旧行为。
- 测试：自定义 `.my_versions` 覆盖后旧文件确实进入右端 `.my_versions`、默认版本目录为空；
  默认/非法回落配置测试。
- 限制：不支持嵌套/绝对路径/宏版本目录，仍是每端各一份（FFS 是 job 级版本根）；
  后续如需完整 FFS 版本根路径需再改。
- v2.7.57 已构建到 `delivery\文件传输工具-v2.7.57\`
  （完整版 SHA256 `2920eee8...`，轻量版 `a68f715f...`），未现场验收。

---

## 74. FTP/SFTP 连接测试按钮（2026-12-27，v2.7.58，未现场验收）

- 原配置对话框只有一个「测试连接」，实际只测 FTP/FTPS；SFTP 配置（端口 22）点了会按 FTP
  去连，容易误判。现在 Tk/Web 配置表单都分成「测试 FTP」「测试 SFTP」两个按钮。
- `WebBridge.sftp_test`：连接 SFTP、列 remote_dir，传压缩选项；Web 新增 `/api/sftp/test`。
  Tk `FTPSettingsDialog._test_sftp` 使用同一套 SftpEndpoint。
- 测试：fake paramiko 下 WebBridge.sftp_test 返回 ok；SFTP 压缩参数仍传递。
- v2.7.58 已构建到 `delivery\文件传输工具-v2.7.58\`
  （完整版 SHA256 `11382747...`，轻量版 `12768bd1...`），未现场验收。

---

## 75. FFS 批处理错误策略 Cancel / 忽略继续（2026-12-27，v2.7.59，未现场验收）

- 新增 job `cancel_on_error`（默认 false）：false = 忽略错误继续；true = 首个错误后停止新任务。
  Tk 高级设置/Web 同步设置可勾选「遇到第一个错误就停止（Cancel；默认忽略继续）」。
- `execute` 的 `_fail` 在 cancel_on_error 时置 `stopped=True`；`_run_serial` 每项前检查 stopped，
  Python 并行结果循环也停止应用后续结果；原生批量/删除循环在下一个 5000 项块前检查 stopped。
- 限制（best-effort）：已经提交给原生批量/线程池的当前块仍可能继续执行，不能保证“引擎级瞬时
  取消正在复制的那几个文件”；真正停止后已完成项保留、未开始项待继续。无头任务本身不弹窗。
- 测试：两条本地复制、强制 Python serial 路径，第一条注入失败后第二条不复制；
  配置默认/True。
- v2.7.59 已构建到 `delivery\文件传输工具-v2.7.59\`
  （完整版 SHA256 `02f0672b...`，轻量版 `57dcf38f...`），未现场验收。

---

## 76. 版本目录名支持 FFS 日期宏（2026-12-27，v2.7.60，未现场验收）

- `config.expand_version_dir` 只展开 FFS 日期/时间宏（`%Date%`、`%Year%`、`%Month%`、`%Day%`
  等），不展开环境变量/路径宏；`_plan_pair`/`execute`/清理建立端点时使用展开后的版本目录名。
- 示例：`version_dir=Rev_%Year%` → 右端 `Rev_2026/...`；配置仍保存宏原文。
- 限制：仍只支持单层目录名；嵌套/绝对路径/环境变量宏不展开。
- 测试：版本目录名展开只影响日期宏、环境变量保持原文；本地覆盖后旧文件进入 `Rev_YYYY`。
- v2.7.60 已构建到 `delivery\文件传输工具-v2.7.60\`
  （完整版 SHA256 `9907fa6e...`，轻量版 `1e18ae87...`），未现场验收。

---

## 77. FFS 符号链接 As link（2026-12-27，v2.7.61，未现场验收）

- `symlink_mode=as_link`（本地/UNC）：
  - 扫描把符号链接/junction 作为 precision=`link` 的条目，size=链接目标字符串长度，
    mtime 固定 0（避免链接对象创建时间不同导致每次重传；同长度不同目标暂识别不出）。
  - 本地↔本地 as_link 不走原生扫描/复制：`_plan_pair` 走 Python 扫描 + `_build_pair_items`；
    复制走 `_copy_local_to_local`，junction 用 `cmd mklink /J`，其他用 `os.symlink`。
  - `LocalEndpoint.stat` 对链接返回 link Entry；`delete_rel` 对 as_link junction 用 os.rmdir；
  - 默认 skip 仍走原生 C++，follow 仍走 follow 路径。
- 测试：junction 指向外部目录，as_link 后右端是 junction（不是内容目录），目标文件可读；
  再次对比为 equal；默认 skip/follow 原测试继续通过。
- 限制：文件 symlink 本机无权限未实测；FTP/SFTP 无链接语义；as_link 覆盖/删除 junction
  的版本移动、复杂冲突待补。
- v2.7.61 已构建到 `delivery\文件传输工具-v2.7.61\`
  （完整版 SHA256 `d7655b1e...`，轻量版 `172a4dab...`），未现场验收。

### 77.1 v2.7.62 as_link 覆盖/删除链路

- as_link 模式跳过原生 prepare_overwrite/move_to_version 删除批次，统一走 Python `_run_item`：
  `_dispose_endpoint` 用 os.replace 移动 junction 到版本目录（实测可行），`_copy_payload` 再创建
  新链接；删除 junction 走 `delete_rel` 的 os.rmdir。
- 测试：左右不同目标 junction 覆盖后右端指向左目标、目标内容正确；镜像删除额外 junction 成功。
- 日期副本/保留两份的 as_link 链路仍未覆盖。
- v2.7.62 已构建到 `delivery\文件传输工具-v2.7.62\`
  （完整版 SHA256 `5b02a33b...`，轻量版 `45d6a680...`），未现场验收。

### 77.2 v2.7.63 as_link 日期副本/保留两份

- `_copy_explicit` 与 `_copy_within_endpoint` 对 as_link 链接对象改为创建链接，不复制目标内容；
  `_copy_dated_item` 加 VerifyCopiedFiles 校验。
- 双向冲突「保留两份」已实测：左右不同目标 junction，选择 both 后右端原名指向左目标、
  right conflict 副本指向右目标，左端也得到右目标 junction。
- as_link 的日期副本（backup 右端较新）未覆盖；链接 mtime 固定 0，右端较新分类不会出现。
- v2.7.63 已构建到 `delivery\文件传输工具-v2.7.63\`
  （完整版 SHA256 `deec4125...`，轻量版 `bc5ad3ec...`），未现场验收。

---

## 78. FFS LockDirectoriesDuringSync（2026-12-27，v2.7.64，未现场验收）

- 新增 job `lock_directories`（默认 false）；Tk 高级设置/Web 同步设置可勾选
  「同步时锁住目录（LockDirectoriesDuringSync，仅本地/UNC 根）」。
- `_acquire_local_locks` 对本次 endpoints 的所有本地/UNC root 排序后加 Windows
  `msvcrt.locking(LK_NBLCK)` 锁，锁文件 `<root>/. __transfer_tmp__lock`（SCANNER 跳过前缀）；
  第二个持有者抛 `SyncError("目录正在被另一个同步使用...")`。`finally` 中解锁关闭，
  进程异常退出由 OS 释放。
- 接入 `_execute_impl` 与清理备份独有（`finally` 释放）；FTP/SFTP 端点没有本地根，不加锁。
- 测试：同一 endpoints 第二把锁抛错；释放后连续两次 `lock_directories=True` 同步成功，
  左端锁文件存在。
- 默认 false（FFS 默认 true）：避免首次升级在只读共享/特殊目录上改变行为；可按需勾选。
- v2.7.64 已构建到 `delivery\文件传输工具-v2.7.64\`
  （完整版 SHA256 `13a51e7e...`，轻量版 `0ab169bf...`），未现场验收。

---

## 79. 原传输页 FTP 定时任务 source_type bug 修复（2026-12-27，v2.7.65）

- 现象：原「文件传输」定时任务参数没有 `source_type`/`dest_type`，无头 FTP 任务恢复后
  source_type 仍是默认 local → 预检报“无法访问源路径 ftp://... 文件名语法不正确”。
- 修复：`sched_tab._collect_task_params` 增加 `source_type`/`dest_type`；
  `app_bootstrapper._apply_ux_state_dict` 白名单接受
  source_type∈(local,ftp,share)、dest_type∈(local,ftp)。
- 端到端验证：临时 pyftpdlib + 原无头 `--run-task E2E-OrigFTP` 下载 1 文件成功，
  rc=0、dest a.dcm=ORIG-FTP-OK、日志“复制 1 个，跳过 0 个，失败 0 个”。
- 测试：`test_original_transfer_params.py` 校验参数包含 source_type/dest_type。
- 现有旧计划任务没有这两个字段时仍默认 local；需要 FTP 的旧任务需重新保存一次。
- v2.7.65 已构建到 `delivery\文件传输工具-v2.7.65\`
  （完整版 SHA256 `2ee2ff25...`，轻量版 `cf08ff1f...`），未现场验收。

---

## 80. FFS 自定义规则按数据库变化检测（2026-12-27，v2.7.66，未现场验收）

- 新增 job `custom_use_changes`（默认 false）；Tk/Web 同步设置可勾选「自定义规则按数据库
  检测到的变化（需先有基线；自定义模式生效）」。
- `_apply_change_rules` 用基线行对比当前项：左右 created/updated/deleted；
  - 左更新 → left_newer 桶；右更新 → right_newer 桶；
  - 两端都变/都新建 → conflict 桶；
  - 左新建或右删除 → left_only 桶；右新建或左删除 → right_only 桶；
  - 沿用现有 5 桶 custom_rules 动作；删除动作仍受 allow_delete 门控。
- 原生流式计划（`_plan_pair_native_stream`）与 Python `_plan_pair` 都调用；
  非原生本地流式兜底未接入。
- 测试：基线后右端内容改但 mtime 更旧（按时间会判 left_newer），custom_use_changes
  应判右端 updated → right_newer 桶并执行 copy_r2l。
- 限制：不能把“新建 vs 删除”拆成独立规则，仍是 5 桶；FFS 完整 change-rule 表更细。
- v2.7.66 已构建到 `delivery\文件传输工具-v2.7.66\`
  （完整版 SHA256 `9d96ff02...`，轻量版 `9b04697e...`），未现场验收。

---

## 81. FFS 过滤语法补齐（2026-12-27，v2.7.67，未现场验收）

- `parse_patterns`：支持 `|` / 换行 / 逗号 / 分号分隔；前导 `/` 或 `\` 去掉；
  结尾 `:` 去掉（仅文件，扫描时本来只过滤文件）；结尾 `/` 转成 `/*`（匹配目录下文件）。
  `?*` 由 fnmatch/原生 wildcard 支持。
- 例：`\SubFolder\ | *.tmp: | *temp* | \file.txt` → `subfolder/*, *.tmp, *temp*, file.txt`；
  `*:` → `*`。
- 原生 merge_plan 与 Python passes_filter 使用同一转换结果，所以两边一致。
- 测试：语法解析、include/exclude 组合、本地原生流式（include `*:`、exclude `\cache\ | *.tmp:`）
  只复制 a.dcm。
- 限制：目录过滤未接入 `dirs_to_create`（`*:` 不保证不建空目录），FFS 的目录匹配语义仍部分。
- v2.7.67 已构建到 `delivery\文件传输工具-v2.7.67\`
  （完整版 SHA256 `c70c09d3...`，轻量版 `0c2c3f61...`），未现场验收。

---

## 82. 版本目录支持嵌套相对路径（2026-12-27，v2.7.68，未现场验收）

- `version_dir` 现在可填相对路径 `Revisions/2026`（`\` 会归一 `/`），拒绝绝对路径、
  `.`/`..`、驱动器/非法字符；默认仍是 `.transfer_versions`。
- 端点新增 `version_skip` = version_dir 的第一段。Python 扫描/原生 scan_local/
  `_scan_chunk` 的保留名检查都用顶层名；版本根用完整 version_dir。因此
  `Revisions/2026` 整个 Revisions 顶层不会被扫描回来。
- 清理版本仍按完整 version_dir 列时间戳子目录。
- 测试：`Revisions/2026` 旧文件进入该嵌套目录；随后对比为 equal。
- 仍不支持绝对路径/盘符/环境变量宏；日期宏仍可用。
- v2.7.68 已构建到 `delivery\文件传输工具-v2.7.68\`
  （完整版 SHA256 `c40276ed...`，轻量版 `ac162753...`），未现场验收。

---

## 56. 对比后列表 10 秒空白与 Z: 盘拓扑判定（2026-12-27，v2.7.41，未现场验收）

### 56.1 现场 v2.7.40 日志

- 对比 **61.788s**（原 v2.7.38 96.884s）：
  - 左端扫描 10.2s、右端扫描约 15s、排序并行（首尾 35.5s/43.3s）、合并分类约 12.5s、
    合并后计划收尾约 **5.9s**（原 32.8s）。对比已低于此前 FFS 的 66s 现场对照。
- 但右端扫描仍从 19.6s 才开始，且同步 1725 项/876.7MB/45.554s = **19.2 MB/s、38 文件/s**；
  说明 `Z:` 未被 `GetDriveTypeW==DRIVE_REMOTE` 识别为远程盘，混合扫描并行和 24 worker 没生效。
- 对比完成后界面显示“当前显示 0 项 / 没有差异项”约 10 秒：Web `loadSyncPlan` 串行拉
  100 次 × 1000 行，全部拉完才一次性 `syncPlan.rows = rows; renderSyncPlan()`。

### 56.2 修改

1. **计划列表首屏立即可见**：每次拉 5000 行；第一块到达即赋值 `rows` 并重绘，此后每
   5000 行增量重绘；后端 `SyncPlan.page` 单页上限 1000→5000。10 万行从 100 次串行请求降为
   20 次，且不再等全量完成才显示。
2. **拓扑按卷判定**：除 `fs_remote` 外，左右端本地根盘符不同也视为跨卷；
   - 扫描并行条件：不是“两侧同为 UNC”且不是“同一卷”；
   - 复制 worker：任一 `fs_remote` 或跨卷即 **24**，否则 8～16；
   - 同步开始写一行 `复制并发：N（网络/跨卷|本地）`，下轮日志可直接核对。
3. 现场 `Z:` 即使在 Windows API 上是 FIXED，只要与左端 `D:` 不同卷，现在也会走并行扫描/24 worker。

### 56.3 仍未确认

- 计划列表首屏耗时需现场刷新页面/重对比确认；本机无浏览器人工计时。
- `Z:` 实际链路/服务端吞吐上限仍不能从本机推断；v2.7.40 的 19.2MB/s 是 8 worker 路径的数据。
- 仍未现场验收。
- v2.7.41 已构建到 `delivery\文件传输工具-v2.7.41\`
  （完整版 SHA256 `5f739909...`，轻量版 `17edfbd0...`），未现场验收。

---

## 57. 复制并发自动探测（2026-12-27，v2.7.42，未现场验收）

- 软件不能替服务器打开 SMB Multichannel/压缩，这两项由 Windows/服务端透明生效。
  软件能做的是：在**当前真实链路**上测不同并发档，自动选最快档。
- `_tune_copy_workers`：从待复制项中跨步抽取最多 32 个文件（单文件≤8MB、样本总计≤16MB），
  先顺序读一遍消除源缓存偏差，再分别用 8/16/24/32 worker（本地盘 4/8/16）复制到目标根下
  以 `SYNC_TMP_TAG` 开头的临时探测目录；逐文件删除、逐空目录移除，不进入计划/基线。
  样本少于 8 个或不足 8MB 时跳过探测，直接用默认并发。
- 每次探测和最终选择写入运行日志：
  `复制探测：24 worker 140.4 MB/s` / `复制探测选择：24 worker（140.4 MB/s）`。
- 回环 SMB、2000×512KB 实测：8=114.4、16=82.2、24=140.4、32=93.1 MB/s，
  自动选 24，整批执行 13.52s。
- 不自动改用 Robocopy/rclone/FastCopy：本机同数据回环实测 Robocopy /MT:8 66.1、
  /MT:32 42.5、/MT:32 /J 27.2 MB/s，均低于当前原生 24 worker 96.9 MB/s；
  且 Robocopy 不能表达覆盖版本化、日期副本、逐项基线与取消语义；FastCopy 闭源不可内嵌。
- SMB 侧仍值得现场查 `Get-SmbConnection` / `Get-SmbMultichannelConnection`：
  多条 SMB 通道/多网卡时系统会自动聚合，自动探测会按实际吞吐选 worker；
  单条 1GbE 时物理上限仍在，软件无法突破。
- 全量回归 284 passed / 1 skipped，ruff 通过。

---

## 83. `*:` 等 file-only include 不创建空目录（2026-12-27，v2.7.69）

- FFS 的 `*:` 表示匹配所有文件但不匹配文件夹。`build_filter` 检测所有 include token
  是否都以 `:` 结尾，设置 `no_empty_dirs=True`；原生流式/Python 大型计划/`_build_pair_items`
  的 `dirs_to_create` 在该标志下为空。
- 仍会为实际复制文件创建必需父目录（复制路径自己 ensure parent）。
- 测试：源端 empty 空目录 + include `*:` 后右端不出现 empty；原本 a.dcm/cache/b.dcm/x.tmp
  过滤测试保持。
- 限制：仅靠 exclude 目录模式（如 `\cache\`）仍未用于 dirs_to_create；会为空目录创建留边。
- v2.7.69 已构建到 `delivery\文件传输工具-v2.7.69\`
  （完整版 SHA256 `089a38da...`，轻量版 `67b8f59c...`），未现场验收。

---

## 84. exclude 目录模式用于 dirs_to_create（2026-12-27，v2.7.70）

- `build_filter` 新增 `exclude_dirs`：原始 exclude token 结尾 `/` 或 `\` 的目录模式，
  归一化为不含尾部斜杠的模式。`R.dir_excluded(rel_dir, flt)` 用 fnmatch 检查目录及其
  祖先是否命中。
- 原生流式计划、大型 Python 计划、内存计划的 `dirs_to_create` 都跳过被 exclude 目录模式
  命中的目录；实际文件过滤/排除逻辑不变。
- 测试：源端 `cache` 目录（文件被排除）+ include `*:`，同步后右端连 `cache` 空目录也不建。
- 限制：include 目录模式对空目录的语义仍未完整对齐；只处理 exclude 的目录提示。
- v2.7.70 已构建到 `delivery\文件传输工具-v2.7.70\`
  （完整版 SHA256 `267ce063...`，轻量版 `896393bc...`），未现场验收。

---

## 85. include 目录模式限定空目录范围（2026-12-27，v2.7.71）

- `build_filter` 记录 `include_dirs`（include token 结尾 `/` 或 `\` 的目录模式）；
  `R.dir_included(rel_dir, flt)`：若存在显式 include 目录模式，只有目录及其后代命中其中
  一个模式才允许进入 `dirs_to_create`。
- 三种 dirs_to_create 计算都加 `R.dir_included` 检查，与 `dir_excluded` 同时生效。
- 测试：源端 `included/empty` 空目录和 `other` 空目录，include `\included\`：
  右端创建 included/empty，不创建 other。
- 限制：未显式带 `:`/`/` 的宽通配符对目录的隐含匹配仍未完整模拟。
- v2.7.71 已构建到 `delivery\文件传输工具-v2.7.71\`
  （完整版 SHA256 `bef1d35f...`，轻量版 `8936e52d...`），未现场验收。

---

## 86. 真实 paramiko SFTP 临时服务器验收（2026-12-27，v2.7.71）

- 为验证 SftpEndpoint（此前主要是 fake SSHClient），在 `D:\AI\99-temp\sftp-server-deps`
  临时安装 `sftpserver 0.3`（不进正式 requirements），用 paramiko RSA 主机密钥 + `StubServer`/
  `StubSFTPServer` 起本机真实 SFTP 服务器，测试脚本临时设置 ROOT。
- 上传（本地→SFTP backup）：build_plan 生成 copy_l2r，execute done、copied=1、failed=0，
  remote `backup/a.dcm` 内容 `REAL-SFTP-OK`；profile `compress=True`。
- 下载（two-way，SFTP→本地）：copy_r2l 2 项（a.dcm、b.dcm）成功，本地内容分别为
  `REAL-SFTP-OK` / `FROM-SFTP`。
- 说明：临时服务器是真实 SSH/SFTP 协议栈，不是医院现场服务器；网络延迟/权限/并发限制仍
  需要现场验证。测试依赖只在 99-temp，不影响正式安装包。

---

## 87. 同步任务文件 CLI `--run-sync-file`（2026-12-27，v2.7.72，未现场验收）

- `sync_cli.parse_run_sync_file_arg` / `run_sync_file`：
  - 输入 JSON 可以是单个 job 对象，也可以是命名任务库 `{jobs:[...], active:...}`（选 active，
    没有则首个）；
  - 先 `config._clean_sync_job` 清洗，必须有 pairs；
  - 调 `run_sync_job(name, job_override=job, record_schedule=False)`，不写定时任务记录；
  - 输出与 `--run-sync` 相同的 JSON 结果行和退出码。
- `web_app.py` / `file_transfer.py` 无头入口都在 `--run-task` 之前识别 `--run-sync-file`。
- 测试：解析参数；单 job JSON 文件实际复制 a.dcm、rc=0、JSON copied=1。
- 说明：这是本项目 JSON 任务文件，不兼容 FFS `.ffs_batch` XML 格式；命名任务仍可用
  `--run-sync <名字>`。
- v2.7.72 已构建到 `delivery\文件传输工具-v2.7.72\`
  （完整版 SHA256 `72392334...`，轻量版 `bcf67330...`），未现场验收。

---

## 88. 真实 FTPS 临时服务器验收（2026-12-27，v2.7.72）

- 在 `D:\AI\99-temp\ftps-deps` 临时装 pyOpenSSL（不进正式依赖）；用 cryptography 生成自签
  证书 + RSA key，pyftpdlib `TLS_FTPHandler` 起本机 FTPS（控制/数据通道均强制 TLS）。
- profile：`tls_mode=explicit`、`allow_selfsigned=True`；测试同步上传/下载：
  - 上传 a.dcm → done copied=1，remote 内容 REAL-FTPS-OK；
  - two-way 下载 b.dcm → done copied=1，本地 FTPS-DOWN；a.dcm equal。
- 说明：真实 TLS 协议栈+证书握手已验证；未覆盖 implicit FTPS 与真实医院服务器。

---

## 89. 原传输页 FTPS 配置丢 tls_mode bug 修复（2026-12-27，v2.7.73）

- 现象：临时强制 TLS 的 FTPS 服务器下，原无头 `--run-task` 报
  `550 SSL/TLS required on the control channel`，日志显示以明文连接。
- 原因：`transfer_form.TransferForm._apply_active_profile` 从 profile 复制时只取
  `host/port/user/password/remote_dir`，丢掉 `tls_mode` 和 `allow_selfsigned`；
  `ftp_source_config` 永远没有 TLS 参数，`FTPHelper` 按 none 连接。
- 修复：`stripped` 增加 `tls_mode`、`allow_selfsigned`。
- 验证：临时 pyOpenSSL+pyftpdlib TLS_FTPHandler（控制/数据强制 TLS、自签证书），
  原 `file_transfer.py --run-task E2E-OrigFTPS`：rc=0，dest a.dcm=ORIG-FTPS-OK，
  日志复制 1/跳过 0/失败 0。新增单测检查 `_apply_active_profile` 保留 TLS 字段。
- 说明：原传输页没有 SFTP；断点续传/失败重试仍待定向回归。
- v2.7.73 已构建到 `delivery\文件传输工具-v2.7.73\`
  （完整版 SHA256 `419f4463...`，轻量版 `f6d605a9...`），未现场验收。

---

## 90. 原传输页本地断点续传 worker 线程日志 bug 修复（2026-12-27，v2.7.74）

- 现象：预置 5MB 源、2MB `.part` 和续传上下文后，无头 `--run-task` 失败：
  `失败跳过: ... - _update_log 必须在主线程调用`，目标未生成。
- 原因：`_atomic_write_local` 的续传分支在 worker 线程直接调 `self._ui._update_log`；
  主线程守卫抛异常。
- 修复：改为 `self._ui._threadsafe_log`。
- 验证：同一现场重跑 rc=0，日志 `[续传] a.dcm 上次已写 40.0%，从断点接着写`，
  目标 5MB 源内容一致、.part 清理；新增单测让 `_update_log` 抛错并检查 threadsafe 日志。
- 仍缺：失败重试定向回归。
- v2.7.74 已构建到 `delivery\文件传输工具-v2.7.74\`
  （完整版 SHA256 `877a3a31...`，轻量版 `b5075c90...`），未现场验收。

---

## 91. 原传输页失败后重跑验证（2026-12-27，v2.7.74）

- 临时源目录 a.dcm、b.dcm；用 Win32 CreateFileW share=0 独占锁 b.dcm，跑无头
  `--run-task E2E-FailRetry`：rc=1、a 复制成功、b 失败（WinError 32）、失败 1。
- 释放锁后跑同一任务：rc=0、复制 1（b.dcm=B-LOCKED）、跳过 1（a.dcm 已成功）、失败 0。
- 说明：这是“失败后重跑”恢复，不是界面「重传失败」按钮的定向测试；UI 按钮仍待验证。
- 测试产生的两个 transfer_failed_*.log 已从项目根清理；数据保留在 99-temp。

---

## 92. 打包 exe v2.7.74 最终链路抽检（2026-12-27）

- 用 `dist\文件传输工具.exe`（VersionInfo 2.7.74）跑原传输页 FTPS：
  临时强制 TLS 服务器 + `--run-task E2E-orig-ftps-exe`，rc=0，dest a.dcm=EXE-FTPS-OK。
- 同一 exe 跑 `--run-sync-file job.json`：rc=0，JSON copied=1、bytes=13、failed=0，
  右端 s.dcm=SYNC-FILE-EXE。
- 说明：验证的是打包产物，不只是源码；临时 FTPS 服务器仍非医院现场。

---

## 93. Web 重传失败按钮定向验证（2026-12-27，v2.7.74）

- 临时数据目录写 UX state（本地 src→dst，2 文件），启动 `web_app.py --port 52999 --no-browser`。
- 独占锁 b.dcm，`/api/invoke {"action":"click","target":"start_btn"}`：
  a.dcm 成功、b.dcm 失败。
- 释放锁后 `/api/invoke ... retry_btn`：b.dcm 补传成功，内容 B-RETRY；a.dcm 保留。
- Web 按钮调用的是与 Tk 相同的 Tk button command（`_retry_failed`），所以同一核心链路；
  Tk 窗口本身未另做人工点击测试。

---

## 94. 失败清单写入回退 data 目录（2026-12-27，v2.7.75）

- 原 `_save_failed_list` 只写 exe/源码所在目录；装在 Program Files 等不可写目录时清单保存失败。
- 现在依次尝试 exe 同目录 → `config.DATA_DIR`（同一路径不重复），每个候选都用 `.tmp` +
  os.replace；全部失败才记日志并返回 None。
- 测试：monkeypatch sys.frozen=True、sys.executable 指向不存在的目录，DATA_DIR 指向临时目录；
  `_save_failed_list` 返回 data 目录下路径且内容正确。
- v2.7.75 已构建到 `delivery\文件传输工具-v2.7.75\`
  （完整版 SHA256 `2c8e4302...`，轻量版 `9ecf5c12...`），未现场验收。

---

## 95. Volume Shadow Copy（VSS，本地源文件复制）（2026-12-27，v2.7.76）

- 用户允许提权后，当前会话已是 High Mandatory Level，`vssadmin list shadows` 可读。
- 新增 job `vss`（默认 false）；Tk/Web 高级设置勾选「使用卷影复制读取被占用的源文件（VSS，需管理员；仅本地磁盘）」。
- `_vss_create_shadow(volume_root)`：Windows PowerShell 调 `[wmiclass]'Win32_ShadowCopy'.Create(vol,'ClientAccessible')`，
  `Get-WmiObject` 取 `DeviceObject`；失败抛 SyncError。
- `_attach_vss_shadows(endpoints)`：收集本地非 UNC 端点卷，建影子；给 LocalEndpoint 设
  `shadow_root = device + 相对卷根路径`。`LocalEndpoint.read_path(rel)` 读影子，`child_path` 写原目录。
- 复制/校验路径（`hash_file`、`_copy_local_to_local`、`_copy_local_to_ftp`、`_copy_explicit`、
  `_copy_within_endpoint`、原生 copy/dated 任务、worker 探测）改用 read_path；目标/版本/删除仍写原路径。
- execute 开始前 attach，finally 调 `vssadmin delete shadows /shadow=<id> /quiet`。
- 实测（管理员）：D:\99-temp\vss-e2e 左端 a.dcm 被 CreateFileW share=0 独占锁住；
  job vss=True，build_plan→execute：status done、copied=1、failed=0，右端=VSS-CONTENT；
  vssadmin 显示 D: 影子数为 0（临时影子已清理）。
- 测试：`test_sync_vss.py` 在管理员下跑同一场景，非管理员自动 skip；config 默认/true 单测。
- content 对比：`LocalEndpoint.vss_lazy` 在 `hash_file` 读实时文件失败时临时建该卷影子、哈希后
  立即删除；`job.vss=True` 时本地计划改用 Python 路径（原生 C++ merge_plan 自己算哈希，
  不能走影子），因此 VSS 任务计划阶段比原生慢，但锁住源文件可做 content 对比。
- 测试 `test_vss_content_compare_reads_locked_source`：左右同大小同 mtime、内容不同，左端
  独占锁，compare=content、vss=True：build_plan 走 lazy 影子哈希，execute 再走 execute 影子，
  右端变为 VSS-CONTENT。
- 限制：UNC 不建影子；VSS 只覆盖本地盘；vss=True 本地计划走 Python 路径。
- 打包 exe 抽检：v2.7.76 `--run-sync-file` 在独占锁 a.dcm 下 rc=0、copied=1、右端
  VSS-EXE-OK，vssadmin D: 影子数为 0。
- v2.7.76 已构建到 `delivery\文件传输工具-v2.7.76\`
  （完整版 SHA256 `3e43026a...`，轻量版 `b03f6186...`），未现场验收。
- 打包 exe v2.7.77 复测 compare=content + 左端独占锁：rc=0、copied=1、right=VSS-CONTENT，
  D: 影子数 0；`test_sync_vss.py` 共 2 个 VSS 用例（复制 + content 对比）。
- v2.7.77 已构建到 `delivery\文件传输工具-v2.7.77\`
  （完整版 SHA256 `7c21e4e8...`，轻量版 `cd301dea...`），未现场验收。

---

## 96. FFS `.ffs_batch` / `.ffs_gui` XML 导入（2026-12-27，v2.7.78）

- 对照 FreeFileSync/Source/config.cpp（XmlFormat 23）实现只读 `sync_ffs.import_ffs_batch`：
  - `<Compare Variant=TimeAndSize|Content|Size Symlinks=Exclude|Direct|Follow>`
  - `<Synchronize><Differences LeftOnly/LeftNewer/RightNewer/RightOnly=left|right|none>`
    或 `<Changes><Left Create/Update/Delete><Right ...>` → 本项目 custom 5 桶规则；
    Changes 映射到 `custom_use_changes=True`；删除动作存在时 `allow_delete=True`。
  - `DeletionPolicy` Versioning/RecycleBin/Permanent → version/recycle/permanent；
    `VersioningFolder Style=TimeStamp-Folder|TimeStamp-File|Replace`、`MaxAge`、相对目录。
  - `Filter Include/Exclude`、`SizeMin/SizeMax` Unit、`TimeSpan` Type（当前映射到 max_age_days）。
  - `Batch ErrorDialog=Cancel` → `cancel_on_error=True`。
  - `FolderPairs` 多个 `<Pair>` 导入为多对；每对 `<Filter>` 保留。
- `sync_cli.run_sync_file` 对 `.ffs_batch/.ffs_gui/.xml` 或首字节 `<` 走 XML 导入；
  其他仍走 JSON；仍用 `run_sync_job(record_schedule=False)` 无头执行并输出 JSON。
- 测试：`test_sync_ffs.py` 3 项：Differences 镜像 XML 字段映射；真实 XML 执行（左 a.dcm
  复制到右、右 b.dcm 删除进 `versions` TimeStamp-File）；Changes 双向方向映射。
- 限制：不支持导出 FFS XML、远程 FTP/SFTP XML 路径、每对独立 Compare/Synchronize；
  TimeSpan 只映射 max_age_days；FFS 的 PostSync/Email/GlobalSettings 不导入。
- 打包 exe v2.7.78 `--run-sync-file job.ffs_batch` 实测：rc=0、copied=1、deleted=1，
  右端 a.dcm=FFS-XML-EXE，旧 b.dcm 进入 versions/时间戳/b.dcm。
- v2.7.78 已构建到 `delivery\文件传输工具-v2.7.78\`
  （完整版 SHA256 `425d8bdf...`，轻量版 `05e7d5d5...`），未现场验收。

### 96.1 FFS BATCH XML 导出（2026-12-27，v2.7.79）

- `sync_ffs.export_ffs_batch(job,path)`：写 `<FreeFileSync XmlType="BATCH" XmlFormat="23">`；
  Compare（TimeAndSize/Content/Size、Symlinks Exclude/Direct/Follow）、Synchronize Differences
  （由 job 的 variant/custom_rules 计算 5 桶方向）、DeletionPolicy、VersioningFolder
  Style/MaxAge/version_dir、Filter Include/Exclude/Size/Time、FolderPairs 每对 Filter、
  Batch ErrorDialog Cancel/Show。
- CLI：`--export-sync <任务名> <xml路径>`（web_app/file_transfer 入口都识别），输出 JSON；
  只支持本地路径；远程端点导出会报错。
- 测试：`test_sync_ffs.py` 导入→导出→再导入，规则/allow_delete/compare/版本命名/keep days/
  cancel/include/大小过滤一致；`test_sync_cli.py` 命名任务导出并重新导入。
- 限制：总是导出 Differences；`custom_use_changes` 被折叠为 5 桶；backup 的日期副本动作
  无法表达（导出为 none）；不支持 FFS 远程路径、每对独立 Compare/Synchronize、PostSync/Email。
- 导出时不写默认 0 的 SizeMin/SizeMax/TimeSpan（避免被 FFS 当成 0 上限）；v2.7.80 修正。
- v2.7.80 已构建到 `delivery\文件传输工具-v2.7.80\`
  （完整版 SHA256 `2eb08b7f...`，轻量版 `234c0840...`），未现场验收。

---

## 98. CopyFilePermissions：本地 ACL/DACL 复制（2026-12-27，v2.7.81）

- 先实测：源文件写 `secret` ADS=ADS-VALUE，同步后目标 ADS 仍为 ADS-VALUE（CopyFileEx 自带）；
  源文件 `icacls /grant Everyone:R`，同步后目标 ACL 没有 Everyone（默认不复制）。
- 新增 job `copy_permissions`（默认 false，Tk/Web 高级设置可勾选）；`_copy_dacl` 用
  `GetNamedSecurityInfoW`（DACL_SECURITY_INFORMATION=4）+ `SetNamedSecurityInfoW` 复制 DACL，
  成功后 LocalFree 安全描述符；失败抛 SyncError。
- 接入 `_copy_local_to_local`、`_copy_explicit`、`_copy_within_endpoint`；job 开启时禁用原生
  批量复制/日期批量（改 Python 路径），保证每个本地复制都应用 DACL。
- 测试 `test_sync_acl.py`：icacls 给源 Everyone:R，copy_permissions=True 同步，目标 icacls
  包含 Everyone:(R)。
- 限制：只复制 DACL，不复制 owner/SACL/审计；FTP/SFTP 无 ACL；开启时性能低于原生批量；
  VSS 影子路径的 ACL 读取可能不同（未专门测试）。
- 打包 exe v2.7.81 `--run-sync-file` + copy_permissions=True 实测 rc=0、copied=1，
  目标 icacls 包含 Everyone:(R)。
- v2.7.81 已构建到 `delivery\文件传输工具-v2.7.81\`
  （完整版 SHA256 `34867d99...`，轻量版 `90ffd227...`），未现场验收。

---

## 99. TimeStamp [File] 版本按天清理（2026-12-27，v2.7.82）

- `_purge_old_versions` 传入 `version_naming`；`_purge_endpoint_versions`：
  - time_folder：保持原时间戳目录清理；
  - time_file：`_purge_time_file_versions` 递归遍历 version_dir，正则匹配文件名尾部
    ` <YYYYMMDD-HHMMSS>`（可带 `-N` 和扩展名），时间早于 cutoff 则 delete_rel；
  - replace：直接返回 0（FFS Replace 不保存 MaxAge）。
- FFS XML 导入/导出：Style=Replace 时忽略/不写 MaxAge。
- 测试：预置 `a.dcm 20200101-000000.dcm`（旧）和 `a.dcm 20991231-235959.dcm`（新），
  version_naming=time_file、version_keep_days=1 跑同步：旧文件删除、新文件保留。
- 仍无版本份数/总大小策略。
- v2.7.82 已构建到 `delivery\文件传输工具-v2.7.82\`
  （完整版 SHA256 `93259354...`，轻量版 `415ffdb8...`），未现场验收。

---

## 100. 超 260 字符长路径选项（2026-12-27，v2.7.83）

- 实测：`\\?\D:\...` 扩展路径下 272 字符相对路径/305 字符全路径，当前扫描/原生复制/Python
  计划直接可用；正常路径因 LongPathsEnabled=0 在 os.mkdir 就失败。
- 新增 job `long_paths`（默认 false，Tk/Web 可勾选「使用扩展长路径（\\?\，支持超过 260 字符路径）」）。
- `LocalEndpoint.enable_long_path`：本地盘 root 加 `\\?\`，UNC 加 `\\?\UNC\`；计划/execute/
  cleanup 端点均应用；`_vss_volume_root` 会剥掉 `\\?\` 再取盘符，兼容 VSS。
- 实测（普通 root 输入 + job.long_paths=True）：创建 8 层、272 字符相对路径源文件，
  build_plan copy_l2r、execute done copied=1，右端内容 LONG-OPTION；无 LongPathsEnabled 依赖。
- 单测 `test_local_endpoint_enable_long_path` 检查前缀；完整深路径为手工脚本验证。
- 限制：默认关闭；只对本地/UNC 端点；FTP/SFTP 不支持扩展路径前缀。
- 打包 exe v2.7.85 复测：`--run-sync-file` long_paths=True，272 字符相对路径 rc=0、
  copied=1、右端 LONG-EXE。
- v2.7.83 已构建到 `delivery\文件传输工具-v2.7.83\`
  （完整版 SHA256 `3541ce1b...`，轻量版 `7c351aed...`），未现场验收。

---

## 101. 版本按份数保留（MaxCount）（2026-12-27，v2.7.84）

- 新增 job `version_keep_max`（默认 0 不限）；Tk/Web 高级设置「版本保留(份)」。
- `_purge_count_versions`：
  - time_folder：按时间戳目录收集文件，以原始相对路径分组，保留最新 N 份；
  - time_file：从 `<原名> <stamp>[ -N][.ext]` 反推原始相对路径，保留最新 N 份；
  - replace：不处理。
  - 与 `version_keep_days` 独立：days=0 且 max>0 仍执行份数清理（修了原来的 days<=0 提前 return）。
- FFS XML：导入 `MaxCount`、导出 `MaxCount`（非 replace）。
- 测试：time_file 5 个版本（20200101..05），keep_days=0、keep_max=2 → 只留 20200104/05；
  FFS XML roundtrip 的 MaxCount=9 保留。
- 仍缺：MinCount、版本总大小策略。
- v2.7.84 已构建到 `delivery\文件传输工具-v2.7.84\`
  （完整版 SHA256 `531f57f4...`，轻量版 `db4666be...`），未现场验收。

---

## 102. MinCount 与分组保留统一（2026-12-27，v2.7.85）

- 新增 job `version_keep_min`（默认 0）；Tk/Web「至少保留(份)」；FFS XML MinCount 导入/导出。
- `_purge_old_versions` 改用 `_purge_grouped_versions`：
  - 按原始相对路径分组（time_folder 从时间戳目录下相对路径，time_file 从文件名反推）；
  - days>0 时先取时间 >= cutoff 的版本数，再用 min_count 抬高、max_count 压低；
  - days<=0 时忽略 min_count（FFS 语义），仅按 max_count；
  - 每组按时间排序，删除多余旧文件；time_folder 删空目录（保留版本根）。
- 测试：time_file 5 个 2020 年版本，days=1、min_count=3 → 保留最新 3 份；
  time_folder 旧时间戳目录删除并移除空目录；旧测试继续通过。
- 仍无版本总大小策略。
- v2.7.85 已构建到 `delivery\文件传输工具-v2.7.85\`
  （完整版 SHA256 `c454c231...`，轻量版 `e647bb99...`），未现场验收。

---

## 103. FFS XML 远程 FTP/SFTP 路径（2026-12-27，v2.7.86）

- 对照 FreeFileSync ftp.cpp/sftp.cpp 路径语法：
  `ftp://[user[:pass]@]host[:port]/path[|ssl][|pass64=...]`、
  `sftp://.../path[|zlib][|pass64=...]`。
- `sync_ffs._parse_remote_path`：urllib.parse 解析 host/port/user/password（URL decode），
  pass64 base64 解码，ftp `|ssl`→tls_mode=explicit，sftp `|zlib`→compress=True；生成
  profile（name ffs-<pair>-<side>）并写入 job["profiles"]，endpoint 用 kind/path/profile。
- config._clean_sync_job 保留 job profiles；SyncEngine.build_plan/execute/cleanup 的 pmap
  会合并 job profiles（setdefault），所以 XML 任务不依赖全局配置也能连。
- `_remote_phrase`：导出时把 ftp/sftp endpoint + profile 写回 URL（urlquote 密码，默认端口省略，
  ftp explicit 加 `|ssl`，sftp compress 加 `|zlib`）；`sync_cli.export_sync_job` 传全局 profiles。
- 测试：`test_sync_ffs.py` 解析 `ftp://u:p%40ss@127.0.0.1:2121/backup|ssl` → profile password
  p@ss、tls explicit，导出文本一致、再导入成功；`test_sync_ftp.py` 用真实 pyftpdlib + XML
  内嵌 profile（不传全局 profiles）build_plan/execute 上传 a.dcm=XML-FTP 成功。
- 限制：未支持 sftp keyfile/agent、ftp/sftp `timeout`/`chan` 选项、自签证书选项；每对独立
  Compare/Synchronize 仍未导入；密码会随任务/XML 落盘（FFS 同）。
- v2.7.86 已构建到 `delivery\文件传输工具-v2.7.86\`
  （完整版 SHA256 `c772ccd5...`，轻量版 `ca3376f1...`），未现场验收。

---

## 104. FFS XML 的 Tk/Web 界面导入导出（2026-12-27，v2.7.87）

- `SyncTab.import_ffs_job_file(path)`：调用 sync_ffs.import_ffs_batch；同名任务追加 `_2`；新 id；
  追加到 `_doc["jobs"]`、设 active、保存、加载界面变量；返回 (True,name)。
- `SyncTab.export_ffs_job_file(path, job_id=None)`：取当前/指定任务，加载全局 profiles，
  调用 export_ffs_batch(job,path,profiles=profiles)。
- Tk 任务管理：新增「导入 FFS XML…」「导出 FFS XML…」按钮，用系统文件对话框；错误弹框。
- Web 任务管理：`#sj-import-ffs` / `#sj-export-ffs` 按钮，用 askText 输入路径，调用语义
  `sync_job_import_ffs` / `sync_job_export_ffs`；后端调用同一 SyncTab 方法。
- 测试：`test_synctab_import_export_ffs_methods` 用无界面 SyncTab 实例导入 XML→任务入库→导出；
  ruff/node --check 通过。真实 Tk/Web 人工点击未在本轮做。
- Web 后端实测：临时 Web 应用 `/api/invoke` semantic `sync_job_import_ffs` → state jobs
  出现 `in`（1 对目录）；`sync_job_export_ffs` → out.ffs_batch 写出；真实点击仍待人工。
- v2.7.87 已构建到 `delivery\文件传输工具-v2.7.87\`
  （完整版 SHA256 `3515e271...`，轻量版 `d392e028...`），未现场验收。

---

## 105. SFTP keyfile/agent 认证（2026-12-27，v2.7.88）

- FFS XML 远程 URL 解析 `sftp://...|keyfile=<路径>` 和 `|agent`；profile 新增 `keyfile`、
  `use_agent`（config._clean_profile 保留，UI 表单仍以密码为主）。
- SftpEndpoint._get_conn：
  - keyfile 存在：expand_local_path(keyfile)，paramiko `key_filename`、password=None、
    look_for_keys=True、allow_agent=use_agent；
  - agent：password=None、allow_agent=True、look_for_keys=False；
  - 否则维持密码认证 allow_agent=False/look_for_keys=False。
- 导出 URL 时 profile.keyfile/use_agent 写回 `|keyfile=...` / `|agent`。
- 测试：FFS XML 解析 keyfile/agent/zlib 并导出；真实 paramiko RSA 私钥 + 临时 SFTP 服务器
  （StubServer 接受 publickey）通过 SftpEndpoint/engine 上传 a.dcm=KEY-AUTH 成功。
- 限制：`chan`、`timeout`、自签证书选项仍未支持；keyfile/agent 仅 XML/CLI 配置，无 UI 表单字段。
- v2.7.88 已构建到 `delivery\文件传输工具-v2.7.88\`
  （完整版 SHA256 `652dda53...`，轻量版 `4c095012...`），未现场验收。

---

## 106. FFS URL `timeout=` 选项（2026-12-27，v2.7.89）

- config._clean_profile 新增 `timeout`（0..3600，默认 0）；FtpEndpoint/SftpEndpoint
  的 `_timeout = int(profile.timeout or engine timeout)`。
- sync_ffs._parse_remote_path 解析 `|timeout=N` 写入 profile；_remote_phrase 导出时写回。
- 测试：sftp URL `|keyfile=...|agent|zlib|timeout=30` → profile timeout=30；导出包含
  timeout=30；profile 清洗 timeout/keyfile/use_agent。
- 仍缺：`chan` 选项、FTP 自签证书选项（FFS 无对应 URL 选项）；每对独立配置。
- v2.7.89 已构建到 `delivery\文件传输工具-v2.7.89\`
  （完整版 SHA256 `561a66cd...`，轻量版 `e3069cd3...`），未现场验收。

---

## 107. FFS 每对 Compare 覆盖（2026-12-27，v2.7.90）

- `_clean_sync_pair` 新增可选 `compare`（time_size/content/size，空=继承 job）；
  `_plan_pair` 若 pair.compare 存在则用 `dict(job)` 覆盖 compare，再走原计划路径。
- FFS XML：导入 Pair 下 `<Compare Variant=...>` 到 pair["compare"]；导出时写回 Pair Compare。
- 测试：全局 TimeAndSize + pair Compare Content；导入后 pair.compare=content；导出含
  `<Compare Variant="Content"`；本地同步两文件同大小同 mtime 内容不同，全局 time_size 无动作，
  pair.compare=content 后 plan action=copy_l2r。
- 限制：只支持每对 Compare；每对 Synchronize/DeletionPolicy/Versioning 覆盖仍未实现。
- 打包 exe v2.7.90 `--run-sync-file` JSON job（全局 time_size、pair.compare=content、
  backup、两文件同大小同 mtime 内容不同）实测 rc=0、copied=1、右端 AAAA，确认 per-pair
  Compare 进入打包产物。

---

## 108. FFS 每对 Synchronize 覆盖（2026-12-27，v2.7.91）

- config._clean_sync_pair 保留 pair 级覆盖：symlink_mode、variant、custom_rules、
  custom_use_changes、allow_delete、delete_mode、version_naming、version_dir、
  version_keep_days/max/min（compare 已有）。
- sync_ffs._parse_sync_fields 解析 Synchronize（Differences/Changes、DeletionPolicy、
  VersioningFolder Style/MaxAge/MaxCount/MinCount），import 时 Pair 下 Synchronize →
  pair 覆盖；export 时若 pair 有覆盖，写 Pair/Synchronize（_write_sync_fields）。
- _plan_pair 用 pair 覆盖构造 pjob；build_plan 的 backup normalize 用 pjob；
  execute 的 _run_serial 对每个 item 取 pair 覆盖 pjob 调 _run_item（version naming/
  delete mode 等 per-pair 生效）；有 pair 覆盖时禁用原生 copy/dated/delete 批量，统一 Python。
- 测试：FFS XML 全局备份 + pair 镜像：pair.variant=custom、right_only=delete_r、
  allow_delete/version/time_file/keep 5 导入；导出含两个 Synchronize；本地执行全局 backup +
  pair 镜像：a 复制到右、b 删除进版本目录。
- 修回归：pair 清洗后不再总是带空 `compare` 键（否则所有任务都误判为有 pair 覆盖并禁用
  原生批量）；空 compare 不写入 pair。
- v2.7.91 已构建到 `delivery\文件传输工具-v2.7.91\`
  （完整版 SHA256 `4eef3135...`，轻量版 `f6e8f312...`），未现场验收。

### 108.1 per-pair version_dir 执行修复（2026-12-27，v2.7.92）

- 打包 exe 测试 pair Synchronize 镜像时发现：删除文件进了全局 version_dir，而不是 pair 的 `pv`。
- 原因：execute 中 endpoints.version_dir 只按全局 job 设置；_run_item 的 pjob 虽带 pair
  version_dir，但端点对象没有更新。
- 修复：execute 设置全局端点后，再按 pair.version_dir 更新该 pair 的 left/right endpoint
  version_dir/version_skip。
- 测试改为 pair version_dir="pv" 并断言右端 `pv/.../b.dcm`；随后重测打包 exe。
- 打包 exe v2.7.92 复测：rc=0、copied=1、deleted=1，右端只剩 a.dcm=AAAA，
  b.dcm 在 `pv/20261227-174655-1/b.dcm`。
- v2.7.92 已构建到 `delivery\文件传输工具-v2.7.92\`
  （完整版 SHA256 `0e85a9c1...`，轻量版 `0016cd3b...`），未现场验收。

---

## 109. FFS ftp|ssl 导入证书策略对齐（2026-12-27，v2.7.93）

- 对照 FFS ftp.cpp：FFS 对 FTP TLS 设置 CURLOPT_SSL_VERIFYPEER=0/VERIFYHOST=0，
  不校验证书；其 URL 也没有 selfsigned 选项。
- 因此 sync_ffs 导入 `ftp://...|ssl` 时 profile.allow_selfsigned=True（与 FFS 行为一致）；
  自己的 UI profile 仍可单独选择是否允许自签证书。
- 测试：导入 `ftp://u:p%40ss@127.0.0.1:2121/backup|ssl` → tls_mode=explicit 且
  allow_selfsigned=True。
- 仍未支持：`chan`；导出总是 Differences、backup 日期副本无法表达。
- v2.7.93 已构建到 `delivery\文件传输工具-v2.7.93\`
  （完整版 SHA256 `0a0d45cc...`，轻量版 `609c7c34...`），未现场验收。

---

## 110. 高级 UI：拖入、右键排除、外部程序/宏、缩略图（2026-12-27，v2.7.94）

- **拖入**：
  - 新增 ui_dnd：可选 tkinterdnd2 根（DND_AVAILABLE=False 时普通 Tk，不影响运行）；
    parse_drop_data 支持 Tcl 列表、file:// URI、Windows 路径。
  - Tk：原传输页源列表、目录对对话框左右路径、同步目录对卡片注册 drop；
    file_transfer 真实 root / web_app.run_tk 用 ui_dnd.create_root。
  - Web：源列表、同步目录对卡片、目录对左右路径监听 dragenter/dragover/drop；
    解析 text/uri-list/file URI 或 text/plain 路径；拿不到完整路径时提示用浏览。
- **右键排除**：Tk 计划列表 <Button-3>、Web 计划行 contextmenu；调用
  SyncTab.exclude_rel → 把 `\rel` 追加到该 pair.exclude_patterns、保存、重置计划。
- **外部程序/宏上下文菜单**：复制完整路径、打开所在文件夹、用默认程序打开、
  运行外部程序…（输入命令）；宏 `%file% %dir% %name% %rel% %side% %pair%`。
  Tk 调 SyncTab.file_action；Web 语义 sync_file_action；仅本地端点。
- **缩略图**：SyncTab.thumbnail 用 Pillow 生成 PNG；Web `/api/sync/thumb` 行内 img
  （本地图片扩展名）；Tk 选中计划行在 sync_thumb_label 显示预览。
- 测试：test_sync_ui_advanced.py 覆盖 exclude_rel 去重、file_action copy、thumbnail PNG/
  非图片 None/缺文件；ruff/node --check 通过。真实人工拖放/点击/外部程序启动未做。
- 打包 Tk 冒烟：v2.7.94 exe `--tk` 启动后主窗口标题“文件传输工具 v2.7.94”，说明
  tkinterdnd2 根/资源已打包；人工拖放、右键菜单点击仍未做。
- v2.7.94 已构建到 `delivery\文件传输工具-v2.7.94\`
  （完整版 SHA256 `812960aa...`，轻量版 `05a7cd40...`），未现场验收。

---

## 111. 版本号调整为 2.8.0（2026-12-27）

- 2.7.94 是内部逐次递增的补丁号；高级 UI 四项完成后，按用户要求改为功能版本 **2.8.0**。
- 仅版本号变化，无功能代码改动；全量回归仍 348 passed / 2 skipped。
- 已重建 exe/完整版/轻量版安装包到 `delivery\文件传输工具-v2.8.0\`：
  完整版 SHA256 `704d0992...`，轻量版 `b660a6a3...`，exe VersionInfo 2.8.0。
- v2.7.90 已构建到 `delivery\文件传输工具-v2.7.90\`
  （完整版 SHA256 `29155a7b...`，轻量版 `254b7964...`），未现场验收。
