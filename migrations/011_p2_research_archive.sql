-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 011 (P2)
-- 文件：011_p2_research_archive.sql
-- 职责：把 Free Mode 会话从 var/sessions/*.json 迁入 PostgreSQL 的「最小可运行」
--       研究层 schema，用于真实审计（P2）。
--
-- 背景：
--   * 001–009 是完整规格，依赖 TimescaleDB 扩展 + hypertable；本机 5432 系统
--     PostgreSQL 17.11 未安装 timescaledb，全套无法执行。
--   * 5433 上原有 54 张表的实例随被取消的后台服务停止，本迁移不重启它。
--   * 本文件只建研究层必需表，业务表 DDL 与 004_research.sql 完全同构；
--     将来在目标电脑执行 001–009 之后，本文件的 ADD COLUMN IF NOT EXISTS
--     依然兼容（不会破坏已发布约束）。
--
-- 保真原则（Master Prompt：禁止 fake dashboard / 禁止篡改审计数据）：
--   1) 004 的 status / decision CHECK 是「决策态」枚举；JSON 里的 COMPLETED
--      是「运行态」、APPROVE / REJECT 是「原始票型」。两者维度不同，分列存储：
--        research_sessions.status           = 决策态（NO_TRADE / BLOCK / ...）
--        research_sessions.source_status    = 原始运行态（COMPLETED / FAILED ...）
--        votes.decision                     = 规范决策（AGREE / DISAGREE / WAIT）
--        votes.original_decision            = 原始票型（APPROVE / REJECT / WAIT）
--      不放宽 CHECK、不静默丢票、不改写一个字。
--   2) 补齐 5/5 双字段一致契约：approval_version (int) + proposal_hash (text)。
--   3) 原始 JSON 全文写入 research_sessions.meta.raw_snapshot，可逐字段对账。
--
-- 幂等：全部 IF NOT EXISTS / DO $$ 守卫，可重复执行。
-- 执行：psql -v ON_ERROR_STOP=1 -d nightbrew -f migrations/011_p2_research_archive.sql
-- 编码：UTF-8
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 快照不可变触发器（与 001_extensions.sql 同名同义，重复执行安全）。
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
-- 1. data_snapshots（002_core_market.sql 同构；不含 hypertable / 压缩）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS data_snapshots (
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
CREATE UNIQUE INDEX IF NOT EXISTS uq_snapshot_digest
  ON data_snapshots(payload_digest);
DROP TRIGGER IF EXISTS trg_snapshot_immutable ON data_snapshots;
CREATE TRIGGER trg_snapshot_immutable BEFORE UPDATE ON data_snapshots
  FOR EACH ROW EXECUTE FUNCTION fn_snapshot_immutable();

-- -----------------------------------------------------------------------------
-- 2. agents / research_sessions / agent_analysis / debate_messages /
--    votes / evidence_packages（004_research.sql 同构）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents (
  id            text PRIMARY KEY,
  display_name  text NOT NULL,
  tier          text NOT NULL CHECK (tier IN ('FREE','PAID')),
  provider      text NOT NULL,
  model_id      text NOT NULL,
  enabled       boolean NOT NULL DEFAULT true,
  config        jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS research_sessions (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  mode             text NOT NULL CHECK (mode IN ('FREE','HYBRID')),
  account_target   text NOT NULL CHECK (account_target IN ('DEMO','LIVE')),
  trigger_reason   text NOT NULL,
  symbol           text NOT NULL,
  exchange         text NOT NULL,
  strategy_id      uuid,
  snapshot_id      text NOT NULL REFERENCES data_snapshots(id),
  initiated_by     uuid,
  status           text NOT NULL DEFAULT 'OPEN'
    CHECK (status IN ('OPEN','ANALYZING','DEBATING','VOTING','APPROVED',
                      'WAIT','NO_TRADE','BLOCK','CANCELLED','EXPIRED')),
  rounds_max       integer NOT NULL DEFAULT 3 CHECK (rounds_max BETWEEN 1 AND 3),
  current_round    integer NOT NULL DEFAULT 0,
  budget_limit_sgd numeric(12,4) NOT NULL DEFAULT 0.1,
  started_at       timestamptz NOT NULL DEFAULT now(),
  ended_at         timestamptz,
  final_decision   text,
  meta             jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS agent_analysis (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id          uuid NOT NULL REFERENCES research_sessions(id) ON DELETE CASCADE,
  agent_id            text NOT NULL REFERENCES agents(id),
  stage               text NOT NULL,
  round               integer NOT NULL DEFAULT 0,
  snapshot_id         text NOT NULL REFERENCES data_snapshots(id),
  input_digest        text NOT NULL,
  output              jsonb NOT NULL DEFAULT '{}'::jsonb,
  supporting_evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
  opposing_evidence   jsonb NOT NULL DEFAULT '[]'::jsonb,
  data_query_ids      text[] NOT NULL DEFAULT '{}',
  token_in            integer NOT NULL DEFAULT 0,
  token_out           integer NOT NULL DEFAULT 0,
  token_cached        integer NOT NULL DEFAULT 0,
  token_reasoning     integer NOT NULL DEFAULT 0,
  cost_sgd            numeric(20,8) NOT NULL DEFAULT 0,
  latency_ms          integer,
  revision_of         uuid REFERENCES agent_analysis(id),
  created_at          timestamptz NOT NULL DEFAULT now(),
  UNIQUE (session_id, agent_id, stage, round)
);

CREATE TABLE IF NOT EXISTS debate_messages (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id uuid NOT NULL REFERENCES research_sessions(id) ON DELETE CASCADE,
  round      integer NOT NULL,
  from_agent text NOT NULL REFERENCES agents(id),
  to_agent   text,
  content    text NOT NULL,
  citations  jsonb NOT NULL DEFAULT '[]'::jsonb,
  is_dissent boolean NOT NULL DEFAULT false,
  compacted  boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS votes (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id      uuid NOT NULL REFERENCES research_sessions(id) ON DELETE CASCADE,
  agent_id        text NOT NULL REFERENCES agents(id),
  round           integer NOT NULL,
  decision        text NOT NULL
    CHECK (decision IN ('AGREE','DISAGREE','ABSTAIN','WAIT','NO_TRADE')),
  confidence      numeric(4,3) CHECK (confidence BETWEEN 0 AND 1),
  proposal_digest text NOT NULL,
  rationale       text,
  valid           boolean NOT NULL DEFAULT true,
  created_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (session_id, agent_id, round)
);

CREATE TABLE IF NOT EXISTS evidence_packages (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id      uuid NOT NULL REFERENCES research_sessions(id) ON DELETE CASCADE,
  snapshot_id     text NOT NULL REFERENCES data_snapshots(id),
  payload         jsonb NOT NULL,
  data_query_ids  text[] NOT NULL DEFAULT '{}',
  supporting_evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
  opposing_evidence   jsonb NOT NULL DEFAULT '[]'::jsonb,
  payload_digest  text NOT NULL,
  token_estimate  integer NOT NULL DEFAULT 0,
  created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_sessions_status
  ON research_sessions(status, started_at DESC);
CREATE INDEX IF NOT EXISTS ix_sessions_snapshot
  ON research_sessions(snapshot_id);
CREATE INDEX IF NOT EXISTS ix_analysis_session
  ON agent_analysis(session_id, stage, round);
CREATE INDEX IF NOT EXISTS ix_debate_session
  ON debate_messages(session_id, round, created_at);
CREATE INDEX IF NOT EXISTS ix_votes_session
  ON votes(session_id, round) WHERE valid;
CREATE INDEX IF NOT EXISTS ix_evidence_session
  ON evidence_packages(session_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 3. P2 保真扩展列（可空，兼容 001–009 已建表）
-- -----------------------------------------------------------------------------
ALTER TABLE research_sessions ADD COLUMN IF NOT EXISTS session_key text;
ALTER TABLE research_sessions ADD COLUMN IF NOT EXISTS source_status text;
ALTER TABLE research_sessions ADD COLUMN IF NOT EXISTS data_mode text;
ALTER TABLE research_sessions ADD COLUMN IF NOT EXISTS approval_version integer;
ALTER TABLE research_sessions ADD COLUMN IF NOT EXISTS proposal_hash text;

CREATE UNIQUE INDEX IF NOT EXISTS uq_research_session_key
  ON research_sessions(session_key) WHERE session_key IS NOT NULL;

ALTER TABLE votes ADD COLUMN IF NOT EXISTS original_decision text;
ALTER TABLE votes ADD COLUMN IF NOT EXISTS approval_version integer;
ALTER TABLE votes ADD COLUMN IF NOT EXISTS proposal_hash text;

COMMENT ON COLUMN research_sessions.source_status IS
  'JSON 原始运行态：COMPLETED / FAILED / BLOCKED；status 列只存决策态，两列不可混用';
COMMENT ON COLUMN votes.original_decision IS
  'JSON 原始票型：APPROVE / REJECT / WAIT；decision 列存映射到 CHECK 允许集的规范决策';
COMMENT ON COLUMN votes.approval_version IS
  '5/5 双字段一致契约之一；方案修订后递增，旧票 valid=false（应用层校验）';
COMMENT ON COLUMN votes.proposal_hash IS
  '5/5 双字段一致契约之二；与 proposal_digest 同源，保留原始列名便于对账';
