# Nightbrew 决策策略（OPA Rego v1 语法）
# 版本：nightbrew.decision.v1 —— 与 backend/app/decision/engine.py 的 POLICY_VERSION 绑定。
# 声明式策略是授权权威；Python 回退实现仅用于无 opa 二进制的云端测试。
# 【目标电脑验证】本文件未在本环境用 opa 二进制执行过，安装后必须跑 opa check + opa eval 验证。

package nightbrew.decision.v1

default allow := false

# 所需投票层：Hybrid 由付费层 5/5 决定，Free 由免费层 5/5 决定。
tier := "paid" if { input.mode == "HYBRID" }
tier := "free" if { input.mode == "FREE" }

relevant[v] if {
  some v in input.votes
  v.tier == tier
}

relevant_count := count([v | some v in input.votes; v.tier == tier])
approve_count := count([v |
  some v in input.votes
  v.tier == tier
  v.decision == "APPROVE"
  v.approval_version == input.approval_version
])
reject_count := count([v | some v in input.votes; v.tier == tier; v.decision != "APPROVE"])
unique_agents := count({v.agent_id | some v in input.votes; v.tier == tier})
unique_digests := count({v.proposal_digest | some v in input.votes; v.tier == tier})

unanimous if {
  relevant_count == input.required_approvers
  approve_count == input.required_approvers
  reject_count == 0
  unique_digests == 1
  unique_agents == relevant_count
}

protective[s] if {
  some s in {"TAKE PROFIT", "STOP LOSS", "EMERGENCY EXIT"}
  input.protective_action == s
}

# 优先级：CANCEL > 保护性动作 > Data Gate > 风险 > 数据有效性 > 过期 >
#         Live 授权 > 预算 > 投票门槛 > 方向。
# 注意：保护性止损/紧急撤离不等待 AI 投票，但仍受 CANCEL 约束。
result := {"status": "CANCEL", "reason": "DATA_GATE_CANCEL"} if {
  input.data_gate == "CANCEL"
} else := {"status": s, "reason": "RISK_PROTECTIVE_ACTION"} if {
  some s in protective
} else := {"status": "BLOCK", "reason": "DATA_GATE_BLOCK"} if {
  input.data_gate == "BLOCK"
} else := {"status": "WAIT", "reason": "DATA_GATE_WAIT"} if {
  input.data_gate == "WAIT"
} else := {"status": "BLOCK", "reason": "RISK_CHECK_FAILED"} if {
  input.risk_passed != true
} else := {"status": "BLOCK", "reason": "SNAPSHOT_INVALID"} if {
  input.snapshot_valid != true
} else := {"status": "CANCEL", "reason": "SIGNAL_EXPIRED"} if {
  input.signal_not_expired != true
} else := {"status": "BLOCK", "reason": "LIVE_NOT_AUTHORIZED"} if {
  input.account_type == "LIVE"
  input.live_authorized != true
} else := {"status": "BLOCK", "reason": "BUDGET_EXHAUSTED"} if {
  input.budget_ok != true
} else := {"status": "WAIT", "reason": "VOTES_INCOMPLETE"} if {
  relevant_count < input.required_approvers
} else := {"status": "NO TRADE", "reason": "NOT_UNANIMOUS"} if {
  reject_count > 0
} else := {"status": "BLOCK", "reason": "PROPOSAL_VERSION_DIVERGENCE"} if {
  unique_digests != 1
} else := {"status": "BLOCK", "reason": "STALE_APPROVAL"} if {
  count([v | some v in input.votes; v.tier == tier; v.approval_version != input.approval_version]) > 0
} else := {"status": "BLOCK", "reason": "DUPLICATE_AGENT_VOTES"} if {
  unique_agents != relevant_count
} else := {"status": "HOLD", "reason": "SIGNAL_HOLD"} if {
  input.direction == "HOLD"
} else := {"status": "BUY", "reason": "ALL_CONDITIONS_MET"} if {
  input.direction == "BUY"
  unanimous
} else := {"status": "SELL", "reason": "ALL_CONDITIONS_MET"} if {
  input.direction == "SELL"
  unanimous
} else := {"status": "NO TRADE", "reason": "UNANIMITY_NOT_MET"}

allow if {
  result.status == "BUY"
} else if {
  result.status == "SELL"
}
