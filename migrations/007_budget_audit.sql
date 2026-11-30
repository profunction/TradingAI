-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 007
-- 文件：007_budget_audit.sql
-- 职责：成本、预算、审计与权限（DATABASE_SCHEMA.md §3.5）
--   model_rate_cards / api_usage / budget_ledger / budget_reservations /
--   audit_logs / users / roles / user_roles / rate_limit_counters
-- 依赖：004_research.sql（research_sessions / agents 外键）
-- 状态：仅为可执行规格，尚未执行。
-- 编码：UTF-8
-- =============================================================================

-- 费率卡：禁止硬编码永久价格。
-- 本迁移**不 INSERT 任何费率行**；费率由目标电脑按 provider / model_id /
-- effective_from 写入，并经 verified_by / verified_at / source_url 审计。
-- Budget Controller 必须读取 effective_from <= now() 的最新版本，
-- 不得把价格写死在代码或配置里。
CREATE TABLE model_rate_cards (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  provider             text NOT NULL,
  model_id             text NOT NULL,
  effective_from       timestamptz NOT NULL,
  input_per_1m_sgd     numeric(20,8) NOT NULL,
  output_per_1m_sgd    numeric(20,8) NOT NULL,
  cached_input_per_1m_sgd numeric(20,8) NOT NULL DEFAULT 0,
  reasoning_per_1m_sgd numeric(20,8),        -- NULL 表示按 output 计费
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
  call_status      text NOT NULL
    CHECK (call_status IN ('OK','ERROR','BUDGET_REJECTED')),
  called_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (request_id)
);
CREATE INDEX ix_api_usage_session ON api_usage(session_id, called_at);
CREATE INDEX ix_api_usage_time ON api_usage(called_at DESC);

-- 预算预留：每次付费调用前 SELECT ... FOR UPDATE 加行锁，防止并发超额。
-- version 用于乐观并发校验；LiteLLM 的 response_cost 是事后统计，
-- 不能替代调用前的预预留。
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

-- 工程补充表（任务清单要求，DATABASE_SCHEMA.md 未列出）：
-- 逐笔预留明细，便于对账 / 释放 / 超时回收，与 budget_ledger 行锁 + version 配合。
CREATE TABLE budget_reservations (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  ledger_id      bigint REFERENCES budget_ledger(id),
  scope          text NOT NULL CHECK (scope IN ('MONTH','DAY','MEETING')),
  period_start   timestamptz NOT NULL,
  mode           text NOT NULL CHECK (mode IN ('HYBRID','FREE')),
  request_id     text NOT NULL UNIQUE,
  amount_sgd     numeric(12,4) NOT NULL CHECK (amount_sgd > 0),
  status         text NOT NULL DEFAULT 'RESERVED'
    CHECK (status IN ('RESERVED','COMMITTED','RELEASED','EXPIRED')),
  version        integer NOT NULL DEFAULT 0,
  created_at     timestamptz NOT NULL DEFAULT now(),
  resolved_at    timestamptz
);
CREATE INDEX ix_reservation_status ON budget_reservations(status, created_at DESC);

-- 工程补充表（任务清单要求）：Function Calling 限流持久化。
-- 对应 DATA_CENTER.md §7.4：每研究会话 20 次/分钟、200 次/总。
-- CentralDataEngine._rate 为云端内存实现；目标电脑改为落库此表。
CREATE TABLE rate_limit_counters (
  session_id     uuid NOT NULL,
  window_start   timestamptz NOT NULL,
  minute_count   integer NOT NULL DEFAULT 0,
  total_count    integer NOT NULL DEFAULT 0,
  updated_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (session_id, window_start)
);

-- 追加写审计日志；应用角色不得 UPDATE / DELETE（验收 S09）。
CREATE TABLE audit_logs (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor_type  text NOT NULL
    CHECK (actor_type IN ('USER','AI_AGENT','SYSTEM','SCHEDULER')),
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
REVOKE UPDATE, DELETE ON audit_logs FROM PUBLIC;
-- 部署脚本创建实际应用角色（如 nb_app）后，必须再次执行：
-- REVOKE UPDATE, DELETE ON audit_logs FROM nb_app;
-- 并只授予业务表所需的最小权限。

-- 用户 / 角色 / 用户角色映射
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

-- 注意：本迁移只建表，**不预置 roles 行**。
-- 应用层 RBAC 的权威角色与权限定义见 backend/app/security/rbac.py
-- （含 KILL_SWITCH 等细粒度权限）。为避免双重来源冲突，角色初始化由
-- 部署脚本按应用层定义写入，不在 SQL 迁移里另造一套角色名。
