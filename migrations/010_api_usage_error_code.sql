-- 010: api_usage 增加 error_code 列
--
-- 背景：`call_status` 的 CHECK 只有 OK / ERROR / BUDGET_REJECTED 三态，无法区分
-- 「供应商没余额」与「网络超时」——两者对运维的含义完全不同，前者要充值、后者要重试。
-- 付费 AI 真实探测（/api/llm/probe）与后续 Hybrid 会议都依赖这个区分，因此把稳定的
-- 错误码单独存一列，不破坏原有约束（存量数据语义不变）。

ALTER TABLE api_usage ADD COLUMN IF NOT EXISTS error_code text;

COMMENT ON COLUMN api_usage.error_code IS
  '稳定错误码：NO_CREDIT / AUTH_FAILED / RATE_LIMITED / PROVIDER_UNAVAILABLE / TIMEOUT / ERROR；成功为 NULL';

CREATE INDEX IF NOT EXISTS ix_api_usage_error
  ON api_usage (error_code)
  WHERE error_code IS NOT NULL;
