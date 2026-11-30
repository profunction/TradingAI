-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 008
-- 文件：008_views.sql
-- 职责：视图与连续聚合（DATABASE_SCHEMA.md §3.3 v_equity_curve / §5.2）
--   v_equity_curve、candles_1h、candles_1d + 刷新 / 保留策略
-- 依赖：002_core_market.sql（candles）、005_trading.sql（account_balances）
-- 状态：仅为可执行规格，尚未执行。
-- 编码：UTF-8
-- =============================================================================

-- 日频权益视图：供 METRICS.md 计算 Max DD / Sharpe（唯一权威来源）
CREATE OR REPLACE VIEW v_equity_curve AS
SELECT time::date AS day, account_type, account_id,
       equity - ai_cost_cum AS equity,            -- all-in 权益
       net_deposit
FROM account_balances;

-- -----------------------------------------------------------------------------
-- §5.2 连续聚合：1 小时 / 1 天降采样，避免长周期查询扫原始 chunk
-- -----------------------------------------------------------------------------
CREATE MATERIALIZED VIEW candles_1h
WITH (timescaledb.continuous) AS
SELECT time_bucket('1 hour', time) AS bucket,
       exchange, symbol,
       first(open, time) AS open,
       max(high) AS high,
       min(low) AS low,
       last(close, time) AS close,
       sum(volume) AS volume
FROM candles
WHERE timeframe = '1m'
GROUP BY bucket, exchange, symbol
WITH NO DATA;
-- 若部署环境缺少 first/last 聚合，改用 (array_agg(open ORDER BY time))[1]
-- 与 (array_agg(close ORDER BY time DESC))[1]。

SELECT add_continuous_aggregate_policy('candles_1h',
  start_offset => interval '3 days', end_offset => interval '1 hour',
  schedule_interval => interval '1 hour');

CREATE MATERIALIZED VIEW candles_1d
WITH (timescaledb.continuous) AS
SELECT time_bucket('1 day', time) AS bucket,
       exchange, symbol,
       first(open, time) AS open, max(high) AS high,
       min(low) AS low, last(close, time) AS close, sum(volume) AS volume
FROM candles_1h
GROUP BY bucket, exchange, symbol
WITH NO DATA;

SELECT add_continuous_aggregate_policy('candles_1d',
  start_offset => interval '30 days', end_offset => interval '1 hour',
  schedule_interval => interval '6 hours');

-- 原始 1m chunk 被 retention 删除后，对应区间的连续聚合不可再刷新。
-- 归档脚本必须在删除前导出原始 Parquet 到冷存，并记录 audit_logs。
SELECT add_retention_policy('candles_1h', interval '730 days');   -- 2 年
SELECT add_retention_policy('candles_1d', interval '3650 days');  -- 10 年

-- =============================================================================
-- [PG-FALLBACK] Timescale License 不可用时的替代方案（位置见 README.md）
-- 用法：注释掉上面全部 CREATE MATERIALIZED VIEW ... timescaledb.continuous
--       与 add_continuous_aggregate_policy / add_retention_policy 调用，改为：
--
--   CREATE TABLE candles_1h (
--     bucket timestamptz NOT NULL, exchange text NOT NULL, symbol text NOT NULL,
--     open numeric(20,8) NOT NULL, high numeric(20,8) NOT NULL,
--     low numeric(20,8) NOT NULL, close numeric(20,8) NOT NULL,
--     volume numeric(24,8) NOT NULL,
--     PRIMARY KEY (bucket, exchange, symbol)
--   );
--   -- 由 pg_cron 或 Windows 任务计划定时执行（幂等 upsert）：
--   -- INSERT INTO candles_1h (...)
--   -- SELECT time_bucket('1 hour', time), exchange, symbol, ...
--   -- FROM candles WHERE timeframe='1m' AND is_closed GROUP BY 1,2,3
--   -- ON CONFLICT (bucket, exchange, symbol) DO UPDATE SET ...;
--   -- candles_1d 同理从 candles_1h 聚合。
--   -- 保留策略改为按 bucket 范围 DELETE 旧行（先归档 Parquet）。
--
--   v_equity_curve 是普通视图，两种方案下均保持不变。
--   业务表 DDL、快照 / 幂等 / 资金隔离约束与 METRICS.md 口径完全不变。
-- =============================================================================
