-- =============================================================================
-- Nightbrew AI Trading Terminal — TimescaleDB 降级路径 003
-- 文件：migrations/fallback/003_pg_views.sql
-- 职责：用「普通物化表 + 窗口化幂等 upsert」替代主路径 008_views.sql 的
--       timescaledb.continuous 连续聚合 candles_1h / candles_1d；
--       v_equity_curve 是普通视图，与主路径 008 逐字一致，两条路径共享。
-- 依赖：fallback/001_pg_partition.sql（candles 分区表）、
--       fallback/002_pg_retention.sql（retention_policies / 归档门禁）、
--       主路径 005_trading.sql（account_balances）
-- 互斥：本文件**替代**主路径 008_views.sql，两者不得同时执行（同名对象冲突）。
-- 状态：仅为可执行 SQL 规格，尚未在任何 PostgreSQL 实例执行。
--       Cloud-First 约束下本机不连真实 DB、不装依赖、不伪造刷新结果。
-- 编码：UTF-8
-- =============================================================================

SET TIME ZONE 'UTC';

-- -----------------------------------------------------------------------------
-- 【关键取舍：为什么不用 MATERIALIZED VIEW + REFRESH】
--
-- 主路径 008 的连续聚合是**增量物化**：原始 1m chunk 被 90 天 retention 删除后，
-- 已物化的 candles_1h（保留 730 天）/ candles_1d（保留 3650 天）依然存在。
-- 若降级为普通 MATERIALIZED VIEW + 全量 REFRESH，REFRESH 会按视图定义从
-- candles 重新扫描；一旦 90 天前的原始 1m 分区被 DROP，历史 2 年 / 10 年的
-- 聚合行也会被一并抹掉，聚合保留期将退化为原始保留期，指标口径失效。
--
-- 因此降级路径采用「普通表存储物化结果 + 指定时间窗口的幂等 upsert」：
--   * 已写入的历史 bucket 不会被后续刷新删除；
--   * 只重算窗口内的 bucket，等价于连续聚合的增量刷新；
--   * 窗口必须由调度器按整点小时 / 整日对齐传入，保证每个 bucket 一次算全。
-- 这与主路径 008 的 [PG-FALLBACK] 注释块给定的方案一致（CREATE TABLE +
-- INSERT ... ON CONFLICT ... DO UPDATE），并与 docs/DATABASE_SCHEMA.md §5.1、
-- docs/DATA_CENTER.md §1.1「普通物化表 + 定时刷新」的契约一致。
-- -----------------------------------------------------------------------------

-- -----------------------------------------------------------------------------
-- 日频权益视图（与主路径 008 逐字一致，两条路径下完全不变）
-- METRICS.md 的 Max DD / Sharpe 唯一权威来源；依赖 account_balances 日终快照，
-- 该表是普通业务表、不参与任何 TimescaleDB 专用语句，降级不影响其口径。
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_equity_curve AS
SELECT time::date AS day, account_type, account_id,
       equity - ai_cost_cum AS equity,            -- all-in 权益
       net_deposit
FROM account_balances;

-- -----------------------------------------------------------------------------
-- 1 小时 / 1 天降采样物化表
-- 前 9 列与主路径 008 连续聚合的 SELECT 输出列名 / 类型保持一致（接口不变）；
-- 额外两列为降级路径运维审计所需，不影响任何上层查询：
--   source_count —— 参与聚合的源行数（1h 理想 60 根 1m，1d 理想 24 个 1h），
--                   便于校验刷新窗口是否完整；
--   refreshed_at —— 最后一次 upsert 时间，便于监控调度是否停摆。
-- PRIMARY KEY (bucket, exchange, symbol) 是 ON CONFLICT 幂等刷新的前提。
-- -----------------------------------------------------------------------------
CREATE TABLE candles_1h (
  bucket          timestamptz NOT NULL,
  exchange        text NOT NULL,
  symbol          text NOT NULL,
  open            numeric(20,8) NOT NULL CHECK (open > 0),
  high            numeric(20,8) NOT NULL,
  low             numeric(20,8) NOT NULL,
  close           numeric(20,8) NOT NULL CHECK (close > 0),
  volume          numeric(24,8) NOT NULL CHECK (volume >= 0),
  source_count    integer NOT NULL DEFAULT 0,
  refreshed_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (bucket, exchange, symbol),
  CONSTRAINT ck_1h_ohlc CHECK (high >= GREATEST(open, close, low)
                               AND low <= LEAST(open, close, high))
);
CREATE INDEX ix_candles_1h_lookup ON candles_1h(exchange, symbol, bucket DESC);

CREATE TABLE candles_1d (
  bucket          timestamptz NOT NULL,
  exchange        text NOT NULL,
  symbol          text NOT NULL,
  open            numeric(20,8) NOT NULL CHECK (open > 0),
  high            numeric(20,8) NOT NULL,
  low             numeric(20,8) NOT NULL,
  close           numeric(20,8) NOT NULL CHECK (close > 0),
  volume          numeric(24,8) NOT NULL CHECK (volume >= 0),
  source_count    integer NOT NULL DEFAULT 0,
  refreshed_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (bucket, exchange, symbol),
  CONSTRAINT ck_1d_ohlc CHECK (high >= GREATEST(open, close, low)
                               AND low <= LEAST(open, close, high))
);
CREATE INDEX ix_candles_1d_lookup ON candles_1d(exchange, symbol, bucket DESC);

-- -----------------------------------------------------------------------------
-- 1 小时刷新：纯 PostgreSQL 标准能力
--   time_bucket('1 hour', time)  → date_trunc('hour', c.time)
--   first(open, time)            → (array_agg(open  ORDER BY time ASC ))[1]
--   last(close, time)            → (array_agg(close ORDER BY time DESC))[1]
-- ORDER BY 追加 dedup_key 做并列时间的稳定排序，保证同一批数据重跑结果一致。
-- 只用 is_closed=true 的 1m K 线，避免 repaint（与主路径 002 指标口径一致）。
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_refresh_candles_1h(
  p_from timestamptz, p_to timestamptz
) RETURNS bigint AS $$
DECLARE
  v_n bigint;
BEGIN
  IF p_from IS NULL OR p_to IS NULL OR p_from >= p_to THEN
    RAISE EXCEPTION 'invalid refresh window: p_from=%, p_to=%', p_from, p_to;
  END IF;
  -- 窗口边界强制按整点小时对齐，避免输出半个 bucket 的不完整 OHLC。
  p_from := date_trunc('hour', p_from);
  p_to   := date_trunc('hour', p_to);
  IF p_from >= p_to THEN
    RAISE EXCEPTION 'refresh window collapses after hour alignment';
  END IF;

  INSERT INTO candles_1h
    (bucket, exchange, symbol, open, high, low, close, volume,
     source_count, refreshed_at)
  SELECT date_trunc('hour', c.time) AS bucket,
         c.exchange, c.symbol,
         (array_agg(c.open  ORDER BY c.time, c.dedup_key))[1]          AS open,
         max(c.high)                                                    AS high,
         min(c.low)                                                     AS low,
         (array_agg(c.close ORDER BY c.time DESC, c.dedup_key DESC))[1] AS close,
         sum(c.volume)                                                  AS volume,
         count(*)::integer                                              AS source_count,
         now()                                                          AS refreshed_at
    FROM candles c
   WHERE c.timeframe = '1m'
     AND c.is_closed
     AND c.time >= p_from
     AND c.time <  p_to
   GROUP BY date_trunc('hour', c.time), c.exchange, c.symbol
  ON CONFLICT (bucket, exchange, symbol) DO UPDATE
     SET open         = EXCLUDED.open,
         high         = EXCLUDED.high,
         low          = EXCLUDED.low,
         close        = EXCLUDED.close,
         volume       = EXCLUDED.volume,
         source_count = EXCLUDED.source_count,
         refreshed_at = EXCLUDED.refreshed_at;

  GET DIAGNOSTICS v_n = ROW_COUNT;
  RETURN v_n;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 1 天刷新：从 candles_1h 聚合（层级关系与主路径 008 的 candles_1d 一致）。
-- 先在 1h 表物化、再按日聚合，避免长区间直接扫原始 1m 分区。
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_refresh_candles_1d(
  p_from timestamptz, p_to timestamptz
) RETURNS bigint AS $$
DECLARE
  v_n bigint;
BEGIN
  IF p_from IS NULL OR p_to IS NULL OR p_from >= p_to THEN
    RAISE EXCEPTION 'invalid refresh window: p_from=%, p_to=%', p_from, p_to;
  END IF;
  -- 1d 窗口起点按整日对齐；终点沿用当前整点小时（当天为未完成的部分日，
  -- 下一次调度会再次 upsert 同一 bucket，幂等覆盖为最新值）。
  p_from := date_trunc('day', p_from);
  IF p_from >= p_to THEN
    RAISE EXCEPTION 'refresh window collapses after day alignment';
  END IF;

  INSERT INTO candles_1d
    (bucket, exchange, symbol, open, high, low, close, volume,
     source_count, refreshed_at)
  SELECT date_trunc('day', h.bucket) AS bucket,
         h.exchange, h.symbol,
         (array_agg(h.open  ORDER BY h.bucket))[1]          AS open,
         max(h.high)                                       AS high,
         min(h.low)                                        AS low,
         (array_agg(h.close ORDER BY h.bucket DESC))[1]     AS close,
         sum(h.volume)                                     AS volume,
         count(*)::integer                                 AS source_count,
         now()                                             AS refreshed_at
    FROM candles_1h h
   WHERE h.bucket >= p_from
     AND h.bucket <  p_to
   GROUP BY date_trunc('day', h.bucket), h.exchange, h.symbol
  ON CONFLICT (bucket, exchange, symbol) DO UPDATE
     SET open         = EXCLUDED.open,
         high         = EXCLUDED.high,
         low          = EXCLUDED.low,
         close        = EXCLUDED.close,
         volume       = EXCLUDED.volume,
         source_count = EXCLUDED.source_count,
         refreshed_at = EXCLUDED.refreshed_at;

  GET DIAGNOSTICS v_n = ROW_COUNT;
  RETURN v_n;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 统一调度入口（替代 add_continuous_aggregate_policy 的自动刷新）
-- 主路径 008：candles_1h 每 1 小时刷新（回看 3 天）、candles_1d 每 6 小时
-- 刷新（回看 30 天）。降级路径建议**每小时调用一次**，回看窗口可配置：
--   p_hours_back_1h 默认 6 —— 覆盖晚到的 1m K 线；
--   p_days_back_1d  默认 2 —— 覆盖跨日修正与 1h 补刷。
-- 由 pg_cron 或 Windows 任务计划显式部署调度；本目录**不自动执行**、
-- 不联网、不装依赖、不把「配置存在」当作「已刷新」。
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_refresh_all_candles(
  p_hours_back_1h integer DEFAULT 6,
  p_days_back_1d  integer DEFAULT 2
) RETURNS SETOF text AS $$
DECLARE
  v_to    timestamptz := date_trunc('hour', now());
  v_dfrom timestamptz;
  v_n1    bigint;
  v_n2    bigint;
BEGIN
  IF p_hours_back_1h < 1 OR p_days_back_1d < 1 THEN
    RAISE EXCEPTION 'refresh lookback must be >= 1';
  END IF;
  v_n1 := fn_refresh_candles_1h(
            v_to - make_interval(hours => p_hours_back_1h), v_to);
  v_dfrom := date_trunc('day', now()) - make_interval(days => p_days_back_1d);
  v_n2 := fn_refresh_candles_1d(v_dfrom, v_to);
  RETURN NEXT format('candles_1h: upserted %s rows', v_n1);
  RETURN NEXT format('candles_1d: upserted %s rows', v_n2);
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 【调度顺序硬约束：先刷新聚合，再执行保留】
-- 主路径 008 注释已指出「原始 1m chunk 被 retention 删除后，对应区间的连续
-- 聚合不可再刷新」。降级路径同理：candles 原始分区 90 天后会被
-- fn_drop_expired_partitions() DROP，而 candles_1h 保留 730 天、
-- candles_1d 保留 3650 天。1m 分区一旦删除，该区间的 1h/1d 只能依赖
-- 已 upsert 的历史行，无法重算。
-- 因此每月 / 每日的定时任务必须按以下顺序，且刷新失败时应中止保留：
--   1) SELECT * FROM fn_refresh_all_candles();
--   2) 确认 1h/1d 覆盖待删除月份（source_count 与 refreshed_at 核查）；
--   3) 导出原始 1m 分区为 Parquet，登记 parquet_archive_log status='DONE'；
--   4) SELECT * FROM fn_run_retention();
-- 步骤 3 未完成时 fn_drop_expired_partitions() 会 SKIP 并告警，绝不误删。
-- -----------------------------------------------------------------------------

-- -----------------------------------------------------------------------------
-- 聚合表保留策略（对应主路径 008 的两条 add_retention_policy）
-- 用 DELETE_ROWS 分批删除 + 归档门禁，而不是 DROP_PARTITION：
-- 这两张表是普通非分区表，按 bucket 范围清理即可。
-- 注意：archive_before_delete 默认 true，fn_prune_plain_rows() 会要求
-- parquet_archive_log 存在覆盖 cutoff 的 DONE 记录才执行删除；这是有意的
-- 保守行为（宁可漏删，不可丢数据），与 fallback/002 的归档门禁一致。
-- -----------------------------------------------------------------------------
INSERT INTO retention_policies
  (table_name, strategy, time_column, retention_days, batch_size, enabled, note) VALUES
 ('candles_1h','DELETE_ROWS','bucket',730,10000,true,
  '对应主路径 add_retention_policy(candles_1h, 730 days / 2 年)'),
 ('candles_1d','DELETE_ROWS','bucket',3650,10000,true,
  '对应主路径 add_retention_policy(candles_1d, 3650 days / 10 年)；满足日频权益曲线长窗口')
ON CONFLICT (table_name) DO NOTHING;

-- -----------------------------------------------------------------------------
-- 【运行时断言：两条路径未混跑，且业务契约未被降级破坏】
-- 主路径 008 把 candles_1h / candles_1d 建成 MATERIALIZED VIEW (relkind='m')；
-- 降级路径必须是普通表 (relkind='r')。同名对象天然互斥，此处显式校验，
-- 避免误把主路径 008 与降级路径同时执行后得到「看似成功」的错配库。
-- -----------------------------------------------------------------------------
DO $$
DECLARE
  v_kind  text;
  v_count integer;
BEGIN
  SELECT relkind::text INTO v_kind
    FROM pg_class WHERE oid = to_regclass('candles_1h');
  IF v_kind IS DISTINCT FROM 'r' THEN
    RAISE EXCEPTION
      'FALLBACK_GUARD: candles_1h must be a plain table, got relkind=%', v_kind;
  END IF;
  SELECT relkind::text INTO v_kind
    FROM pg_class WHERE oid = to_regclass('candles_1d');
  IF v_kind IS DISTINCT FROM 'r' THEN
    RAISE EXCEPTION
      'FALLBACK_GUARD: candles_1d must be a plain table, got relkind=%', v_kind;
  END IF;

  IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'timescaledb') THEN
    RAISE WARNING
      'timescaledb extension present; ensure primary 001/002/003/008 were NOT run';
  END IF;

  -- 业务表 DDL 两条路径完全一致：快照不可变 trigger、orders 幂等键、
  -- Demo/Live 物理分表。任一缺失都说明主路径 005 / 降级 001 未正确执行。
  IF to_regclass('data_snapshots') IS NULL
     OR to_regclass('positions_demo') IS NULL
     OR to_regclass('positions_live') IS NULL THEN
    RAISE EXCEPTION
      'FALLBACK_GUARD: core business tables missing, check execution order';
  END IF;
  SELECT count(*) INTO v_count
    FROM pg_trigger
   WHERE tgrelid = to_regclass('data_snapshots')
     AND tgname = 'trg_snapshot_immutable' AND NOT tgisinternal;
  IF v_count = 0 THEN
    RAISE EXCEPTION
      'SNAPSHOT_GUARD: trg_snapshot_immutable is missing on data_snapshots';
  END IF;
  SELECT count(*) INTO v_count
    FROM pg_constraint con
    JOIN pg_class c ON c.oid = con.conrelid
   WHERE c.relname = 'orders'
     AND con.contype IN ('u','p')
     AND pg_get_constraintdef(con.oid) LIKE '%client_order_id%';
  IF v_count = 0 THEN
    RAISE EXCEPTION
      'IDEMPOTENCY_GUARD: orders.client_order_id UNIQUE constraint is missing';
  END IF;
END $$;
