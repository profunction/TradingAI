"""量化策略占位包（M11，Phase 4）。

Phase 1：仅定义职责边界，不生成任何策略信号或预期收益。

实现约束：
- Strategy Adapter 框架 + 市场状态分类；Hummingbot / OctoBot / Freqtrade / FreqAI / NFI
  统一通过 Adapter 接入，策略初始化时调用 disable_order_execution()。
- GPL/AGPL 项目一律 subprocess + 文件/HTTP 信号桥进程隔离，禁止复制源码进核心库。
- 预期净收益必须扣除手续费、滑点与其他成本；信号绑定 snapshot_id 并带 expires_at。
"""
