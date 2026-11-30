# Nightbrew AI Trading Terminal — 数据库 Schema 设计（PostgreSQL 16 + TimescaleDB 2.x）

> 版本：v1.0（Phase 1 设计稿） | 日期：2026-11-30 | 作者：data-analyst（范数）
> 依据：`MASTER_PROMPT.md` 第 4、5、6、7、11、15、16、17 节 与 `docs/DATA_CENTER.md`
> **状态声明：以下为可执行建表规格，尚未在任何环境执行；数据源默认全部 `UNVERIFIED`，不得以本文件作为「已连通」证据。**

---

## 1. 设计原则

| 原则 | 实现 |
| --- | --- |
| 依赖许可 | TimescaleDB 为双许可（`tsl/` 外 Apache-2.0，`tsl/` 内 Timescale License，非 OSI，限制作为服务对外提供）。自用一般不触发，但须 legal-advisor 复核；若不可用，按 §5.1 降级为原生 PG 分区表 + 保留策略，表结构与指标口径不变 |
| 时序高吞吐 | `market_ticks`、`candles`、`orderbook_snapshots` 用 TimescaleDB hypertable，1 天 chunk |
| 不可篡改快照 | `data_snapshots.payload` 与 `payload_digest` 由 trigger 禁止 UPDATE |
| 幂等 | `orders.client_order_id` 全局唯一；`dedup_key` 在时序表主键中 |
| 资金隔离 | `orders.account_type ∈ {demo,live}`；`positions_demo` 与 `positions_live` 物理分表；查询默认带 `account_type` |
| 金额精度 | 所有价格/金额 `numeric(20,8)`，**禁止 float/double 存储资金** |
| 时间统一 | 全部 `timestamptz`（UTC）；同时保留 `*_us bigint` 便于精确对齐 |
| 成本可追溯 | 费率走 `model_rate_cards`（含生效时间），不硬编码价格 |
| 避免无限增长 | hypertable compression + retention + continuous aggregates + 归档 Parquet |
| 最小权限 | app 角色无 `audit_logs` 的 UPDATE/DELETE；敏感表启用 RLS（见 §5.3） |
| 外键策略 | 低频业务表建物理 FK；高频时序表只用逻辑 `snapshot_id` 关联（不建 FK 保吞吐） |

---

## 2. ER 图（Mermaid）

```mermaid
erDiagram
    DATA_SOURCE_REGISTRY ||--o{ DATA_QUALITY_EVENTS : "reports"
    DATA_SOURCE_REGISTRY ||--o{ DATA_SNAPSHOTS : "feeds"
    DATA_SNAPSHOTS ||--o{ RESEARCH_SESSIONS : "pinned_by"
    DATA_SNAPSHOTS ||--o{ EVIDENCE_PACKAGES : "referenced_by"
    AGENTS ||--o{ AGENT_ANALYSIS : "writes"
    AGENTS ||--o{ DEBATE_MESSAGES : "posts"
    AGENTS ||--o{ VOTES : "casts"
    AGENTS ||--o{ API_USAGE : "consumes"
    RESEARCH_SESSIONS ||--o{ AGENT_ANALYSIS : "contains"
    RESEARCH_SESSIONS ||--o{ DEBATE_MESSAGES : "contains"
    RESEARCH_SESSIONS ||--o{ VOTES : "contains"
    RESEARCH_SESSIONS ||--o{ EVIDENCE_PACKAGES : "contains"
    RESEARCH_SESSIONS ||--o{ SIGNALS : "produces"
    RESEARCH_SESSIONS ||--o{ API_USAGE : "billed_to"
    USERS ||--o{ RESEARCH_SESSIONS : "initiates"
    STRATEGIES ||--o{ SIGNALS : "generates"
    STRATEGIES ||--o{ BACKTEST_RUNS : "tested_by"
    BACKTEST_RUNS ||--o{ BACKTEST_TRADES : "contains"
    SIGNALS ||--o{ ORDERS : "executed_as"
    SIGNALS ||--o{ RISK_EVENTS : "triggers"
    ORDERS ||--o{ POSITIONS_DEMO : "opens_demo"
    ORDERS ||--o{ POSITIONS_LIVE : "opens_live"
    MODEL_RATE_CARDS ||--o{ API_USAGE : "prices"
    USERS ||--o{ USER_ROLES : "assigned"
    ROLES ||--o{ USER_ROLES : "granted"

    DATA_SOURCE_REGISTRY {
        text source_id PK
        text status
        boolean enabled
        timestamptz verified_at
    }
    DATA_SNAPSHOTS {
        text id PK
        text status
        timestamptz as_of_ts
        text payload_digest
    }
    DATA_QUALITY_EVENTS {
        bigint id PK
        text source_id FK
        text event_type
        timestamptz detected_at
    }
    MARKET_TICKS {
        timestamptz time PK
        text dedup_key PK
        text exchange
        text symbol
        numeric price
        text quality_status
        text snapshot_id
    }
    CANDLES {
        timestamptz time PK
        text exchange PK
        text symbol PK
        text timeframe PK
        boolean is_closed
    }
    ORDERBOOK_SNAPSHOTS {
        timestamptz time PK
        text exchange PK
        text symbol PK
        jsonb bids
        jsonb asks
    }
    FX_RATES {
        timestamptz time PK
        text base PK
        text quote PK
        numeric rate
    }
    NEWS_ARTICLES {
        bigint id PK
        text url UK
        timestamptz published_at
        boolean is_untrusted
    }
    MACRO_INDICATORS {
        bigint id PK
        text indicator_code
        text country
        timestamptz released_at
    }
    AGENTS {
        text id PK
        text tier
        text model_id
        boolean enabled
    }
    RESEARCH_SESSIONS {
        uuid id PK
        text mode
        text snapshot_id FK
        uuid initiated_by FK
        text status
    }
    AGENT_ANALYSIS {
        uuid id PK
        uuid session_id FK
        text agent_id FK
        text stage
        jsonb output
    }
    DEBATE_MESSAGES {
        uuid id PK
        uuid session_id FK
        text from_agent FK
        int round
        boolean is_dissent
    }
    VOTES {
        uuid id PK
        uuid session_id FK
        text agent_id FK
        int round
        text decision
    }
    EVIDENCE_PACKAGES {
        uuid id PK
        uuid session_id FK
        text snapshot_id FK
        text payload_digest
    }
    STRATEGIES {
        uuid id PK
        text name
        text version
        text status
    }
    SIGNALS {
        uuid id PK
        uuid session_id FK
        uuid strategy_id FK
        text symbol
        text status
        timestamptz expiry
    }
    ORDERS {
        uuid id PK
        text client_order_id UK
        uuid signal_id FK
        text account_type
        text status
    }
    POSITIONS_DEMO {
        uuid id PK
        uuid order_id FK
        text symbol
        numeric qty
        text status
    }
    POSITIONS_LIVE {
        uuid id PK
        uuid order_id FK
        text symbol
        numeric qty
        text status
    }
    ACCOUNT_BALANCES {
        timestamptz time PK
        text account_type PK
        numeric cash
        numeric equity
    }
    RISK_EVENTS {
        uuid id PK
        uuid signal_id FK
        text rule_code
        text severity
        text action
    }
    BACKTEST_RUNS {
        uuid id PK
        uuid strategy_id FK
        text mode
        jsonb metrics
    }
    BACKTEST_TRADES {
        uuid id PK
        uuid run_id FK
        numeric net_pnl
        boolean is_winner
    }
    MODEL_RATE_CARDS {
        uuid id PK
        text model_id
        timestamptz effective_from
        numeric input_per_1m
        numeric output_per_1m
    }
    API_USAGE {
        bigint id PK
        uuid session_id FK
        text agent_id FK
        numeric actual_cost
        numeric estimated_cost
    }
    AUDIT_LOGS {
        bigint id PK
        text actor_id
        text action
        timestamptz created_at
    }
    USERS {
        uuid id PK
        text username UK
        text role_default
    }
    ROLES {
        text name PK
        jsonb permissions
    }
    USER_ROLES {
        uuid user_id PK
        text role_name PK
    }
```

> 说明：ER 图中时序表与 `data_snapshots` 为**逻辑关联**（snapshot_id），不建物理 FK；`AUDIT_LOGS` 为全局追加日志，不与业务表建 FK 以保持通用性。

---

## 3. DDL（按模块分组，可在空库顺序执行）

### 3.0 前置扩展与公共函数

```sql
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
-- 可选：CREATE EXTENSION IF NOT EXISTS pg_cron;  -- 用于归档/清理定时任务

CREATE OR REPLACE FUNCTION fn_set_updated_at() RETURNS trigger AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END; $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fn_snapshot_immutable() RETURNS trigger AS $$
BEGIN
  IF NEW.payload IS DISTINCT FROM OLD.payload
     OR NEW.payload_digest IS DISTINCT FROM OLD.payload_digest THEN
    RAISE EXCEPTION 'snapshot payload/digest is immutable';
  END IF;
  RETURN NEW;
END; $$ LANGUAGE plpgsql;
```

### 3.1 数据层

```sql
-- 数据源注册表：默认全部 UNVERIFIED，禁止虚构已连接
CREATE TABLE data_source_registry (
  source_id          text PRIMARY KEY,
  display_name       text NOT NULL,
  kind               text NOT NULL CHECK (kind IN ('EXCHANGE','AGGREGATOR','MACRO','NEWS','SENTIMENT','FX','ONCHAIN')),
  base_url           text,
  status             text NOT NULL DEFAULT 'UNVERIFIED'
                     CHECK (status IN ('UNVERIFIED','VERIFIED','UNAVAILABLE','UNSUPPORTED','STALE_VERIFICATION')),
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
    CHECK (status <> 'VERIFIED' OR (verified_at IS NOT NULL AND verified_by IS NOT NULL AND evidence_url IS NOT NULL))
);
CREATE TRIGGER trg_dsr_updated BEFORE UPDATE ON data_source_registry
  FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();

-- 不可变数据快照
CREATE TABLE data_snapshots (
  id              text PRIMARY KEY,               -- SNP-YYYYMMDDTHHMMSSsssZ-MODE-SEQ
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

-- 实时 tick（hypertable）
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
                          CHECK (quality_status IN ('OK','SYNTHETIC','SINGLE_SOURCE','STALE','SUSPECT','OUTLIER',
                                                    'DIVERGENT','MISSING','MALFORMED','UNAVAILABLE')),
  quality_flags           text[] NOT NULL DEFAULT '{}',
  quality_score           numeric(4,3) CHECK (quality_score BETWEEN 0 AND 1),
  is_synthetic            boolean NOT NULL DEFAULT false,
  snapshot_id             text,
  dedup_key               text NOT NULL,
  payload_digest          text NOT NULL,
  PRIMARY KEY (time, dedup_key)
);
SELECT create_hypertable('market_ticks','time', chunk_time_interval => interval '1 day', if_not_exists => TRUE);
CREATE INDEX ix_ticks_sym_time ON market_ticks(exchange, symbol, time DESC);
CREATE INDEX ix_ticks_snapshot ON market_ticks(snapshot_id) WHERE snapshot_id IS NOT NULL;
CREATE INDEX ix_ticks_quality ON market_ticks(quality_status, time DESC) WHERE quality_status <> 'OK';

-- K 线（hypertable）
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
  CONSTRAINT ck_ohlc CHECK (high >= GREATEST(open, close, low) AND low <= LEAST(open, close, high))
);
SELECT create_hypertable('candles','time', chunk_time_interval => interval '1 day', if_not_exists => TRUE);
CREATE INDEX ix_candles_lookup ON candles(exchange, symbol, timeframe, time DESC) WHERE is_closed;
CREATE INDEX ix_candles_snapshot ON candles(snapshot_id) WHERE snapshot_id IS NOT NULL;

-- 盘口快照（hypertable；低频场景可降级普通表）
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
SELECT create_hypertable('orderbook_snapshots','time', chunk_time_interval => interval '1 day', if_not_exists => TRUE);
CREATE INDEX ix_book_lookup ON orderbook_snapshots(exchange, symbol, time DESC);
CREATE INDEX ix_book_snapshot ON orderbook_snapshots(snapshot_id) WHERE snapshot_id IS NOT NULL;

-- 汇率（官方/合法授权；区分发布时点与使用原则）
CREATE TABLE fx_rates (
  time           timestamptz NOT NULL,
  base           text NOT NULL,
  quote          text NOT NULL,
  rate           numeric(20,10) NOT NULL CHECK (rate > 0),
  rate_type      text NOT NULL CHECK (rate_type IN ('OFFICIAL','MID','MARKET','SYNTHETIC')),
  source_id      text NOT NULL,
  published_at   timestamptz NOT NULL,
  received_time  timestamptz NOT NULL,
  quality_status text NOT NULL,
  snapshot_id    text,
  dedup_key      text NOT NULL,
  PRIMARY KEY (time, dedup_key)
);
SELECT create_hypertable('fx_rates','time', chunk_time_interval => interval '7 days', if_not_exists => TRUE);
CREATE INDEX ix_fx_pair ON fx_rates(base, quote, time DESC);

-- 新闻（外部内容一律不可信）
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

-- 宏观指标（修订保留历史版本）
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

-- 数据质量事件（去重/异常/缺口/分歧/时间偏差统一留痕）
CREATE TABLE data_quality_events (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_id     text NOT NULL,
  exchange      text,
  symbol        text,
  event_type    text NOT NULL CHECK (event_type IN ('DUPLICATE','CONFLICT','OUTLIER','ROC_SPIKE','TWAP_DEVIATION',
                                                    'MISSING','GAP','BACKFILLED','DIVERGENT','TIME_SKEW','DISCONNECT',
                                                    'RECONNECT','SINGLE_SOURCE','STALE','INJECTION','MALFORMED')),
  severity      text NOT NULL CHECK (severity IN ('INFO','WARN','ERROR','CRITICAL')),
  detail        jsonb NOT NULL DEFAULT '{}'::jsonb,
  snapshot_id   text,
  detected_at   timestamptz NOT NULL DEFAULT now(),
  resolved_at   timestamptz
);
CREATE INDEX ix_dqe_lookup ON data_quality_events(event_type, detected_at DESC);
CREATE INDEX ix_dqe_snapshot ON data_quality_events(snapshot_id) WHERE snapshot_id IS NOT NULL;
```

### 3.2 AI 研究层

```sql
CREATE TABLE agents (
  id            text PRIMARY KEY,                  -- free_qwen / paid_gpt 等
  display_name  text NOT NULL,
  tier          text NOT NULL CHECK (tier IN ('FREE','PAID')),
  provider      text NOT NULL,                     -- ollama / litellm
  model_id      text NOT NULL,                     -- 可通过设置修改
  enabled       boolean NOT NULL DEFAULT true,
  config        jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE research_sessions (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  mode           text NOT NULL CHECK (mode IN ('FREE','HYBRID')),
  account_target text NOT NULL CHECK (account_target IN ('DEMO','LIVE')),
  trigger_reason text NOT NULL,
  symbol         text NOT NULL,
  exchange       text NOT NULL,
  strategy_id    uuid,
  snapshot_id    text NOT NULL REFERENCES data_snapshots(id),
  initiated_by   uuid,
  status         text NOT NULL DEFAULT 'OPEN'
                 CHECK (status IN ('OPEN','ANALYZING','DEBATING','VOTING','APPROVED','WAIT','NO_TRADE','BLOCK','CANCELLED','EXPIRED')),
  rounds_max     integer NOT NULL DEFAULT 3 CHECK (rounds_max BETWEEN 1 AND 3),
  current_round  integer NOT NULL DEFAULT 0,
  budget_limit_sgd numeric(12,4) NOT NULL DEFAULT 0.1,
  started_at     timestamptz NOT NULL DEFAULT now(),
  ended_at       timestamptz,
  final_decision text,
  meta           jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX ix_sessions_status ON research_sessions(status, started_at DESC);
CREATE INDEX ix_sessions_snapshot ON research_sessions(snapshot_id);

CREATE TABLE agent_analysis (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id        uuid NOT NULL REFERENCES research_sessions(id) ON DELETE CASCADE,
  agent_id          text NOT NULL REFERENCES agents(id),
  stage             text NOT NULL,                 -- 对应 §4 的 10 个研究阶段
  round             integer NOT NULL DEFAULT 0,
  snapshot_id       text NOT NULL REFERENCES data_snapshots(id),
  input_digest      text NOT NULL,
  output            jsonb NOT NULL DEFAULT '{}'::jsonb,
  supporting_evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
  opposing_evidence   jsonb NOT NULL DEFAULT '[]'::jsonb,
  data_query_ids    text[] NOT NULL DEFAULT '{}',
  token_in          integer NOT NULL DEFAULT 0,
  token_out         integer NOT NULL DEFAULT 0,
  token_cached      integer NOT NULL DEFAULT 0,
  token_reasoning   integer NOT NULL DEFAULT 0,
  cost_sgd          numeric(20,8) NOT NULL DEFAULT 0,
  latency_ms        integer,
  revision_of       uuid REFERENCES agent_analysis(id),
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (session_id, agent_id, stage, round)
);
CREATE INDEX ix_analysis_session ON agent_analysis(session_id, stage, round);
CREATE INDEX ix_analysis_agent ON agent_analysis(agent_id, created_at DESC);

CREATE TABLE debate_messages (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id   uuid NOT NULL REFERENCES research_sessions(id) ON DELETE CASCADE,
  round        integer NOT NULL,
  from_agent   text NOT NULL REFERENCES agents(id),
  to_agent     text,
  content      text NOT NULL,
  citations    jsonb NOT NULL DEFAULT '[]'::jsonb,  -- query_id / snapshot_id / 证据位置
  is_dissent   boolean NOT NULL DEFAULT false,      -- 反对意见必须保留
  compacted    boolean NOT NULL DEFAULT false,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_debate_session ON debate_messages(session_id, round, created_at);

CREATE TABLE votes (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id      uuid NOT NULL REFERENCES research_sessions(id) ON DELETE CASCADE,
  agent_id        text NOT NULL REFERENCES agents(id),
  round           integer NOT NULL,
  decision        text NOT NULL CHECK (decision IN ('AGREE','DISAGREE','ABSTAIN','WAIT','NO_TRADE')),
  confidence      numeric(4,3) CHECK (confidence BETWEEN 0 AND 1),
  proposal_digest text NOT NULL,                    -- 方案变更 => 旧票失效
  rationale       text,
  valid           boolean NOT NULL DEFAULT true,
  created_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (session_id, agent_id, round)
);
CREATE INDEX ix_votes_session ON votes(session_id, round) WHERE valid;

CREATE TABLE evidence_packages (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id      uuid NOT NULL REFERENCES research_sessions(id) ON DELETE CASCADE,
  snapshot_id     text NOT NULL REFERENCES data_snapshots(id),
  payload         jsonb NOT NULL,                   -- 已压缩的结构化 JSON，不含全量 K 线
  data_query_ids  text[] NOT NULL DEFAULT '{}',
  supporting_evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
  opposing_evidence   jsonb NOT NULL DEFAULT '[]'::jsonb,
  payload_digest  text NOT NULL,
  token_estimate  integer NOT NULL DEFAULT 0,
  created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_evidence_session ON evidence_packages(session_id, created_at DESC);
```

### 3.3 策略与交易层（Demo / Live 隔离）

```sql
CREATE TABLE strategies (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name         text NOT NULL,
  version      text NOT NULL,
  adapter      text NOT NULL,                       -- freqtrade / hummingbot / octobot / custom
  params       jsonb NOT NULL DEFAULT '{}'::jsonb,
  params_digest text NOT NULL,
  status       text NOT NULL DEFAULT 'DRAFT'
               CHECK (status IN ('DRAFT','BACKTESTED','DEMO_APPROVED','LIVE_APPROVED','ARCHIVED')),
  created_by   uuid,
  approved_by  uuid,
  approved_at  timestamptz,
  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (name, version)
);

CREATE TABLE signals (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id      uuid REFERENCES research_sessions(id),
  strategy_id     uuid REFERENCES strategies(id),
  snapshot_id     text NOT NULL REFERENCES data_snapshots(id),
  exchange        text NOT NULL,
  symbol          text NOT NULL,
  side            text NOT NULL CHECK (side IN ('BUY','SELL')),
  entry_price     numeric(20,8) NOT NULL,
  entry_zone_low  numeric(20,8),
  entry_zone_high numeric(20,8),
  stop_loss       numeric(20,8),
  take_profit     numeric(20,8),
  position_size   numeric(24,8),
  expected_net_return numeric(12,6),
  estimated_fee   numeric(20,8),
  estimated_slippage numeric(20,8),
  risk_reward     numeric(12,6),
  ai_approval     boolean,
  risk_approval   boolean,
  data_gate       text NOT NULL CHECK (data_gate IN ('ALLOW','WAIT','BLOCK')),
  status          text NOT NULL DEFAULT 'PENDING'
                  CHECK (status IN ('PENDING','APPROVED','CANCELLED','EXPIRED','EXECUTED','REJECTED')),
  expiry          timestamptz NOT NULL,
  decision_note   text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_zone CHECK (entry_zone_low IS NULL OR entry_zone_high IS NULL OR entry_zone_low <= entry_zone_high)
);
CREATE INDEX ix_signals_status ON signals(status, created_at DESC);
CREATE INDEX ix_signals_snapshot ON signals(snapshot_id);

CREATE TABLE orders (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_order_id  text NOT NULL UNIQUE,             -- 幂等键，AI 不可生成
  signal_id        uuid REFERENCES signals(id),
  position_id      uuid,
  account_type     text NOT NULL CHECK (account_type IN ('DEMO','LIVE')),
  exchange         text NOT NULL,
  symbol           text NOT NULL,
  side             text NOT NULL CHECK (side IN ('BUY','SELL')),
  order_type       text NOT NULL CHECK (order_type IN ('MARKET','LIMIT','STOP')),
  price            numeric(20,8),
  qty              numeric(24,8) NOT NULL CHECK (qty > 0),
  filled_qty       numeric(24,8) NOT NULL DEFAULT 0 CHECK (filled_qty >= 0),
  avg_fill_price   numeric(20,8),
  fee              numeric(20,8) NOT NULL DEFAULT 0,
  slippage         numeric(20,8) NOT NULL DEFAULT 0,
  exchange_order_id text,
  status           text NOT NULL DEFAULT 'NEW'
                   CHECK (status IN ('NEW','PENDING','PARTIAL','FILLED','CANCELLED','REJECTED')),
  is_emergency     boolean NOT NULL DEFAULT false,  -- 止损/撤离不等待 AI 投票
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (exchange, exchange_order_id)
);
CREATE INDEX ix_orders_signal ON orders(signal_id);
CREATE INDEX ix_orders_account ON orders(account_type, created_at DESC);
CREATE TRIGGER trg_orders_updated BEFORE UPDATE ON orders
  FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();

CREATE TABLE positions_demo (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id       uuid REFERENCES orders(id),
  account_id     text NOT NULL DEFAULT 'demo-main',
  exchange       text NOT NULL,
  symbol         text NOT NULL,
  side           text NOT NULL CHECK (side IN ('LONG','SHORT')),
  qty            numeric(24,8) NOT NULL CHECK (qty >= 0),
  avg_entry_price numeric(20,8),
  current_price  numeric(20,8),
  realized_pnl   numeric(20,8) NOT NULL DEFAULT 0,
  unrealized_pnl numeric(20,8) NOT NULL DEFAULT 0,
  status         text NOT NULL CHECK (status IN ('OPEN','CLOSED','LIQUIDATED')),
  opened_at      timestamptz NOT NULL DEFAULT now(),
  closed_at      timestamptz
);
CREATE INDEX ix_pos_demo_status ON positions_demo(status, opened_at DESC);

CREATE TABLE positions_live (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id       uuid REFERENCES orders(id),
  account_id     text NOT NULL DEFAULT 'live-main',
  exchange       text NOT NULL,
  symbol         text NOT NULL,
  side           text NOT NULL CHECK (side IN ('LONG','SHORT')),
  qty            numeric(24,8) NOT NULL CHECK (qty >= 0),
  avg_entry_price numeric(20,8),
  current_price  numeric(20,8),
  realized_pnl   numeric(20,8) NOT NULL DEFAULT 0,
  unrealized_pnl numeric(20,8) NOT NULL DEFAULT 0,
  status         text NOT NULL CHECK (status IN ('OPEN','CLOSED','LIQUIDATED')),
  opened_at      timestamptz NOT NULL DEFAULT now(),
  closed_at      timestamptz
);
CREATE INDEX ix_pos_live_status ON positions_live(status, opened_at DESC);

-- 账户余额 / 权益曲线（绩效指标与 Max DD、Sharpe 的唯一权威来源）
CREATE TABLE account_balances (
  time            timestamptz NOT NULL,           -- 日终 UTC 快照
  account_type    text NOT NULL CHECK (account_type IN ('DEMO','LIVE')),
  account_id      text NOT NULL DEFAULT 'main',
  cash            numeric(20,8) NOT NULL,
  realized_pnl    numeric(20,8) NOT NULL DEFAULT 0,
  unrealized_pnl  numeric(20,8) NOT NULL DEFAULT 0,
  ai_cost_cum     numeric(20,8) NOT NULL DEFAULT 0,
  equity          numeric(20,8) NOT NULL,         -- cash + realized_pnl + unrealized_pnl
  net_deposit     numeric(20,8) NOT NULL DEFAULT 0, -- 当日净入金（出金为负）
  snapshot_id     text,
  PRIMARY KEY (time, account_type, account_id)
);
CREATE INDEX ix_balance_lookup ON account_balances(account_type, time DESC);

-- 日频权益视图（供 METRICS.md 计算 Max DD / Sharpe）
CREATE OR REPLACE VIEW v_equity_curve AS
SELECT time::date AS day, account_type, account_id,
       equity - ai_cost_cum AS equity,            -- all-in 权益
       net_deposit
FROM account_balances;

CREATE TABLE risk_events (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  account_type text NOT NULL CHECK (account_type IN ('DEMO','LIVE')),
  signal_id   uuid REFERENCES signals(id),
  order_id    uuid REFERENCES orders(id),
  symbol      text,
  rule_code   text NOT NULL,                        -- MAX_DD / MAX_DAILY_LOSS / SPREAD / LIQUIDITY / DATA_GATE / ...
  severity    text NOT NULL CHECK (severity IN ('INFO','WARN','ERROR','CRITICAL')),
  action      text NOT NULL CHECK (action IN ('ALLOW','WAIT','BLOCK','CANCEL','STOP_LOSS','EMERGENCY_EXIT','KILL_SWITCH')),
  snapshot_id text,
  detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
  detected_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz
);
CREATE INDEX ix_risk_detected ON risk_events(detected_at DESC, severity);
```

### 3.4 回测层

```sql
CREATE TABLE backtest_runs (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  strategy_id   uuid NOT NULL REFERENCES strategies(id),
  mode          text NOT NULL CHECK (mode IN ('FREE','HYBRID','NO_AI','BUY_HOLD','CASH')),
  dataset_from  timestamptz NOT NULL,
  dataset_to    timestamptz NOT NULL,
  timeframe     text NOT NULL,
  params        jsonb NOT NULL DEFAULT '{}'::jsonb,
  params_digest text NOT NULL,
  walk_forward  boolean NOT NULL DEFAULT false,
  out_of_sample boolean NOT NULL DEFAULT false,
  monte_carlo_runs integer NOT NULL DEFAULT 0,
  stress_test   boolean NOT NULL DEFAULT false,
  seed          integer,
  status        text NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING','DONE','FAILED')),
  metrics       jsonb NOT NULL DEFAULT '{}'::jsonb, -- 见 METRICS.md
  started_at    timestamptz NOT NULL DEFAULT now(),
  finished_at   timestamptz,
  lookahead_check boolean NOT NULL DEFAULT false,   -- 必须为 true 才可标记 DONE
  data_leakage_check boolean NOT NULL DEFAULT false
);
CREATE INDEX ix_backtest_strategy ON backtest_runs(strategy_id, started_at DESC);

CREATE TABLE backtest_trades (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id      uuid NOT NULL REFERENCES backtest_runs(id) ON DELETE CASCADE,
  seq         integer NOT NULL,
  symbol      text NOT NULL,
  side        text NOT NULL,
  entry_time  timestamptz NOT NULL,
  exit_time   timestamptz NOT NULL,
  entry_price numeric(20,8) NOT NULL,
  exit_price  numeric(20,8) NOT NULL,
  qty         numeric(24,8) NOT NULL,
  fee         numeric(20,8) NOT NULL DEFAULT 0,
  slippage    numeric(20,8) NOT NULL DEFAULT 0,
  pnl_gross   numeric(20,8) NOT NULL,
  net_pnl     numeric(20,8) NOT NULL,               -- 已扣手续费+滑点+AI 成本分摊
  ai_cost_allocated numeric(20,8) NOT NULL DEFAULT 0,
  is_winner   boolean NOT NULL,
  false_signal boolean NOT NULL DEFAULT false,
  analysis_latency_ms integer,
  UNIQUE (run_id, seq)
);
CREATE INDEX ix_bt_trades_run ON backtest_trades(run_id, exit_time);
```

### 3.5 成本、预算、审计与权限

```sql
-- 费率卡：禁止硬编码永久价格
CREATE TABLE model_rate_cards (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  provider             text NOT NULL,
  model_id             text NOT NULL,
  effective_from       timestamptz NOT NULL,
  input_per_1m_sgd     numeric(20,8) NOT NULL,
  output_per_1m_sgd    numeric(20,8) NOT NULL,
  cached_input_per_1m_sgd numeric(20,8) NOT NULL DEFAULT 0,
  reasoning_per_1m_sgd numeric(20,8),              -- NULL 表示按 output 计费
  currency             text NOT NULL DEFAULT 'SGD',
  fx_rate_id           text,
  source_url           text NOT NULL,
  verified_by          text NOT NULL,
  verified_at          timestamptz NOT NULL,
  UNIQUE (provider, model_id, effective_from)
);

CREATE TABLE api_usage (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  session_id       uuid REFERENCES research_sessions(id),
  agent_id         text REFERENCES agents(id),
  request_id       text NOT NULL,
  provider         text NOT NULL,
  model_id         text NOT NULL,
  rate_card_id     uuid REFERENCES model_rate_cards(id),
  input_tokens     integer NOT NULL DEFAULT 0,
  output_tokens    integer NOT NULL DEFAULT 0,
  cached_tokens    integer NOT NULL DEFAULT 0,
  reasoning_tokens integer NOT NULL DEFAULT 0,
  api_calls        integer NOT NULL DEFAULT 1,
  data_query_count integer NOT NULL DEFAULT 0,
  actual_cost      numeric(20,8) NOT NULL DEFAULT 0,
  estimated_cost   numeric(20,8) NOT NULL DEFAULT 0,
  call_status      text NOT NULL CHECK (call_status IN ('OK','ERROR','BUDGET_REJECTED')),
  called_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (request_id)
);
CREATE INDEX ix_api_usage_session ON api_usage(session_id, called_at);
CREATE INDEX ix_api_usage_time ON api_usage(called_at DESC);

-- 预算预留：每次付费调用前 SELECT ... FOR UPDATE 加锁，防止并发超额
CREATE TABLE budget_ledger (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  scope          text NOT NULL CHECK (scope IN ('MONTH','DAY','MEETING')),
  period_start   timestamptz NOT NULL,
  mode           text NOT NULL CHECK (mode IN ('HYBRID','FREE')),
  limit_sgd      numeric(12,4) NOT NULL,
  reserved_sgd   numeric(12,4) NOT NULL DEFAULT 0,
  consumed_sgd   numeric(12,4) NOT NULL DEFAULT 0,
  version        integer NOT NULL DEFAULT 0,
  updated_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (scope, period_start, mode)
);

CREATE TABLE audit_logs (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor_type  text NOT NULL CHECK (actor_type IN ('USER','AI_AGENT','SYSTEM','SCHEDULER')),
  actor_id    text,
  action      text NOT NULL,
  resource    text NOT NULL,
  resource_id text,
  before      jsonb,
  after       jsonb,
  ip_address  inet,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_actor ON audit_logs(actor_type, actor_id, created_at DESC);
CREATE INDEX ix_audit_resource ON audit_logs(resource, resource_id, created_at DESC);

-- users_roles（三张表）
CREATE TABLE users (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  username     text NOT NULL UNIQUE,
  display_name text,
  password_hash text NOT NULL,
  role_default text NOT NULL DEFAULT 'VIEWER',
  is_active    boolean NOT NULL DEFAULT true,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE roles (
  name        text PRIMARY KEY,
  description text,
  permissions jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE user_roles (
  user_id   uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role_name text NOT NULL REFERENCES roles(name),
  granted_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, role_name)
);

-- 最小权限：应用角色不得修改审计日志
REVOKE UPDATE, DELETE ON audit_logs FROM PUBLIC;
-- 实际应用角色（如 nb_app）在迁移脚本中创建并授予最小权限：
-- REVOKE UPDATE, DELETE ON audit_logs FROM nb_app;
```

**Seed 示例（必须全部未验证）**

```sql
INSERT INTO data_source_registry (source_id, display_name, kind, status, enabled) VALUES
 ('OKX','OKX','EXCHANGE','UNVERIFIED',false),
 ('COINBASE','Coinbase','EXCHANGE','UNVERIFIED',false),
 ('KRAKEN','Kraken','EXCHANGE','UNVERIFIED',false),
 ('BINANCE','Binance','EXCHANGE','UNVERIFIED',false),
 ('LUNO','Luno','EXCHANGE','UNVERIFIED',false),
 ('HATA','Hata','EXCHANGE','UNVERIFIED',false),
 ('COINHAKO','Coinhako','EXCHANGE','UNVERIFIED',false),
 ('INDEPENDENT_RESERVE','Independent Reserve','EXCHANGE','UNVERIFIED',false),
 ('MX_GLOBAL','MX Global','EXCHANGE','UNVERIFIED',false),
 ('COINGECKO','CoinGecko','AGGREGATOR','UNVERIFIED',false),
 ('DEFILLAMA','DefiLlama','ONCHAIN','UNVERIFIED',false),
 ('ALTERNATIVE_ME','Alternative.me','SENTIMENT','UNVERIFIED',false),
 ('FRED','FRED','MACRO','UNVERIFIED',false),
 ('MAS','MAS','NEWS','UNVERIFIED',false),
 ('BNM','BNM','NEWS','UNVERIFIED',false),
 ('SC_MY','Securities Commission Malaysia','NEWS','UNVERIFIED',false),
 ('FX_OFFICIAL','Official/Licensed FX','FX','UNVERIFIED',false)
ON CONFLICT (source_id) DO NOTHING;

INSERT INTO roles(name, description, permissions) VALUES
 ('ADMIN','系统管理员','{"all":true}'),
 ('TRADER','可授权交易','{"demo_trade":true,"live_trade":true,"budget_edit":true}'),
 ('RESEARCHER','只读研究','{"read":true,"function_call":true}'),
 ('VIEWER','只读看板','{"read":true}')
ON CONFLICT (name) DO NOTHING;
```

---

## 4. 索引与约束汇总

| 表 | 关键索引 | 关键约束 |
| --- | --- | --- |
| `market_ticks` | `(exchange,symbol,time DESC)`、`snapshot_id` partial、`quality_status` partial | PK `(time,dedup_key)`、price>0 |
| `candles` | `(exchange,symbol,timeframe,time DESC) WHERE is_closed` | PK 含 time；OHLC 合法性 CHECK |
| `orderbook_snapshots` | `(exchange,symbol,time DESC)` | best_bid ≤ best_ask |
| `data_snapshots` | `payload_digest` unique、`(status,expires_at)` | payload 不可变 trigger |
| `orders` | `client_order_id` unique、`(account_type,created_at)` | 幂等、exchange_order_id unique |
| `votes` | `(session_id,round) WHERE valid` | 每人每轮唯一；proposal_digest |
| `research_sessions` | `(status,started_at)`、`snapshot_id` | 必须绑定 FROZEN 快照（应用层校验） |
| `api_usage` | `request_id` unique、`(session_id,called_at)` | 预算预留由 `budget_ledger` 行锁控制 |
| `audit_logs` | `(actor_type,actor_id,created_at)`、`(resource,resource_id)` | 追加写，禁 UPDATE/DELETE |

---

## 5. 数据保留、压缩与归档策略

### 5.1 TimescaleDB 压缩与保留

> **降级方案（Timescale License 不可用时）**：改用原生 PostgreSQL 声明式分区（`PARTITION BY RANGE (time)`，按月/日分区）+ `pg_partman` 或自写分区维护 job + `DELETE`/`DROP PARTITION` 保留策略；`candles_1h`/`candles_1d` 改为普通物化表 + 定时 `INSERT ... SELECT` 刷新。业务表 DDL、快照/幂等/资金隔离约束与 `METRICS.md` 口径**完全不变**，仅替换本节与 §5.2 的 TimescaleDB 专用语句。

```sql
-- 压缩：高基数 segmentby 提升查询裁剪效率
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

ALTER TABLE fx_rates SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'base,quote',
  timescaledb.compress_orderby = 'time DESC'
);
SELECT add_compression_policy('fx_rates', interval '30 days');

-- 保留：先归档 Parquet 再删除原始 chunk（归档脚本由 Phase 1 实现）
SELECT add_retention_policy('market_ticks', interval '365 days');
SELECT add_retention_policy('candles', interval '90 days');       -- 1m 原始数据
SELECT add_retention_policy('orderbook_snapshots', interval '30 days');
SELECT add_retention_policy('fx_rates', interval '730 days');
```

### 5.2 连续聚合（降采样，避免长周期查询扫原始 chunk）

```sql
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

SELECT add_retention_policy('candles_1h', interval '730 days');   -- 2 年
SELECT add_retention_policy('candles_1d', interval '3650 days');  -- 10 年
```

> 注意：原始 1m chunk 被 retention 删除后，对应区间的连续聚合不可再刷新。归档脚本必须在删除前导出原始 Parquet 到冷存，并记录 `audit_logs`。

### 5.3 业务表保留与归档

| 表 | 在线保留 | 处理 |
| --- | --- | --- |
| `data_snapshots` | 180 天完整 payload | 之后仅保留 id/digest/元信息，payload 置 `{}` 前先归档 |
| `agent_analysis`、`debate_messages` | 180 天 | 归档 JSONL/Parquet 后删除 |
| `evidence_packages` | 365 天 | 归档后删除 payload |
| `research_sessions`、`votes` | 730 天 | 保留投票审计 |
| `orders`、`positions_*`、`account_balances` | 730 天 | 财务记录归档后删除 |
| `api_usage`、`budget_ledger` | 13 个月（财务审计） | 汇总后归档，原始行删除 |
| `audit_logs` | 24 个月 | 只读归档，禁止应用删除 |
| `news_articles` | 365 天 | 归档正文，保留 URL+digest |
| `data_quality_events` | 180 天 | 汇总统计后删除明细 |

**归档任务骨架（pg_cron 或 Windows 任务计划）**

```sql
-- 每日 03:00 调用（示例，需在目标电脑配置实际路径）
-- SELECT cron.schedule('archive-and-purge','0 3 * * *', $$SELECT fn_archive_old_rows()$$);
-- fn_archive_old_rows(): COPY 到 archive/<table>/<yyyy-mm>.parquet.gz，写入 audit_logs，再 DELETE
```

### 5.4 容量预算（目标电脑 100GB 起步）

| 数据 | 估算速率 | 在线保留 | 压缩后估算 |
| --- | --- | --- | --- |
| `market_ticks`（20 符号 × 1/s，仅主源） | ~1.7M 行/日 × ~180B | 365 天（7 天后压缩） | ~2–4 GB |
| `candles`（1m × 20 符号） | ~29K 行/日 | 90 天 | <1 GB |
| `orderbook_snapshots`（20 档 × 20 符号 × 1/s） | 较大 | 30 天（1 天后压缩） | ~3–6 GB |
| 连续聚合 1h / 1d | 小 | 2 年 / 10 年 | ~1 GB |
| AI 分析 / 辩论 / 审计 | 依会议次数 | 180 天 / 2 年 | ~1–3 GB |
| **合计（在线）** | — | — | **约 10–20 GB**，为模型与日志留出余量 |

> 估算基于设计假设，非实测；目标电脑需用 `python -m nc.cli sizing --days 7` 实测后调整保留策略。可通过 `config.retention` 下调 tick 与 orderbook 保留期。

### 5.5 行级安全（RLS）要点

```sql
ALTER TABLE positions_live ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
-- 示例策略：只有具备 TRADER 角色的会话可读写 live 数据
-- CREATE POLICY p_live_trader ON positions_live FOR SELECT TO nb_app
--   USING (current_setting('nb.role', true) IN ('ADMIN','TRADER'));
-- 应用每次连接显式 SET LOCAL nb.role = '<role>'，并由服务端校验，禁止客户端自报角色。
```

---

## 6. 迁移与验收

**迁移文件规划**

```
migrations/001_extensions_and_functions.sql
migrations/002_data_layer.sql
migrations/003_research_layer.sql
migrations/004_trading_layer.sql
migrations/005_backtest_cost_audit.sql
migrations/006_hypertables_compression_retention.sql
migrations/007_continuous_aggregates.sql
migrations/008_seed_registry_and_roles.sql
migrations/009_rls_and_grants.sql
```

**验收测试**

| # | 测试 | 期望 |
| --- | --- | --- |
| S01 | 全量迁移在空库执行 | 无错误，所有表/索引存在 |
| S02 | 向 `data_snapshots.payload` 发 UPDATE | trigger 抛出 `snapshot payload/digest is immutable` |
| S03 | 重复 `client_order_id` 下单 | 唯一约束拒绝 |
| S04 | 两个 Agent 同 session/stage/round 重复分析 | UNIQUE 拒绝 |
| S05 | `status='VERIFIED'` 但无 `verified_at/evidence_url` | CHECK 拒绝 |
| S06 | 同一 session 引用两个 snapshot_id | 应用层校验拒绝（FK 只能保证存在性） |
| S07 | 插入非法 OHLC（high < close） | CHECK 拒绝 |
| S08 | `positions_demo` 与 `positions_live` 交叉查询 | 物理隔离，无共享主键数据 |
| S09 | 对 `audit_logs` UPDATE | 权限拒绝 |
| S10 | 执行保留策略后查询 400 天前的 tick | 返回空（已归档/删除），`audit_logs` 有归档记录 |
