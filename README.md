# Nightbrew AI Trading Terminal

低成本、模块化、以资本保全为优先的 AI 加密货币量化交易终端，面向新加坡与马来西亚市场。

> 状态：**Phase 0 — 规划与架构设计阶段**
> 当前仓库仅包含需求与架构文档，尚无可执行系统。

## 架构原则（Cloud-First）

- 当前电脑仅负责云端开发管理与代码托管（GitHub）。
- 开发阶段不在当前电脑安装 Docker / Ollama / AI 模型或项目重依赖。
- 每完成一个阶段即 Commit + Push 到本仓库。
- 最终系统在另一台 Windows 电脑下载、一键安装并运行；硬件与模型测试在目标电脑执行。

## 关键文档

- [`MASTER_PROMPT.md`](MASTER_PROMPT.md) — 完整开发提示词（含 Cloud-First 修订版）

## 阶段路线图

| Phase | 内容 | 状态 |
| --- | --- | --- |
| Phase 1 | 开源项目调研、架构设计、数据中心与数据库设计、GUI 原型 | 进行中 |
| Phase 2 | Ollama + 5 个免费 AI + Free Mode | 未开始 |
| Phase 3 | LiteLLM + 5 个付费 AI + Hybrid Mode + 预算控制 | 未开始 |
| Phase 4 | 量化策略 + 决策引擎 + 风险引擎 + Demo Trading | 未开始 |
| Phase 5 | 回测、Free/Hybrid 对比、Token 与性能优化 | 未开始 |
| Phase 6 | 安全测试、交易所 API 验证、Live Trading（默认锁定） | 未开始 |

## 免责声明

本项目**不承诺任何盈利**。Live 真实交易默认锁定，须用户明确授权。AI 仅具备研究与投票权限，最终交易授权由独立决策与风险引擎决定。所有外部数据视为不可信内容。
