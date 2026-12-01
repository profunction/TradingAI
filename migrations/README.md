# Nightbrew AI Trading Terminal — 数据库迁移说明

> 版本：v1.0（Phase 1 实现） | 作者：tech-engineer（程远）
> 依据：`docs/DATABASE_SCHEMA.md`（可执行 DDL 规格）、`docs/DATA_CENTER.md`

**状态声明**：001–009 仍只是可执行 SQL 规格，**尚未在任何 PostgreSQL 实例上执行**
（依赖 TimescaleDB；本机 5432 系统 PG 17.11 只装了 `pgcrypto`）。P2 阶段新增的
`010_api_usage_error_code.sql` 与 `011_p2_research_archive.sql` 已在本机 5432 的
`nightbrew` 库实跑：`011` 是幂等、无 TimescaleDB 依赖的**研究层最小 schema**，仅供
Free Mode 会话审计归档，**不代表完整数据库 / 数据中心已建立**。数据源全部默认
`status=UNVERIFIED / enabled=false`，本文件不构成「数据源已连通」的证据。

---

## 1. 前置条件（目标电脑）

| 项 | 要求 |
| --- | --- |
| PostgreSQL | 16+ |
| 扩展 | `timescaledb` 2.x、`pgcrypto`；`pg_cron` 可选（归档 / 保留定时任务） |
| 数据库 | 空库、UTF-8 编码、应用连接使用受限角色 `nb_app`（非 owner） |
| 客户端 | `psql`，建议全程 `-v ON_ERROR_STOP=1` |
| 备份 | 执行前先 `pg_dump`（`update.bat` 已强制备份，失败即中止） |

TimescaleDB 为双许可（`tsl/` 外 Apache-2.0、`tsl/` 内 Timescale License，非 OSI）。
自用一般不触发对外提供服务的限制，但**须 legal-advisor 复核**；若判定不可用，
按 §4 降级为原生 PostgreSQL 分区。

Redis 侧与数据中心热缓存统一锁定 `redis:7.2-alpine`（BSD-3-Clause），
**禁止升 8.x**（RSALv2/SSPLv1/AGPLv3），长期可迁 Valkey。

---

## 2. 执行顺序（严格按编号，不可乱序）

| 序号 | 文件 | 职责 | 前置依赖 |
| --- | --- | --- | --- |
| 001 | `001_extensions.sql` | 扩展 + `fn_set_updated_at` / `fn_snapshot_immutable` | 无 |
| 002 | `002_core_market.sql` | `data_snapshots`、`market_ticks`、`candles`、`orderbook_snapshots` + hypertable + 压缩 + 保留 | 001 |
| 003 | `003_sources_quality.sql` | `data_source_registry`（19 行 seed 全未验证）、`data_quality_events`、`fx_rates`、`news_articles`、`macro_indicators` | 001 |
| 004 | `004_research.sql` | `agents` / `research_sessions` / `agent_analysis` / `debate_messages` / `votes` / `evidence_packages` | 002 |
| 005 | `005_trading.sql` | `strategies` / `signals` / `orders` / `positions_demo` / `positions_live` / `account_balances` / `risk_events` | 002、004 |
| 006 | `006_backtest.sql` | `backtest_runs` / `backtest_trades` | 005 |
| 007 | `007_budget_audit.sql` | `model_rate_cards`（**无预置价格**）/ `api_usage` / `budget_ledger` / `budget_reservations` / `audit_logs` / `users` / `roles` / `user_roles` / `rate_limit_counters` | 004 |
| 008 | `008_views.sql` | `v_equity_curve`、`candles_1h` / `candles_1d` 连续聚合 + 刷新 / 保留策略 | 002、005 |
| 009 | `009_rls.sql` | RLS 策略与最小权限说明 | 005 |
| 010 | `010_api_usage_error_code.sql` | `api_usage.error_code` 稳定错误码（`NO_CREDIT` 等） | 007 |
| 011 | `011_p2_research_archive.sql` | **P2**：研究层最小可运行 schema + 保真扩展列；幂等、无 TimescaleDB 依赖，可独立执行 | 002、004（表已存在时只补列/索引） |

> `011` 与 001–009 不同：**全部语句带 `IF NOT EXISTS` 守卫，可重复执行**；
> 它不含 hypertable / 连续聚合，因此在未装 TimescaleDB 的实例上也能跑。
> 目标电脑若已按 001–009 建好表，`011` 只会 `ADD COLUMN IF NOT EXISTS` 补上
> `approval_version` / `proposal_hash` / `original_decision` / `source_status` 等保真列。
> 迁移命令：`python scripts/migrate_sessions_to_pg.py`（自动执行 `011` 并做 JSON↔PG 对账）。

执行示例（Windows Git Bash / PowerShell 同理）：

```bash
for f in migrations/0*.sql; do
  psql -v ON_ERROR_STOP=1 -d nightbrew -f "$f" || exit 1
done
```

> 这些脚本**面向空库一次性执行**：`CREATE TABLE` / `CREATE MATERIALIZED VIEW` /
> `CREATE POLICY` 等不是幂等 DDL。重跑请先按 §3 完整回滚或重建空库。

---

## 3. 回滚策略

**先备份，再回滚**；生产/实盘数据一律先 `pg_dump` 并保留 `backups\<时间戳>`。
回滚必须**逆序**执行，且有外键 / 连续聚合依赖，顺序不可颠倒：

```sql
-- 009：先移除策略再关闭 RLS
DROP POLICY IF EXISTS p_orders_app ON orders;
DROP POLICY IF EXISTS p_positions_live_app ON positions_live;
DROP POLICY IF EXISTS p_positions_demo_app ON positions_demo;
ALTER TABLE orders DISABLE ROW LEVEL SECURITY;
ALTER TABLE positions_live DISABLE ROW LEVEL SECURITY;
ALTER TABLE positions_demo DISABLE ROW LEVEL SECURITY;

-- 008：先删 1d 再删 1h（candles_1d 依赖 candles_1h），最后删普通视图
DROP MATERIALIZED VIEW IF EXISTS candles_1d CASCADE;
DROP MATERIALIZED VIEW IF EXISTS candles_1h CASCADE;
DROP VIEW IF EXISTS v_equity_curve;

-- 007 → 003：按外键逆序 DROP TABLE ... CASCADE
-- 007: rate_limit_counters, user_roles, roles, users, audit_logs,
--      budget_reservations, budget_ledger, api_usage, model_rate_cards
-- 006: backtest_trades, backtest_runs
-- 005: risk_events, account_balances, positions_live, positions_demo,
--      orders, signals, strategies
-- 004: evidence_packages, votes, debate_messages, agent_analysis,
--      research_sessions, agents
-- 003: macro_indicators, news_articles, fx_rates, data_quality_events,
--      data_source_registry
-- 002: orderbook_snapshots, candles, market_ticks, data_snapshots
DROP TABLE IF EXISTS rate_limit_counters, user_roles, roles, users, audit_logs,
  budget_reservations, budget_ledger, api_usage, model_rate_cards CASCADE;
DROP TABLE IF EXISTS backtest_trades, backtest_runs CASCADE;
DROP TABLE IF EXISTS risk_events, account_balances, positions_live,
  positions_demo, orders, signals, strategies CASCADE;
DROP TABLE IF EXISTS evidence_packages, votes, debate_messages,
  agent_analysis, research_sessions, agents CASCADE;
DROP TABLE IF EXISTS macro_indicators, news_articles, fx_rates,
  data_quality_events, data_source_registry CASCADE;
DROP TABLE IF EXISTS orderbook_snapshots, candles, market_ticks,
  data_snapshots CASCADE;

-- 001：函数可删；扩展通常保留，避免影响同库其他 schema
DROP FUNCTION IF EXISTS fn_snapshot_immutable() CASCADE;
DROP FUNCTION IF EXISTS fn_set_updated_at() CASCADE;
```

注意：TimescaleDB hypertable `DROP TABLE` 会连带删除 chunk；**删除前必须已导出
Parquet 冷存并写 `audit_logs`**，否则原始 1m 数据不可恢复、连续聚合也无法再刷新。

---

## 4. TimescaleDB 降级（原生 PostgreSQL 分区）

若 legal-advisor 判定 Timescale License 不可用，按 `DATABASE_SCHEMA.md §5.1`
降级。**替代 DDL 的位置**（本任务严格限定 10 个文件，故不新增独立 SQL 文件，
降级语句以注释块内嵌在对应迁移文件中）：

| 位置 | 文件内标记 | 内容 |
| --- | --- | --- |
| `001_extensions.sql` | `[PG-FALLBACK]` | 跳过 `CREATE EXTENSION timescaledb`，保留 `pgcrypto` 与两个函数 |
| `002_core_market.sql` | `[PG-FALLBACK]` | 4 个 `create_hypertable` 改为 `PARTITION BY RANGE (time)` 声明式分区 + 按月分区维护；注释掉 compression / retention 调用，改用 `DROP PARTITION` |
| `003_sources_quality.sql` | `[PG-FALLBACK]` | `fx_rates` 同样改为 RANGE 分区 |
| `008_views.sql` | `[PG-FALLBACK]` | `candles_1h` / `candles_1d` 改为普通物化表 + 定时 `INSERT ... ON CONFLICT` 刷新；`v_equity_curve` 保持不变 |

> **可直接执行的独立降级脚本已提供**：`migrations/fallback/` 目录
> （`001_pg_partition.sql` / `002_pg_retention.sql` / `003_pg_views.sql` / `README.md`）。
> 当 Timescale License 未通过法务复核、或目标电脑无法安装 TimescaleDB 时，
> 用该目录替代主路径 001–009，**两条路径互斥，禁止同时执行**。
> 功能差异与执行顺序见 `migrations/fallback/README.md`。
> 上面的 `[PG-FALLBACK]` 注释块仅作主路径内的就地修改提示，不是独立脚本。

降级后**业务表 DDL、快照不可变、幂等 `client_order_id`、Demo/Live 资金隔离约束
与 `docs/METRICS.md` 指标口径完全不变**，仅替换时序专用语句。

---

## 5. 与 Python 实现的契约对应

| `backend/app/data/` | 对应迁移 / 表 | 一致性要点 |
| --- | --- | --- |
| `quality.py` | 002 `market_ticks.quality_status` CHECK | 10 个可入库质量态一一对应；第 11 态 `UNVERIFIED` 为源级 / 内存默认态，**禁止入库**，入库前显式映射为 `UNAVAILABLE` |
| `snapshot.py` | 002 `data_snapshots` + 001 `fn_snapshot_immutable` | `SNP-{yyyyMMddTHHmmssSSSZ}-{FREE\|HYBRID\|SYSTEM}-{SEQ:04d}`、`OPEN→FROZEN→EXPIRED/INVALID`、SHA256 `payload_digest`、180 天保留 |
| `gate.py` | 005 `signals.data_gate` / `risk_events.action` | `ALLOW/WAIT/BLOCK/CANCEL` 四态；保护性动作例外；AI 不可覆盖 |
| `registry.py` | 003 `data_source_registry` seed | 19 个源（9 交易所 + 10 辅助源）一一对应；17 `UNVERIFIED` + 2 `UNSUPPORTED`（HATA / MX_GLOBAL）；全部 `enabled=false` |
| `adapters.py` | 003 源状态 | ccxt 延迟 import、只存环境变量名、断线重连状态机 |
| `engine.py` | 004 `evidence_packages`、007 `api_usage` / `rate_limit_counters` | 19 个只读函数、统一信封、默认 ≤8KB / 硬上限 32KB、`<untrusted_data>` 隔离；**不含任何下单 / 撤单 / 转账函数** |

`007_budget_audit.sql` 中的 `budget_reservations` 与 `rate_limit_counters` 是本任务
清单要求的工程补充表（`DATABASE_SCHEMA.md` 未列出）：前者配合 `budget_ledger`
行锁 + `version` 记录逐笔预预留，后者持久化 `DATA_CENTER.md §7.4` 的限流计数。

`roles` 表只建不预置行：应用层 RBAC 权威定义见 `backend/app/security/rbac.py`，
避免双重来源冲突。

---

## 6. 验收测试映射（`DATABASE_SCHEMA.md §6`）

> **2026-11-30 本机实测记录（便携 PostgreSQL 17.12 @5433，降级路径，用户授权）**：
> S01（降级路径变体：8 文件按序 `ON_ERROR_STOP=1` 零错误，54 表/138 索引/3 策略/19 源）、
> S02、S03、S05、S07、S09 实测全部按预期被数据库拒绝；S04 UNIQUE 约束经表结构确认
> （`agent_analysis` UNIQUE(session_id, agent_id, stage, round)）；S08 两表物理隔离实证；
> S10 保留策略未测。主路径 TimescaleDB 实跑与 Timescale License 法务复核仍需目标电脑。

| # | 测试 | 期望 | 当前可验证性 |
| --- | --- | --- | --- |
| S01 | 全量迁移在空库执行 | 无错误，所有表 / 索引存在 | 需目标电脑实跑（本机禁止连 DB） |
| S02 | 向 `data_snapshots.payload` 发 UPDATE | trigger 抛 `snapshot payload/digest is immutable` | DDL 静态核对 ✓，实跑待目标电脑 |
| S03 | 重复 `client_order_id` 下单 | UNIQUE 拒绝 | DDL 静态核对 ✓ |
| S04 | 两 Agent 同 session/stage/round 重复分析 | UNIQUE 拒绝 | DDL 静态核对 ✓ |
| S05 | `status='VERIFIED'` 但无 `verified_at/evidence_url` | CHECK 拒绝 | DDL 静态核对 ✓ |
| S06 | 同一 session 引用两个 snapshot_id | 应用层校验拒绝 | `snapshot.py` 单测覆盖 ✓ |
| S07 | 插入非法 OHLC（high < close） | CHECK 拒绝 | DDL 静态核对 ✓ |
| S08 | `positions_demo` / `positions_live` 交叉查询 | 物理隔离 | DDL 静态核对 ✓ |
| S09 | 对 `audit_logs` UPDATE | 权限拒绝 | `REVOKE` 静态核对 ✓ |
| S10 | 保留策略后查 400 天前 tick | 返回空 + `audit_logs` 归档记录 | 需目标电脑实跑 |

Python 侧验收（`DATA_CENTER.md §8` T01–T10）由 `backend/app/data/` 的纯标准库
单测覆盖，见本任务交付的 `unittest` 验证结果。

---

## 7. 未验证事项（不得当作已完成）

1. **主路径 9 个 SQL 未在任何 TimescaleDB 实例执行**；降级路径（§4）已于
   2026-11-30 在本机便携 PostgreSQL 17.12 完整实跑零错误（见 §6 实测记录），
   主路径仍需目标电脑验收。
2. TimescaleDB 2.x 具体小版本、`first/last` 聚合、层级连续聚合
   （`candles_1d` 基于 `candles_1h`）兼容性需实机确认。
3. Timescale License 法务结论未出；降级方案已内嵌但尚未实跑。
4. RLS 策略里的角色名（`ADMIN/OPERATOR/TRADER/RESEARCHER`）需与
   `backend/app/security/rbac.py` 最终定义对齐后再启用细粒度策略。
5. `roles` 未预置行，需部署脚本按应用层权威定义初始化。
6. 数据源地区探针、`nc.cli probe` / `verify-region`、24h 心跳、Parquet 归档
   脚本与 `pg_cron` / Windows 任务计划均在目标电脑实现，云端不代跑。
7. `budget_reservations` / `rate_limit_counters` 的落库写入逻辑由
   Budget Controller 与 Function Calling 层在后续 Phase 接入。
8. 归档 / 保留 / 压缩策略的容量与性能数值均为设计估算，非实测。
