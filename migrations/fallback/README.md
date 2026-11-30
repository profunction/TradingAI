# Nightbrew AI Trading Terminal — TimescaleDB 可执行降级路径

> 版本：v1.0（任务 #18） | 作者：tech-engineer（程远）
> 依据：`docs/OPEN_SOURCE_RESEARCH.md`、`docs/DATABASE_SCHEMA.md §5.1`、
> `docs/DATA_CENTER.md §1.1`、`docs/ARCHITECTURE.md` 数据契约段、
> `docs/CONFIGURATION.md §4.2`
> 上游任务：#15（主路径 001–009 + `backend/app/data/`）、#18（本目录）

**状态声明**：本目录是**可直接 `psql -f` 执行**的纯 PostgreSQL SQL 规格。

**2026-11-30 本机实跑记录（用户授权的本地准备阶段）**：已在便携
PostgreSQL 17.12（EDB binaries，`127.0.0.1:5433`，trust 仅限本机回环）按
§3 顺序执行全部 8 个文件，`ON_ERROR_STOP=1` 下**零错误**；建库对象 54 表 /
138 索引 / 3 RLS 策略 / 19 行源 seed。S02（快照 payload 不可变 trigger）、
S03（`client_order_id` 幂等 UNIQUE）、S05（VERIFIED 无证据 CHECK）、
S07（非法 OHLC CHECK）、S09（受限角色改 `audit_logs` → permission denied）
实测全部按预期拒绝；S08 demo/live 物理隔离实证。S10 保留策略与主路径
TimescaleDB 9 SQL 仍未实跑，需目标电脑验收；本机实跑不改变「主路径未验证」
与「Timescale License 待法务复核」结论。执行验证细节由目标 Windows 电脑
部署时复核。

主路径 `migrations/README.md §4` 曾把降级实现写成内嵌 `[PG-FALLBACK]` 注释块；
本目录把它升级为独立可执行脚本。**注释块保留在 001/002/003/008 中作为
就地说明，但不再作为降级的执行依据**（见 §7）。

---

## 1. 何时选择降级路径

触发条件来自 Phase 1 许可证核查结论（`docs/OPEN_SOURCE_RESEARCH.md`）：

- TimescaleDB 为**双许可**：`tsl/` 目录外 Apache-2.0，`tsl/` 目录内为
  **Timescale License**（非 OSI，限制「作为服务对外提供」）。
- `docker-compose.yml` 锁定的 `timescale/timescaledb:2.16.0-pg16` 镜像包含
  TSL 代码，须由 **legal-advisor 复核**后方可用于生产。
- 当前配置保留 `TIMESCALE_ENABLED=true`（主路径）；但**必须存在一条不依赖
  TSL 的可执行路径**。若法务判定不可用，或目标电脑无法安装 TimescaleDB
  扩展，则整体切换到本目录。

**决策是二选一、全库级别**：同一数据库不得混跑主路径与降级路径。
两条路径会创建同名对象（`market_ticks` / `candles` / `candles_1h` 等），
混跑会在 DDL 阶段直接报错，且 `003_pg_views.sql` 末尾有显式运行时断言。

---

## 2. 文件清单与职责

| 文件 | 职责 | 替代的主路径文件 |
| --- | --- | --- |
| `001_pg_partition.sql` | `pgcrypto`、公共 trigger 函数、按月 `PARTITION BY RANGE (time)` 分区表、按月预建分区函数、19 行数据源 seed | `001_extensions.sql`、`002_core_market.sql`、`003_sources_quality.sql` |
| `002_pg_retention.sql` | `retention_policies` / `parquet_archive_log`、过期分区 DROP、普通表分批 DELETE、统一调度 `fn_run_retention()`、幂等断言 | 002/003 的 `add_compression_policy` / `add_retention_policy` |
| `003_pg_views.sql` | `v_equity_curve`、`candles_1h` / `candles_1d` 普通物化表、窗口化幂等 upsert 刷新函数、保留策略登记、运行时断言 | `008_views.sql` |

**主路径 `004/005/006/007/009` 是纯普通表 DDL，两条路径复用同一份文件**，
本目录不重复定义（已 grep 全量确认这 5 个文件不含任何
`timescaledb` / `create_hypertable` / `add_*_policy` / `time_bucket` /
`first(` / `last(` 语句）。

---

## 3. 完整执行顺序（严格按序，不可乱序、不可与主路径混跑）

| 步 | 文件 | 说明 |
| --- | --- | --- |
| 1 | `fallback/001_pg_partition.sql` | 空库执行；建 4 张分区表 + 19 源 seed + 首次预建分区 |
| 2 | `migrations/004_research.sql` | 研究层（依赖 001 的 `data_snapshots` FK） |
| 3 | `migrations/005_trading.sql` | 交易层（`orders` / `positions_demo` / `positions_live` / `account_balances`） |
| 4 | `migrations/006_backtest.sql` | 回测层 |
| 5 | `migrations/007_budget_audit.sql` | 预算 / 审计 / 用户角色 / 限流计数 |
| 6 | `fallback/002_pg_retention.sql` | 此时 `orders` / `api_usage` / `audit_logs` 均已存在，末尾运行时断言可通过 |
| 7 | `fallback/003_pg_views.sql` | 依赖 005 的 `account_balances` 与 002 的 `retention_policies` |
| 8 | `migrations/009_rls.sql` | RLS 策略与最小权限 |

**绝对不执行**：`migrations/001_extensions.sql`、`002_core_market.sql`、
`003_sources_quality.sql`、`008_views.sql`。

执行示例（Windows Git Bash / PowerShell 同理，建议全程 `-v ON_ERROR_STOP=1`）：

```bash
psql -v ON_ERROR_STOP=1 -d nightbrew -f migrations/fallback/001_pg_partition.sql || exit 1
for f in migrations/004_research.sql migrations/005_trading.sql \
         migrations/006_backtest.sql migrations/007_budget_audit.sql; do
  psql -v ON_ERROR_STOP=1 -d nightbrew -f "$f" || exit 1
done
psql -v ON_ERROR_STOP=1 -d nightbrew -f migrations/fallback/002_pg_retention.sql || exit 1
psql -v ON_ERROR_STOP=1 -d nightbrew -f migrations/fallback/003_pg_views.sql || exit 1
psql -v ON_ERROR_STOP=1 -d nightbrew -f migrations/009_rls.sql || exit 1
```

前置条件与主路径一致：PostgreSQL 16+、空库、UTF-8、应用连接使用受限角色
`nb_app`（非 owner）、执行前 `pg_dump` 备份。降级路径**不需要**安装
`timescaledb` 扩展；`pgcrypto` 为 PostgreSQL 自带扩展。

> 这些脚本同样**面向空库一次性执行**：`CREATE TABLE` / `CREATE VIEW` /
> `CREATE POLICY` 不是幂等 DDL。重跑请先按 §6 完整回滚或重建空库。
> `INSERT ... ON CONFLICT DO NOTHING` 仅用于配置表初始化，不代表整体幂等。

---

## 4. 功能差异对照（主路径 TimescaleDB → 降级路径）

| # | 主路径能力 | 位置 | 降级实现 | 影响 / 限制 |
| --- | --- | --- | --- | --- |
| 1 | `CREATE EXTENSION timescaledb` | 001 | 只 `CREATE EXTENSION IF NOT EXISTS pgcrypto` | 彻底移除 TSL 许可依赖，这是降级的目的 |
| 2 | `create_hypertable` ×3（`market_ticks` / `candles` / `orderbook_snapshots`，1 day chunk） | 002 | `PARTITION BY RANGE (time)` 按月分区 | 原生 PG 不自动建分区；越界写入会直接报错，需部署调度预建 |
| 3 | `create_hypertable('fx_rates')`（7 day chunk） | 003 | `fx_rates` 同样按月 RANGE 分区 | 同上；主 003 在纯 PG 环境会在此处失败，故必须整份替换 |
| 4 | 自动 chunk 管理 | TimescaleDB 内建 | `fn_ensure_partition()` / `fn_ensure_all_partitions(2)` | 首次部署预建「上月 / 本月 / 未来 2 月」；之后须每月调度，不建 DEFAULT 分区 |
| 5 | `timescaledb.compress` + `add_compression_policy` ×4 | 002/003 | **无等价能力**（原生 PG 无列式压缩） | 热表保持行存，磁盘占用与长区间顺序扫描成本明显更高；容量收敛靠归档后 `DROP` 分区。`CLUSTER` / `VACUUM` / `pg_repack` 为可选项，本目录不自动执行 |
| 6 | `add_retention_policy` ×4（365 / 90 / 30 / 730 天） | 002/003 | `retention_policies` + `fn_drop_expired_partitions()` + `parquet_archive_log` 归档门禁 | 只删「整月早于 cutoff」且已有 `DONE` 归档的分区；缺归档则 `SKIP` 并告警，绝不误删 |
| 7 | `time_bucket('1 hour'/'1 day', time)` | 008 | `date_trunc('hour'/'day', time)` | 在 `SET TIME ZONE 'UTC'` 下均为 UTC 对齐，聚合结果一致 |
| 8 | `first(open, time)` / `last(close, time)` | 008 | `(array_agg(x ORDER BY time [DESC], dedup_key [DESC]))[1]` | 纯 PG 标准能力；追加 `dedup_key` 保证并列时间下结果稳定 |
| 9 | `WITH (timescaledb.continuous)` 连续聚合 `candles_1h` / `candles_1d` + 自动刷新策略 | 008 | **普通物化表 + 窗口化幂等 upsert**（`fn_refresh_all_candles()`） | 非自动增量，必须显式部署定时任务；刷新窗口须整点对齐。见 §5 关键取舍 |
| 10 | `add_retention_policy(candles_1h, 730d)` / `(candles_1d, 3650d)` | 008 | `retention_policies` 的 `DELETE_ROWS` + 分批 DELETE + 归档门禁 | 按 `bucket` 范围清理；保留周期数值与主路径完全一致 |
| 11 | `v_equity_curve` 普通视图 | 008 | **逐字相同的普通视图** | 两条路径完全一致；`METRICS.md` 的 Max DD / Sharpe 口径不变 |

### 4.1 为什么不用 `MATERIALIZED VIEW` + `REFRESH`（关键取舍）

主路径连续聚合是**增量物化**：原始 1m chunk 被 90 天保留策略删除后，
已物化的 `candles_1h`（730 天）/ `candles_1d`（3650 天）**依然存在**。
若降级为普通 `MATERIALIZED VIEW` + 全量 `REFRESH`，刷新会按视图定义重新
扫描 `candles`；一旦 90 天前的 1m 分区被 `DROP`，2 年 / 10 年的历史聚合行
也会被一并抹掉，**聚合保留期退化为原始保留期**，长周期指标口径失效。

因此采用「普通表存物化结果 + 指定窗口 `INSERT ... ON CONFLICT DO UPDATE`」：
已写入的历史 bucket 不被后续刷新删除，只重算窗口内 bucket，语义等价于
连续聚合的增量刷新。这与主路径 008 的 `[PG-FALLBACK]` 注释块给定的方案、
以及 `docs/DATABASE_SCHEMA.md §5.1` / `docs/DATA_CENTER.md §1.1`
「普通物化表 + 定时刷新」的契约一致。

---

## 5. 必须完全一致的业务契约（两条路径共用）

以下对象由两条路径复用的 `004/005/006/007/009` 或逐字一致的 DDL 建立，
**降级不得改变**，否则 `DATA_CENTER.md` 快照契约与 Phase 4/5 行为会失效：

| 契约 | 落点 | 校验位置 |
| --- | --- | --- |
| `data_snapshots.payload` / `payload_digest` 不可变 | 001 的 `fn_snapshot_immutable()` + trigger（两路径逐字一致） | `003_pg_views.sql` 运行时断言 `trg_snapshot_immutable` 存在 |
| `orders.client_order_id` 全局 UNIQUE（中央 OMS 幂等键） | 主路径 005 | `002_pg_retention.sql` + `003_pg_views.sql` 双重运行时断言 |
| `positions_demo` / `positions_live` 物理隔离 | 主路径 005 | `003_pg_views.sql` 运行时断言两表存在 |
| `signals.data_gate` / `risk_events.action` 四态枚举 | 主路径 005 | 未改动 |
| 19 行数据源 seed（9 交易所 + 10 辅助源；17 `UNVERIFIED` + 2 `UNSUPPORTED`；全部 `enabled=false`） | 001 逐行复制自主路径 003 | DDL 静态核对 |
| 质量态 10 个可入库枚举 + 第 11 态 `UNVERIFIED` 仅内存 / 源级 | 001 的 `CHECK` | DDL 静态核对 |
| `v_equity_curve` 定义与 `METRICS.md` 指标口径 | 003 逐字复制自主路径 008 | DDL 静态核对 |
| 预算 / 限流 / 审计表 `budget_ledger` / `budget_reservations` / `rate_limit_counters` / `api_usage` / `audit_logs` | 主路径 007 | 未改动 |

`003_pg_views.sql` 末尾的 `DO $$ ... $$` 会校验快照 trigger、幂等键、
分表存在性，以及 `candles_1h/1d` 确为普通表（`relkind='r'`）而非物化视图，
防止两条路径混跑后得到「看似成功」的错配库。

**严禁把 `orders` 改成分区表**：PG 分区表的唯一约束必须包含分区键，会破坏
`client_order_id` 的全局唯一性，导致 OMS 幂等重放失效。

---

## 6. 定时任务与调度顺序（目标电脑部署，本目录不自动执行）

| 频率 | 调用 | 作用 |
| --- | --- | --- |
| 每小时 | `SELECT * FROM fn_refresh_all_candles();` | 刷新 1h / 1d 物化表（默认回看 6h / 2 天） |
| 每月 | `SELECT * FROM fn_ensure_all_partitions(2);` | 预建未来月分区（已含在 `fn_run_retention()` 首步） |
| 每月 | `SELECT * FROM fn_run_retention();` | 统一执行归档门禁 + 过期分区 DROP + 普通表分批 DELETE |

**硬约束：先刷新聚合，再执行保留。** `candles` 原始分区 90 天后会被
`fn_drop_expired_partitions()` 删除，而 1h/1d 分别保留 730 / 3650 天；
1m 分区一旦删除，该区间只能依赖已 upsert 的历史行，无法重算。
建议顺序：

1. `fn_refresh_all_candles()`，并核查 `source_count` / `refreshed_at` 覆盖待删除月份；
2. 导出原始 1m 分区为 Parquet，写入 `parquet_archive_log` 且 `status='DONE'`；
3. `fn_run_retention()`。

步骤 2 未完成时 `fn_drop_expired_partitions()` / `fn_prune_plain_rows()` 会
`SKIP` 并 `RAISE WARNING`，**绝不误删**。真实 Parquet 导出脚本由目标电脑
实现（Python / pg → Parquet），本目录只提供登记表与门禁，不伪造归档完成。

主路径 008 的连续聚合保留 2 年 / 10 年，`v_equity_curve` 依赖
`account_balances` 日终快照（普通业务表，不参与任何时序专用语句）；
降级路径按同一数值登记 `candles_1d` 3650 天，日频长窗口指标不受影响。
（对应 data-analyst 在 `CONFIGURATION.md §9.3` / `TROUBLESHOOTING.md §7`
登记的「许可未复核 / 降级未实跑」，实跑后需同步更新这两处为「已验证」并补复现命令。）

---

## 7. 回滚策略

**先备份，再回滚**；生产/实盘数据一律先 `pg_dump` 并保留 `backups\<时间戳>`。
逆序执行，依赖顺序不可颠倒：

```sql
-- 009：先移除策略再关闭 RLS（与主路径 README §3 相同）
-- 008 替代物 / 降级 003：
DROP VIEW IF EXISTS v_equity_curve;
DROP TABLE IF EXISTS candles_1d CASCADE;
DROP TABLE IF EXISTS candles_1h CASCADE;
DROP FUNCTION IF EXISTS fn_refresh_all_candles(integer, integer) CASCADE;
DROP FUNCTION IF EXISTS fn_refresh_candles_1d(timestamptz, timestamptz) CASCADE;
DROP FUNCTION IF EXISTS fn_refresh_candles_1h(timestamptz, timestamptz) CASCADE;

-- 降级 002：
DROP FUNCTION IF EXISTS fn_run_retention() CASCADE;
DROP FUNCTION IF EXISTS fn_prune_plain_rows(text) CASCADE;
DROP FUNCTION IF EXISTS fn_drop_expired_partitions(text) CASCADE;
DROP TABLE IF EXISTS parquet_archive_log, retention_policies CASCADE;

-- 主路径 007 → 004：按外键逆序（与主路径 README §3 相同）
-- 降级 001 的分区表：DROP TABLE 会连带删除所有分区，删除前必须已导出 Parquet
DROP TABLE IF EXISTS orderbook_snapshots, candles, market_ticks,
  fx_rates, macro_indicators, news_articles, data_quality_events,
  data_source_registry, data_snapshots CASCADE;
DROP FUNCTION IF EXISTS fn_ensure_all_partitions(integer) CASCADE;
DROP FUNCTION IF EXISTS fn_ensure_partition(text, date) CASCADE;
DROP FUNCTION IF EXISTS fn_snapshot_immutable() CASCADE;
DROP FUNCTION IF EXISTS fn_set_updated_at() CASCADE;
```

### 7.1 与主路径 `migrations/README.md` 的文档漂移（待 team-lead 处理）

主路径 `migrations/README.md` 的下列描述在 #18 落地后已**过时**，本次
按任务边界「不修改已有 001–009 主路径文件、不碰其他人的文件」未擅自改动，
请由 team-lead 决定更正或授权我修改：

| 位置 | 现文 | 应更正为 |
| --- | --- | --- |
| §4 开头 | 「降级语句以注释块内嵌在对应迁移文件中」「本任务严格限定 10 个文件，故不新增独立 SQL 文件」 | 已新增 `migrations/fallback/` 独立可执行脚本 |
| §4 末 | 「若后续需要可直接执行的独立降级脚本，请由主理人授权新增…**当前交付不包含该目录**」 | 目录已存在，含 3 个 SQL + 本 README |
| §7 第 3 项 | 「降级方案已内嵌但尚未实跑」 | 降级方案已独立可执行；仍未实跑这一点保持 |
| §2 前置条件表 | 「扩展：`timescaledb` 2.x、`pgcrypto`」 | 降级路径只需 `pgcrypto` |

主路径 001/002/003/008 内的 `[PG-FALLBACK]` 注释块本身**不删除**，
保留作就地说明，但其「用法」描述应视为历史注记，实际执行以本目录为准。

---

## 8. 未验证事项（不得当作已完成）

1. **降级路径 3 个 SQL + 共用的 5 个主路径文件（004/005/006/007/009）已于
   2026-11-30 在本机便携 PostgreSQL 17.12（`127.0.0.1:5433`）完整实跑，
   `ON_ERROR_STOP=1` 零错误**（详见顶部实跑记录，含 S02/S03/S05/S07/S09 实测）；
   目标电脑仍需按正式部署复跑，并验证 Parquet 归档与每月调度。
   主路径 TimescaleDB 9 SQL 仍未实跑。
2. 声明式分区的 `PRIMARY KEY` 必须含分区键（`time`），4 张表均已满足；
   但索引继承、CHECK 传播、`to_regclass(format('%I.%I', current_schema(), ...))`
   在不同 `search_path` 下的行为**需实机确认**。
3. `fn_ensure_partition()` 边界字符串带显式 `+00` 偏移，意图是 UTC 月界对齐；
   跨时区会话下是否完全等价**需实机确认**（脚本已 `SET TIME ZONE 'UTC'`）。
4. `fn_drop_expired_partitions()` 对分区执行 `DROP TABLE` 时，若存在外键 /
   依赖视图 / 活跃连接，行为**需实机确认**。
5. `fn_refresh_candles_1h/1d` 的 `array_agg(... ORDER BY ...)` 在单窗口
   大批量 1m 数据下的内存开销、并发 upsert 锁竞争、以及窗口对齐与
   1m 分区被删除前的时序**均未实测**。
6. `source_count` 的「理想值」（1h=60 / 1d=24）只是设计参考，未做数据完整性
   告警规则；断线补数、交易所休市、多源去重都会使其偏离，需目标电脑
   结合 `data_quality_events` 定义阈值。
7. Parquet 归档脚本、`pg_cron` / Windows 任务计划调度、24h 心跳与
   `audit_logs` 写入均由目标电脑实现，云端未验证。
8. **Timescale License 法务结论未出**；是否真正需要降级取决于 legal-advisor。
9. 主路径 `migrations/README.md §4 / §7` 的过时描述待 team-lead 更正（§7.1）。
10. RLS 策略角色名（`ADMIN/OPERATOR/TRADER/RESEARCHER`）仍需与
    `backend/app/security/rbac.py` 最终定义对齐后再启用；`roles` 只建不预置行。
11. 容量、磁盘占用、刷新耗时、DROP 分区耗时均为设计估算，非实测数值。

---

## 9. 与第 19 节交付物的对应关系

| 文档 | 对应内容 |
| --- | --- |
| `docs/DATABASE_SCHEMA.md §5.1` | 原生 PG `RANGE(time)` 分区 + 保留策略 + Parquet 归档 |
| `docs/DATA_CENTER.md §1.1` | 降级后接口与业务表 DDL 不变 |
| `docs/ARCHITECTURE.md` 数据契约段 | 时序对象清单：4 张 hypertable、2 个连续聚合 |
| `docs/CONFIGURATION.md §4.2 / §9.3` | `TIMESCALE_ENABLED` 开关、许可未复核登记 |
| `docs/TROUBLESHOOTING.md §7` | 「降级路径未实跑」未验证项 |
| `docs/METRICS.md` | `v_equity_curve` 日频权益曲线（两条路径逐字一致） |
| `migrations/README.md §5` | `backend/app/data/` 与迁移的契约对应表 |

本目录**不含**：真实密钥、真实账户资料、模型文件、编造的 URL、编造的
行情数据、AI 投票结果、成交记录、「已连接 / 已验证」状态。数据源在
`001_pg_partition.sql` 中全部 `status=UNVERIFIED / UNSUPPORTED`、
`enabled=false`，需目标电脑完成地区探针与验证后才可启用。
