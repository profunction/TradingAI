-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 006
-- 文件：006_backtest.sql
-- 职责：回测层（DATABASE_SCHEMA.md §3.4）
--   backtest_runs / backtest_trades
-- 依赖：005_trading.sql（strategies 外键）
-- 状态：仅为可执行规格，尚未执行；禁止把未来数据回传给 AI。
-- 编码：UTF-8
-- =============================================================================

CREATE TABLE backtest_runs (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  strategy_id   uuid NOT NULL REFERENCES strategies(id),
  mode          text NOT NULL
    CHECK (mode IN ('FREE','HYBRID','NO_AI','BUY_HOLD','CASH')),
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
  status        text NOT NULL DEFAULT 'RUNNING'
    CHECK (status IN ('RUNNING','DONE','FAILED')),
  metrics       jsonb NOT NULL DEFAULT '{}'::jsonb,  -- 见 METRICS.md
  started_at    timestamptz NOT NULL DEFAULT now(),
  finished_at   timestamptz,
  lookahead_check boolean NOT NULL DEFAULT false,    -- 必须为 true 才可标记 DONE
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
  net_pnl     numeric(20,8) NOT NULL,        -- 已扣手续费 + 滑点 + AI 成本分摊
  ai_cost_allocated numeric(20,8) NOT NULL DEFAULT 0,
  is_winner   boolean NOT NULL,
  false_signal boolean NOT NULL DEFAULT false,
  analysis_latency_ms integer,
  UNIQUE (run_id, seq)
);
CREATE INDEX ix_bt_trades_run ON backtest_trades(run_id, exit_time);
