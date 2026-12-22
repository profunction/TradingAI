# Nightbrew AI Trading Terminal

低成本、模块化、以资本保全为优先的 AI 加密货币量化交易终端，面向新加坡与马来西亚市场。

当前源码包含本地网页终端、FastAPI 后端、公开行情和 Ollama 研究流程。终端在本机浏览器打开。

## 在 Windows 上打开终端

Windows x64 安装包 `NightbrewSetup.exe` 包含网页、API 和公开行情依赖，可从开始菜单启动 TradingAI。下载与校验步骤见[部署指南](docs/DEPLOYMENT.md#2-releases-下载安装无需懂-git)。安装包也会作为通过测试的 Windows Installer 工作流产物提供。

### 源码启动

安装 Git、Python 3.11+ 和 Node.js 20+ 后，在命令提示符运行以下命令。

```bat
git clone https://github.com/profunction/TradingAI.git
cd TradingAI
install.bat
cd frontend
npm ci
cd ..
start.bat
```

- 浏览器打开 `http://127.0.0.1:3000`。行情和 K 线分别在 `/market` 和 `/chart`，使用 CCXT 获取交易所的公开行情，依赖网络和地区可用性，无需 API Key 或 Ollama。
- 免费 AI 研究在 `/research`，需要在本机运行 Ollama 并准备 `.env` 中配置的 5 个模型。安装脚本会给出模型建议，模型由用户下载。会话的 PostgreSQL 审计归档需要数据库及迁移。
- 前端可以通过 `/api/health` 检查后端。环境变量、数据库和常见启动问题见[安装说明](docs/INSTALL.md)。

## 架构原则（Cloud-First）

- 当前电脑仅负责云端开发管理与代码托管（GitHub）。
- 开发阶段不在当前电脑安装 Docker / Ollama / AI 模型或项目重依赖。
- 每完成一个阶段即 Commit + Push 到本仓库。
- 最终系统在另一台 Windows 电脑下载、一键安装并运行；硬件与模型测试在目标电脑执行。

## 关键文档

- [`MASTER_PROMPT.md`](MASTER_PROMPT.md) — 完整开发提示词（含 Cloud-First 修订版）
- [`docs/OPEN_SOURCE_MAP.md`](docs/OPEN_SOURCE_MAP.md) — 已接入与待接入的组件
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — 源码部署与发布验收

## 阶段路线图

| Phase | 内容 | 状态 |
| --- | --- | --- |
| Phase 1 | 架构、数据与 GUI | 本地前后端与公开行情已接入 |
| Phase 2 | Ollama 与 Free Mode | 研究流程及归档已接入，取决于本机模型和数据库配置 |
| Phase 3 | LiteLLM 与 Hybrid Mode | 提供商探测与记账已接入，完整 Hybrid 流程待验证 |
| Phase 4 | 策略、决策、风控与 Demo | 已有模块与 API，端到端验收待完成 |
| Phase 5 | 回测与 Free/Hybrid 对比 | 已有回测模块，完整对比待验收 |
| Phase 6 | Windows 发布与 Live Trading | 源码启动优先，安装包待验收，Live 默认锁定 |

## 免责声明

本项目**不承诺任何盈利**。Live 真实交易默认锁定，须用户明确授权。AI 仅具备研究与投票权限，最终交易授权由独立决策与风险引擎决定。所有外部数据视为不可信内容。
