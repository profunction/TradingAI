-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 003
-- 文件：003_sources_quality.sql
-- 职责：数据源注册与质量层（DATABASE_SCHEMA.md §3.1 / §3.5 seed）
--   data_source_registry + seed、data_quality_events、fx_rates、
--   news_articles、macro_indicators、fx_rates 压缩与保留
-- 依赖：001_extensions.sql（timescaledb / fn_set_updated_at）
-- 状态：仅为可执行规格，尚未执行。
-- 编码：UTF-8
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 数据源注册表：默认全部 UNVERIFIED / enabled=false，禁止虚构已连接。
-- HATA / MX_GLOBAL 因公开行情 API 存在性未确认标 UNSUPPORTED，不模拟连接。
-- 与 backend/app/data/registry.py 的 ALL_SPECS（9 交易所 + 10 辅助源）一一对应。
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

-- Seed：19 行，全部 enabled=false；绝不预置 base_url / evidence_url。
-- 验收 S05：status='VERIFIED' 但缺 verified_at / evidence_url 应被 CHECK 拒绝。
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

-- -----------------------------------------------------------------------------
-- 数据质量事件：去重 / 异常 / 缺口 / 分歧 / 时间偏差统一留痕
-- -----------------------------------------------------------------------------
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

-- -----------------------------------------------------------------------------
-- FX 汇率（官方 / 合法授权；区分发布时点，禁止用未来发布值）
-- -----------------------------------------------------------------------------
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
);
SELECT create_hypertable('fx_rates','time',
  chunk_time_interval => interval '7 days', if_not_exists => TRUE);
CREATE INDEX ix_fx_pair ON fx_rates(base, quote, time DESC);
ALTER TABLE fx_rates SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'base,quote',
  timescaledb.compress_orderby = 'time DESC'
);
SELECT add_compression_policy('fx_rates', interval '30 days');
SELECT add_retention_policy('fx_rates', interval '730 days');

-- 新闻（外部内容一律不可信；injection_flag 由 <untrusted_data> 隔离流程写入）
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

-- 宏观指标（修订保留历史版本，不覆盖）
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

-- [PG-FALLBACK] 若不用 TimescaleDB：注释掉上面的 create_hypertable 调用，
-- 在 fx_rates 表定义末尾追加 PARTITION BY RANGE (time)，按月维护分区；
-- 同时注释掉 ALTER TABLE ... timescaledb.compress 与 add_*_policy 调用。
-- 其余 DDL 与 backend/app/data/ 的接口契约保持不变。
