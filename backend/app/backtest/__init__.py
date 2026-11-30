"""回测引擎占位包（M12，Phase 5）。

Phase 1：仅定义职责边界，不生成任何回测结果或虚构收益。

实现约束：
- 禁止 Look-Ahead Bias、Data Leakage 与 Overfitting；历史信号不得使用未来数据。
- 必须记录手续费、滑点、AI API 成本与分析延迟，净收益须扣除全部成本。
- GPL/AGPL 策略项目（Freqtrade / OctoBot / Hummingbot / NFI）一律 subprocess + 文件/HTTP
  信号桥进程隔离，禁止复制源码进核心库。
- 对比对象至少包含 Free AI、Hybrid AI、无 AI 量化策略、Buy and Hold、Cash Benchmark。
"""
