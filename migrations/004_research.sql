-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 004
-- 文件：004_research.sql
-- 职责：AI 研究层（DATABASE_SCHEMA.md §3.2）
--   agents / research_sessions / agent_analysis / debate_messages /
--   votes / evidence_packages
-- 依赖：002_core_market.sql（data_snapshots 外键）
-- 状态：仅为可执行规格，尚未执行；研究会话必须绑定 FROZEN 快照。
-- 编码：UTF-8
-- =============================================================================

CREATE TABLE agents (
  id            text PRIMARY KEY,            -- free_qwen / paid_gpt 等
  display_name  text NOT NULL,
  tier          text NOT NULL CHECK (tier IN ('FREE','PAID')),
  provider      text NOT NULL,               -- ollama / litellm
  model_id      text NOT NULL,               -- 可通过设置修改，不硬编码
  enabled       boolean NOT NULL DEFAULT true,
  config        jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- snapshot_id 强制绑定（DATA_CENTER.md §4.2 / 架构 B2）。
-- 同一会话内 agent_analysis / votes / evidence_packages / signals 必须引用
-- 同一 snapshot_id；FK 只能保证存在性，一致性由应用层校验（验收 S06）。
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
    CHECK (status IN ('OPEN','ANALYZING','DEBATING','VOTING','APPROVED',
                      'WAIT','NO_TRADE','BLOCK','CANCELLED','EXPIRED')),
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
  stage             text NOT NULL,           -- Independent Analysis → ... → Final Vote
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
  decision        text NOT NULL
    CHECK (decision IN ('AGREE','DISAGREE','ABSTAIN','WAIT','NO_TRADE')),
  confidence      numeric(4,3) CHECK (confidence BETWEEN 0 AND 1),
  proposal_digest text NOT NULL,             -- 方案变更 => 旧票失效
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
  payload         jsonb NOT NULL,            -- 已压缩结构，不含全量 K 线
  data_query_ids  text[] NOT NULL DEFAULT '{}',
  supporting_evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
  opposing_evidence   jsonb NOT NULL DEFAULT '[]'::jsonb,
  payload_digest  text NOT NULL,
  token_estimate  integer NOT NULL DEFAULT 0,
  created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_evidence_session ON evidence_packages(session_id, created_at DESC);
