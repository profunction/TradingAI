-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 005
-- 文件：005_trading.sql
-- 职责：策略与交易层（DATABASE_SCHEMA.md §3.3）
--   strategies / signals / orders / positions_demo / positions_live /
--   account_balances / risk_events
-- 依赖：002_core_market.sql、004_research.sql（FK）
-- 状态：仅为可执行规格，尚未执行；Live 默认锁定，本迁移不启用任何实盘。
-- 编码：UTF-8
-- =============================================================================

CREATE TABLE strategies (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name         text NOT NULL,
  version      text NOT NULL,
  adapter      text NOT NULL,               -- freqtrade / hummingbot / octobot / custom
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
  CONSTRAINT ck_zone CHECK (entry_zone_low IS NULL OR entry_zone_high IS NULL
                            OR entry_zone_low <= entry_zone_high)
);
CREATE INDEX ix_signals_status ON signals(status, created_at DESC);
CREATE INDEX ix_signals_snapshot ON signals(snapshot_id);

-- 中央 OMS：client_order_id 全局唯一幂等键，AI 不可生成；
-- account_type 物理区分 Demo / Live；exchange_order_id 唯一。
CREATE TABLE orders (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_order_id  text NOT NULL UNIQUE,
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
  is_emergency     boolean NOT NULL DEFAULT false,  -- 止损 / 撤离不等 AI 投票
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (exchange, exchange_order_id)
);
CREATE INDEX ix_orders_signal ON orders(signal_id);
CREATE INDEX ix_orders_account ON orders(account_type, created_at DESC);
CREATE TRIGGER trg_orders_updated BEFORE UPDATE ON orders
  FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();

-- Demo / Live 持仓物理分表（验收 S08：两表无共享主键数据）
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

-- 账户余额 / 权益曲线：绩效指标与 Max DD、Sharpe 的唯一权威来源
CREATE TABLE account_balances (
  time            timestamptz NOT NULL,     -- 日终 UTC 快照
  account_type    text NOT NULL CHECK (account_type IN ('DEMO','LIVE')),
  account_id      text NOT NULL DEFAULT 'main',
  cash            numeric(20,8) NOT NULL,
  realized_pnl    numeric(20,8) NOT NULL DEFAULT 0,
  unrealized_pnl  numeric(20,8) NOT NULL DEFAULT 0,
  ai_cost_cum     numeric(20,8) NOT NULL DEFAULT 0,
  equity          numeric(20,8) NOT NULL,   -- cash + realized_pnl + unrealized_pnl
  net_deposit     numeric(20,8) NOT NULL DEFAULT 0,
  snapshot_id     text,
  PRIMARY KEY (time, account_type, account_id)
);
CREATE INDEX ix_balance_lookup ON account_balances(account_type, time DESC);

CREATE TABLE risk_events (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  account_type text NOT NULL CHECK (account_type IN ('DEMO','LIVE')),
  signal_id   uuid REFERENCES signals(id),
  order_id    uuid REFERENCES orders(id),
  symbol      text,
  rule_code   text NOT NULL,                -- MAX_DD / SPREAD / DATA_GATE / ...
  severity    text NOT NULL CHECK (severity IN ('INFO','WARN','ERROR','CRITICAL')),
  action      text NOT NULL
    CHECK (action IN ('ALLOW','WAIT','BLOCK','CANCEL','STOP_LOSS',
                      'EMERGENCY_EXIT','KILL_SWITCH')),
  snapshot_id text,
  detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
  detected_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz
);
CREATE INDEX ix_risk_detected ON risk_events(detected_at DESC, severity);
