"""执行层占位包（中央 OMS，M10）。

Phase 1：仅定义职责边界；不接入任何交易所，不下任何单。

实现约束（架构边界 B1/B3）：
- 只有本包拥有下单权；AI 工具白名单中永远没有 place_order。
- OMS 只在 OPA 输出 BUY/SELL/TAKE PROFIT/STOP LOSS/EMERGENCY EXIT 时执行，
  并生成幂等键；保护性动作可由 Risk Engine 直接下发，事后记录为 AUTO_RISK_ACTION。
- Demo 与 Live 使用独立 OMS 实例、独立账户 ID（demo:*/live:*）、独立订单/仓位/风控表，
  资金路径无交叉引用；Live 默认锁定，需用户显式授权 + 二次确认。
- 禁止多个交易机器人共用一个真实账户造成重复下单。
"""
