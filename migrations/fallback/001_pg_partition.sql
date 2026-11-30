-- =============================================================================
-- Nightbrew AI Trading Terminal — TimescaleDB 降级路径 001
-- 文件：migrations/fallback/001_pg_partition.sql
-- 职责：原生 PostgreSQL 声明式 RANGE 分区，替代主路径 001 / 002 / 003 中
--       所有依赖 timescaledb 扩展的对象。自包含，可直接 psql -f 执行。
-- 依赖：无（降级路径的第一个文件，必须在空库执行）
-- 互斥：本文件**替代**主路径 001_extensions.sql / 002_core_market.sql /
--       003_sources_quality.sql，三者不得与本文件同时执行（同名对象冲突）。
--       主路径 004/005/006/007/009 为纯普通表 DDL，两条路径复用同一份。
-- 状态：本文件只是可执行 SQL 规格，尚未在任何 PostgreSQL 实例执行；
--       不代表数据库已建立或数据源已连通。数据源默认全部 UNVERIFIED。
-- 编码：UTF-8
-- =============================================================================

-- 全库统一 UTC：分区边界、date_trunc、date→timestamptz 转换都依赖会话时区。
-- 主路径 TimescaleDB 的 time_bucket / chunk 边界同样以 UTC 为准，保持一致。
SET TIME ZONE 'UTC';

-- 【许可】降级路径只依赖 PostgreSQL 自带能力，不 CREATE EXTENSION timescaledb。
-- TimescaleDB 双许可中 tsl/ 内为 Timescale License（非 OSI），法务未放行时启用本路径。
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- -----------------------------------------------------------------------------
-- 公共 trigger 函数（与主路径 001_extensions.sql 逐字一致）
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_set_updated_at() RETURNS trigger AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 快照不可变：data_snapshots 只允许 INSERT 与状态字段更新。
CREATE OR REPLACE FUNCTION fn_snapshot_immutable() RETURNS trigger AS $$
BEGIN
  IF NEW.payload IS DISTINCT FROM OLD.payload
     OR NEW.payload_digest IS DISTINCT FROM OLD.payload_digest THEN
    RAISE EXCEPTION 'snapshot payload/digest is immutable';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 按月预建分区的幂等函数（替代 TimescaleDB 自动 chunk 管理）
--
-- 关键差异：原生 PG 不会自动创建分区，超出已建分区范围的 INSERT 会直接报错。
-- 因此必须由调度器（pg_cron 或 Windows 任务计划）每月调用
-- fn_ensure_all_partitions(2) 预建「上月 / 本月 / 未来 2 月」分区。
-- 宁可写入失败并告警，也不静默落到 DEFAULT 分区造成数据错位。
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_ensure_partition(
  p_table text, p_month date
) RETURNS text AS $$
DECLARE
  v_start date := date_trunc('month', p_month)::date;
  v_end   date := (date_trunc('month', p_month) + interval '1 month')::date;
  v_name  text := format('%s_%s', p_table, to_char(v_start, 'YYYY_MM'));
  v_from  text := to_char(v_start, 'YYYY-MM-DD') || ' 00:00:00+00';
  v_to    text := to_char(v_end,   'YYYY-MM-DD') || ' 00:00:00+00';
BEGIN
  IF p_table NOT IN ('market_ticks','candles','orderbook_snapshots','fx_rates') THEN
    RAISE EXCEPTION 'unsupported partition table: %', p_table;
  END IF;
  IF to_regclass(format('%I.%I', current_schema(), v_name)) IS NOT NULL THEN
    RETURN v_name || ' (exists)';
  END IF;
  -- 边界字符串带显式 +00 偏移，不受会话 TimeZone 影响，保证 UTC 月界对齐。
  EXECUTE format(
    'CREATE TABLE %I PARTITION OF %I FOR VALUES FROM (%L) TO (%L)',
    v_name, p_table, v_from, v_to
  );
  RETURN v_name || ' (created)';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fn_ensure_all_partitions(
  p_months_ahead integer DEFAULT 2
) RETURNS SETOF text AS $$
DECLARE
  v_table text;
  v_i integer;
  v_day date;
BEGIN
  FOREACH v_table IN ARRAY ARRAY[
    'market_ticks','candles','orderbook_snapshots','fx_rates'
  ] LOOP
    FOR v_i IN -1..p_months_ahead LOOP
      v_day := (date_trunc('month', now())
                + (v_i || ' months')::interval)::date;
      RETURN NEXT fn_ensure_partition(v_table, v_day);
    END LOOP;
  END LOOP;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 不可变数据快照（普通表，与主路径 002 完全一致；非分区表）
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
-- 实时 tick：字段 / CHECK / 主键与主路径 002 逐项一致，末尾改为 RANGE 分区。
-- PostgreSQL 声明式分区要求任何 PRIMARY KEY / UNIQUE 必须包含分区键 time；
-- 主路径主键 (time, dedup_key) 已含 time，因此幂等去重约束可等价保留。
-- 第 11 态 UNVERIFIED 仍只存在于内存 / 源级，禁止入库（CHECK 保持 10 态）。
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
) PARTITION BY RANGE (time);

CREATE INDEX ix_ticks_sym_time ON market_ticks(exchange, symbol, time DESC);
CREATE INDEX ix_ticks_snapshot ON market_ticks(snapshot_id) WHERE snapshot_id IS NOT NULL;
CREATE INDEX ix_ticks_quality ON market_ticks(quality_status, time DESC)
  WHERE quality_status <> 'OK';

-- K 线（主键含 time，OHLC CHECK 与主路径一致；指标只用 is_closed=true）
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
) PARTITION BY RANGE (time);

CREATE INDEX ix_candles_lookup ON candles(exchange, symbol, timeframe, time DESC)
  WHERE is_closed;
CREATE INDEX ix_candles_snapshot ON candles(snapshot_id) WHERE snapshot_id IS NOT NULL;

-- 盘口快照
CREATE TABLE orderbook_snapshots (
  time             timestamptz NOT NULL,
  exchange         text NOT NULL,
  symbol           text NOT NULL,
  source_id        text NOT NULL,
  bids             jsonb NOT NULL,
  asks             jsonb NOT NULL,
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
) PARTITION BY RANGE (time);

CREATE INDEX ix_book_lookup ON orderbook_snapshots(exchange, symbol, time DESC);
CREATE INDEX ix_book_snapshot ON orderbook_snapshots(snapshot_id)
  WHERE snapshot_id IS NOT NULL;

-- -----------------------------------------------------------------------------
-- 数据源注册表与质量层（替代主路径 003 中不含 TimescaleDB 依赖的部分）
-- 19 行 seed 全 UNVERIFIED / UNSUPPORTED + enabled=false，与主路径逐行一致。
-- -----------------------------------------------------------------------------
CREATE TABLE data_source_registry (
  source_id          text PRIMARY KEY,
  display_name       text NOT NULL,
  kind               text NOT NULL
    CHECK (kind IN ('EXCHANGE','AGGREGATOR','MACRO','NEWS','SENTIMENT','FX','ONCHAIN')),
  base_url           text,                    -- 未验证前留空，禁止编造 URL
  status             text NOT NULL DEFAULT 'UNVERIFIED'
    CHECK (status IN ('UNVERIFIED','VERIFIED','UNAVAILABLE','UNSUPPORTED',
                      'STALE_VERIFICATION')),
  enabled            boolean NOT NULL DEFAULT false,
  region_permitted   boolean,
  api_key_required   boolean NOT NULL DEFAULT false,
  symbols_supported  jsonb NOT NULL DEFAULT '[]'::jsonb,
  latency_p95_ms     integer,
  last_success_at    timestamptz,
  verified_at        timestamptz,
  verified_by        text,
  evidence_url       text,
  rate_limit_note    text,
  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_verified_requires_evidence
    CHECK (status <> 'VERIFIED'
           OR (verified_at IS NOT NULL AND verified_by IS NOT NULL
               AND evidence_url IS NOT NULL))
);
CREATE TRIGGER trg_dsr_updated BEFORE UPDATE ON data_source_registry
  FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();

INSERT INTO data_source_registry (source_id, display_name, kind, status, enabled) VALUES
 ('OKX','OKX','EXCHANGE','UNVERIFIED',false),
 ('COINBASE','Coinbase','EXCHANGE','UNVERIFIED',false),
 ('KRAKEN','Kraken','EXCHANGE','UNVERIFIED',false),
 ('BINANCE','Binance','EXCHANGE','UNVERIFIED',false),
 ('LUNO','Luno','EXCHANGE','UNVERIFIED',false),
 ('HATA','Hata','EXCHANGE','UNSUPPORTED',false),
 ('COINHAKO','Coinhako','EXCHANGE','UNVERIFIED',false),
 ('INDEPENDENT_RESERVE','Independent Reserve','EXCHANGE','UNVERIFIED',false),
 ('MX_GLOBAL','MX Global','EXCHANGE','UNSUPPORTED',false),
 ('COINGECKO','CoinGecko','AGGREGATOR','UNVERIFIED',false),
 ('DEFILLAMA','DefiLlama','ONCHAIN','UNVERIFIED',false),
 ('ALTERNATIVE_ME','Alternative.me','SENTIMENT','UNVERIFIED',false),
 ('FRED','FRED','MACRO','UNVERIFIED',false),
 ('MAS','MAS','NEWS','UNVERIFIED',false),
 ('BNM','BNM','NEWS','UNVERIFIED',false),
 ('SC_MY','Securities Commission Malaysia','NEWS','UNVERIFIED',false),
 ('FX_OFFICIAL','Official/Licensed FX','FX','UNVERIFIED',false),
 ('OFFICIAL_NEWS','Official news & announcements','NEWS','UNVERIFIED',false),
 ('ONCHAIN_METRICS','On-chain metrics','ONCHAIN','UNVERIFIED',false)
ON CONFLICT (source_id) DO NOTHING;

CREATE TABLE data_quality_events (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_id     text NOT NULL,
  exchange      text,
  symbol        text,
  event_type    text NOT NULL
    CHECK (event_type IN ('DUPLICATE','CONFLICT','OUTLIER','ROC_SPIKE',
                          'TWAP_DEVIATION','MISSING','GAP','BACKFILLED',
                          'DIVERGENT','TIME_SKEW','DISCONNECT','RECONNECT',
                          'SINGLE_SOURCE','STALE','INJECTION','MALFORMED')),
  severity      text NOT NULL CHECK (severity IN ('INFO','WARN','ERROR','CRITICAL')),
  detail        jsonb NOT NULL DEFAULT '{}'::jsonb,
  snapshot_id   text,
  detected_at   timestamptz NOT NULL DEFAULT now(),
  resolved_at   timestamptz
);
CREATE INDEX ix_dqe_lookup ON data_quality_events(event_type, detected_at DESC);
CREATE INDEX ix_dqe_snapshot ON data_quality_events(snapshot_id)
  WHERE snapshot_id IS NOT NULL;

-- FX 汇率：主路径 003 也把它设为 hypertable，因此降级路径必须一并改写，
-- 否则纯 PG 环境执行主 003 会在 create_hypertable('fx_rates') 处失败。
CREATE TABLE fx_rates (
  time           timestamptz NOT NULL,
  base           text NOT NULL,
  quote          text NOT NULL,
  rate           numeric(20,10) NOT NULL CHECK (rate > 0),
  rate_type      text NOT NULL
    CHECK (rate_type IN ('OFFICIAL','MID','MARKET','SYNTHETIC')),
  source_id      text NOT NULL,
  published_at   timestamptz NOT NULL,
  received_time  timestamptz NOT NULL,
  quality_status text NOT NULL,
  snapshot_id    text,
  dedup_key      text NOT NULL,
  PRIMARY KEY (time, dedup_key)
) PARTITION BY RANGE (time);
CREATE INDEX ix_fx_pair ON fx_rates(base, quote, time DESC);

CREATE TABLE news_articles (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_id      text NOT NULL,
  url            text NOT NULL UNIQUE,
  headline       text NOT NULL,
  body           text,
  published_at   timestamptz,
  fetched_at     timestamptz NOT NULL DEFAULT now(),
  language       text,
  symbols        text[] NOT NULL DEFAULT '{}',
  sentiment      numeric(5,4),
  is_untrusted   boolean NOT NULL DEFAULT true,
  injection_flag boolean NOT NULL DEFAULT false,
  quality_status text NOT NULL,
  payload_digest text NOT NULL
);
CREATE INDEX ix_news_published ON news_articles(published_at DESC);
CREATE INDEX ix_news_symbols ON news_articles USING gin(symbols);

CREATE TABLE macro_indicators (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  country        text NOT NULL CHECK (country IN ('SG','MY','US','GLOBAL')),
  indicator_code text NOT NULL,
  period         text NOT NULL,
  value          numeric(24,8) NOT NULL,
  unit           text,
  source_id      text NOT NULL,
  released_at    timestamptz NOT NULL,
  revised        boolean NOT NULL DEFAULT false,
  received_time  timestamptz NOT NULL DEFAULT now(),
  quality_status text NOT NULL,
  UNIQUE (country, indicator_code, period, released_at, source_id)
);
CREATE INDEX ix_macro_lookup ON macro_indicators(country, indicator_code, released_at DESC);

-- -----------------------------------------------------------------------------
-- 【幂等约束保留】orders.client_order_id 全局 UNIQUE 是中央 OMS 的幂等键。
-- 该表由两条路径**共用**的 migrations/005_trading.sql 建立（降级路径第 4 步），
-- 本文件不重复建表，避免双重来源。
-- 严禁把 orders 改成分区表：PG 分区表的唯一约束必须包含分区键，会破坏
-- client_order_id 的全局唯一性，导致 OMS 幂等重放失效。
-- 运行时断言见 fallback/002_pg_retention.sql 末尾（在 005 之后执行）。
-- -----------------------------------------------------------------------------

-- 首次部署：按当前 UTC 月份为 4 张时序表预建「上月 / 本月 / 未来 2 月」分区。
-- 后续由调度器每月调用同一函数；不建 DEFAULT 分区，越界写入会明确报错。
SELECT * FROM fn_ensure_all_partitions(2);
