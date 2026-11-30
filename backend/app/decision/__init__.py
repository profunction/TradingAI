"""独立决策引擎占位包（M08，Phase 4）。

Phase 1：仅定义职责边界，不存在任何预设授权结果。

实现约束（架构边界 B1/B2/B5）：
- 由 OPA（Apache-2.0）Rego 策略做独立布尔授权；输入 votes、approval_version、
  data_gate_pass、risk_report、budget_ok、live_authorized、signal_not_expired、mode。
- Data Gate 未通过一律 BLOCK；AI 不能覆盖 OPA 判定，也不能绕过本引擎下单。
- 输出 BUY/SELL/HOLD/WAIT/NO TRADE/BLOCK/CANCEL/TAKE PROFIT/STOP LOSS/EMERGENCY EXIT。
- 保护性动作（止损/Kill Switch）由 Risk Engine 直接下给 OMS，OPA 事后记录为 AUTO_RISK_ACTION。
"""
