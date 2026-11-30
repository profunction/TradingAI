"""独立风险引擎占位包（M09，Phase 4）。

Phase 1：仅定义职责边界，不产生任何伪造的风险通过/拒绝结论。

实现约束（架构边界 B5）：
- 确定性 Python 规则 + 可配置参数表；默认 Spot Only、禁杠杆/期货/Martingale、
  单笔风险 0.5%、日损 1%、回撤 5%，并有最低流动性/点差/滑点与防重复下单限制。
- 输出 risk_report{pass, violations[]}，AI 无写权限、不得自行扩大风险限制。
- 止损、保护性平仓与 Kill Switch 是同步快速路径：Risk Engine → OMS 直接执行，
  不经过 LangGraph、不等待 AI 投票；OPA 事后记录为 AUTO_RISK_ACTION。
"""
