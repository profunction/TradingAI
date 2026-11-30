-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 002
-- 文件：002_core_market.sql
-- 职责：核心行情层（DATABASE_SCHEMA.md §3.1 / §5.1 / §5.2）
--   data_snapshots（不可变快照）、market_ticks、candles、orderbook_snapshots
--   + hypertable + 压缩策略 + 保留策略
-- 依赖：001_extensions.sql（fn_set_updated_at / fn_snapshot_immutable / timescaledb）
-- 状态：仅为可执行规格，尚未执行；数据源默认全部 UNVERIFIED。
-- 编码：UTF-8
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 不可变数据快照（非 hypertable；FROZEN 时才落库，OPEN 态留在应用层 / Redis）
-- SNP-{yyyyMMddTHHmmssSSSZ}-{FREE|HYBRID|SYSTEM}-{SEQ:04d}
-- -----------------------------------------------------------------------------
CREATE TABLE data_snapshots (
  id              text PRIMARY KEY,
  session_mode    text NOT NULL CHECK (session_mode IN ('FREE','HYBRID','SYSTEM')),
  status          text NOT NULL DEFAULT 'OPEN'
                  CHECK (status IN ('OPEN','FROZEN','EXPIRED','INVALID')),
  as_of_ts        timestamptz NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  frozen_at       timestamptz,
  expires_at      timestamptz,
  payload         jsonb NOT NULL DEFAULT '{}'::jsonb,
  payload_digest  text NOT NULL,
  clock_offset_ms integer NOT NULL DEFAULT 0,
  source_ids      text[] NOT NULL DEFAULT '{}',
  meta            jsonb NOT NULL DEFAULT '{}'::jsonb,
  CONSTRAINT ck_frozen_has_ts CHECK (status <> 'FROZEN' OR frozen_at IS NOT NULL)
);
CREATE UNIQUE INDEX uq_snapshot_digest ON data_snapshots(payload_digest);
CREATE INDEX ix_snapshot_status_exp ON data_snapshots(status, expires_at DESC);
CREATE TRIGGER trg_snapshot_immutable BEFORE UPDATE ON data_snapshots
  FOR EACH ROW EXECUTE FUNCTION fn_snapshot_immutable();

-- -----------------------------------------------------------------------------
-- 实时 tick（hypertable，1 天 chunk）
-- 8 个强制字段见 DATA_CENTER.md §3.1；quality_status 的 10 态与
-- backend/app/data/quality.py 的 DB_QUALITY_STATUSES 一一对应。
-- 第 11 态 UNVERIFIED 只存在于内存 / 源级，禁止直接入库。
-- -----------------------------------------------------------------------------
CREATE TABLE market_ticks (
  time                    timestamptz NOT NULL,
  timestamp_us            bigint NOT NULL,
  source_id               text NOT NULL,
  exchange                text NOT NULL,
  symbol                  text NOT NULL,
  channel                 text NOT NULL DEFAULT 'tick',
  price                   numeric(20,8) NOT NULL CHECK (price > 0),
  bid                     numeric(20,8),
  ask                     numeric(20,8),
  volume_24h              numeric(24,8) CHECK (volume_24h >= 0),
  sequence                bigint,
  received_time           timestamptz NOT NULL,
  data_age_at_ingest_ms   integer NOT NULL,
  quality_status          text NOT NULL
                          CHECK (quality_status IN ('OK','SYNTHETIC','SINGLE_SOURCE','STALE',
                                                    'SUSPECT','OUTLIER','DIVERGENT','MISSING',
                                                    'MALFORMED','UNAVAILABLE')),
  quality_flags           text[] NOT NULL DEFAULT '{}',
  quality_score           numeric(4,3) CHECK (quality_score BETWEEN 0 AND 1),
  is_synthetic            boolean NOT NULL DEFAULT false,
  snapshot_id             text,
  dedup_key               text NOT NULL,
  payload_digest          text NOT NULL,
  PRIMARY KEY (time, dedup_key)
);
SELECT create_hypertable('market_ticks','time',
  chunk_time_interval => interval '1 day', if_not_exists => TRUE);
CREATE INDEX ix_ticks_sym_time ON market_ticks(exchange, symbol, time DESC);
CREATE INDEX ix_ticks_snapshot ON market_ticks(snapshot_id) WHERE snapshot_id IS NOT NULL;
CREATE INDEX ix_ticks_quality ON market_ticks(quality_status, time DESC)
  WHERE quality_status <> 'OK';

-- K 线（hypertable；指标只用 is_closed=true 的收盘 K 线，禁止 repaint）
CREATE TABLE candles (
  time             timestamptz NOT NULL,
  timestamp_us     bigint NOT NULL,
  exchange         text NOT NULL,
  symbol           text NOT NULL,
  timeframe        text NOT NULL CHECK (timeframe IN ('1m','5m','15m','1h','4h','1d')),
  open             numeric(20,8) NOT NULL CHECK (open > 0),
  high             numeric(20,8) NOT NULL,
  low              numeric(20,8) NOT NULL,
  close            numeric(20,8) NOT NULL CHECK (close > 0),
  volume           numeric(24,8) NOT NULL CHECK (volume >= 0),
  is_closed        boolean NOT NULL DEFAULT true,
  source_id        text NOT NULL,
  received_time    timestamptz NOT NULL,
  data_age_at_ingest_ms integer NOT NULL,
  quality_status   text NOT NULL,
  quality_flags    text[] NOT NULL DEFAULT '{}',
  snapshot_id      text,
  dedup_key        text NOT NULL,
  PRIMARY KEY (time, exchange, symbol, timeframe, dedup_key),
  CONSTRAINT ck_ohlc CHECK (high >= GREATEST(open, close, low)
                            AND low <= LEAST(open, close, high))
);
SELECT create_hypertable('candles','time',
  chunk_time_interval => interval '1 day', if_not_exists => TRUE);
CREATE INDEX ix_candles_lookup ON candles(exchange, symbol, timeframe, time DESC)
  WHERE is_closed;
CREATE INDEX ix_candles_snapshot ON candles(snapshot_id) WHERE snapshot_id IS NOT NULL;

-- 盘口快照（hypertable；低频场景可降级为普通表）
CREATE TABLE orderbook_snapshots (
  time             timestamptz NOT NULL,
  exchange         text NOT NULL,
  symbol           text NOT NULL,
  source_id        text NOT NULL,
  bids             jsonb NOT NULL,            -- [[price,size], ...] 升序
  asks             jsonb NOT NULL,            -- [[price,size], ...] 升序
  best_bid         numeric(20,8),
  best_ask         numeric(20,8),
  spread           numeric(20,8),
  mid_price        numeric(20,8),
  bid_depth        numeric(24,8),
  ask_depth        numeric(24,8),
  checksum         text NOT NULL,
  received_time    timestamptz NOT NULL,
  quality_status   text NOT NULL,
  quality_flags    text[] NOT NULL DEFAULT '{}',
  snapshot_id      text,
  dedup_key        text NOT NULL,
  PRIMARY KEY (time, dedup_key),
  CONSTRAINT ck_book CHECK (best_bid IS NULL OR best_ask IS NULL OR best_bid <= best_ask)
);
SELECT create_hypertable('orderbook_snapshots','time',
  chunk_time_interval => interval '1 day', if_not_exists => TRUE);
CREATE INDEX ix_book_lookup ON orderbook_snapshots(exchange, symbol, time DESC);
CREATE INDEX ix_book_snapshot ON orderbook_snapshots(snapshot_id)
  WHERE snapshot_id IS NOT NULL;

-- -----------------------------------------------------------------------------
-- §5.1 压缩（高基数 segmentby 提升查询裁剪效率）
-- -----------------------------------------------------------------------------
ALTER TABLE market_ticks SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'exchange,symbol',
  timescaledb.compress_orderby = 'time DESC'
);
SELECT add_compression_policy('market_ticks', interval '7 days');

ALTER TABLE candles SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'exchange,symbol,timeframe',
  timescaledb.compress_orderby = 'time DESC'
);
SELECT add_compression_policy('candles', interval '30 days');

ALTER TABLE orderbook_snapshots SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'exchange,symbol',
  timescaledb.compress_orderby = 'time DESC'
);
SELECT add_compression_policy('orderbook_snapshots', interval '1 day');

-- -----------------------------------------------------------------------------
-- §5.1 保留：先归档 Parquet 再删除原始 chunk（归档脚本由目标电脑实现）
-- 原始 1m chunk 删除后，对应区间的连续聚合不可再刷新。
-- -----------------------------------------------------------------------------
SELECT add_retention_policy('market_ticks', interval '365 days');
SELECT add_retention_policy('candles', interval '90 days');
SELECT add_retention_policy('orderbook_snapshots', interval '30 days');

-- =============================================================================
-- [PG-FALLBACK] Timescale License 不可用时的原生 PostgreSQL 替代方案
-- 位置说明见 migrations/README.md「TimescaleDB 降级」章节。
-- 用法：把上面 4 个 SELECT create_hypertable(...) 全部注释掉，改为在建表语句的
--       表定义末尾追加 PARTITION BY RANGE (time)，例如：
--
--   CREATE TABLE market_ticks ( ... ) PARTITION BY RANGE (time);
--   CREATE TABLE market_ticks_2026_11 PARTITION OF market_ticks
--     FOR VALUES FROM ('2026-11-01') TO ('2026-12-01');
--   -- 由 pg_partman 或 Windows 任务计划按月创建分区、DROP 旧分区实现保留策略。
--
--   同时注释掉本文件全部 ALTER TABLE ... timescaledb.compress 与
--   add_compression_policy / add_retention_policy 调用。
--   业务表 DDL、主键（须含 time）、幂等 dedup_key、CHECK 约束完全不变。
-- =============================================================================
