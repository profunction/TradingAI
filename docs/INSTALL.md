# Nightbrew AI Trading Terminal — 安装说明（草稿）

> 状态：Phase 1 草稿。本文只描述安装流程与设计约束。
> `install.bat` / `start.bat` / `stop.bat` / `update.bat` / `uninstall.bat`
> 以及 GitHub Releases 一键安装包将在 **Phase 6** 补充。
>
> 当前仓库只有骨架与配置，**没有**真实行情、AI 研究或交易功能，
> 此阶段的安装仅用于验证基础设施能否启动。

## 0. 适用电脑

- 当前开发电脑：只做云端代码管理与 CI，**不要**安装 Docker / Ollama / AI 模型。
- 目标电脑：正式运行完整系统；Windows 10/11，建议 16GB RAM 起步、32GB 推荐，
  至少 100GB 可用磁盘。安装时自动检测 CPU / RAM / GPU / VRAM / 磁盘并选择合适模型（Phase 6）。

## 1. 前置条件（目标电脑，Phase 1 手动验证用）

- Git
- Python 3.11 或更高版本
- Node.js 20 或更高版本
- Docker Desktop（含 Docker Compose）

## 2. 获取代码

仓库为 Private，需要使用有权限的 GitHub 账号：

```bash
git clone https://github.com/profunction/TradingAI.git
cd TradingAI
git checkout main
```

## 3. 配置环境变量

```bash
# Windows Git Bash
cp .env.example .env
# 或用 PowerShell
# copy .env.example .env
```

然后编辑 `.env`：

- `POSTGRES_PASSWORD` / `GRAFANA_ADMIN_PASSWORD`：目标电脑上生成强随机密码。
- 交易所 API Key：**留空**。Phase 6 启用时也必须只开通「交易」权限，
  `EXCHANGE_API_CAN_WITHDRAW=false` 不得更改。
- 付费 AI Key：**留空**即不调用任何付费 API，云端费用为零。
- `LIVE_TRADING_ENABLED=false` 保持默认；Live 真实资金默认锁定。
- `.env` 已被 `.gitignore` 排除，**永不提交、永不发送给任何 AI**。

## 4. 启动基础设施（仅目标电脑）

```bash
docker compose up -d
docker compose ps              # 检查健康检查状态
```

可选：启用 Langfuse 记录 AI 调用（需在 `.env` 填 `LANGFUSE_NEXTAUTH_SECRET` / `LANGFUSE_SALT`）：

```bash
docker compose --profile observability up -d
```

端口默认只绑定 `127.0.0.1`：PostgreSQL 5432、Redis 6379、Prometheus 9090、
Grafana 3002、Langfuse 3001。前端开发服务器使用 3000。

## 5. 启动后端（Phase 1 验证）

```bash
python -m venv .venv
source .venv/Scripts/activate     # Windows Git Bash
python -m pip install -e '.[dev]'
uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

验证：

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/api/status
```

`/health` 默认只返回进程存活状态。如需真实探测 DB/Redis，
在 `.env` 设置 `HEALTH_CHECK_DEPENDENCIES=true`，不可用时返回 503。

## 6. 启动前端（Phase 1 验证）

```bash
cd frontend
npm ci
npm run dev
```

浏览器打开 `http://localhost:3000`。当前仅显示 Overview Dashboard 骨架占位，
**不显示任何行情数据**（禁止用虚构数据冒充真实数据）。

## 7. 运行测试

```bash
pytest
cd frontend && npm run build
```

CI（GitHub Actions）会自动执行 Ruff、pytest、前端 build 与 gitleaks 秘密扫描。

## 8. 技术边界（来自开源核查，安装时不可违背）

- Redis 固定 `redis:7.2-alpine`（BSD-3）；**禁止升级到 8.x**（三许可模式）。长期迁移 Valkey 时，应用侧统一使用 `REDIS_URL`，无需改代码。
- 专业 K 线使用 `tradingview/lightweight-charts`（Apache-2.0）；Wickline 是 Electron + 静态 JS 应用，没有 React 组件 / npm SDK，不能作为前端框架嵌入。
- LiteLLM 仅使用主许可目录（MIT），不启用 `litellm/enterprise/`；Langfuse 仅使用主目录（MIT Expat），不启用 `ee/` 与 `web/src/ee/`。
- AI 工具白名单中没有下单接口；下单权只在 OMS。止损与 Kill Switch 走不等待 AI 投票的快速路径。
- Bridge 类 GPL/AGPL 策略项目（Freqtrade / OctoBot / Hummingbot / NFI）以子进程 + 文件/HTTP 信号桥隔离，不复制源码进核心库。

## 9. Phase 6 将补充

- 硬件检测与本地模型选择。
- `install.bat` / `start.bat` / `stop.bat` / `update.bat` / `uninstall.bat`。
- GitHub Actions 构建 Windows 安装包并发布到 GitHub Releases（含 SHA256 与更新日志）。
- 更新前自动备份数据库与配置。
- 交易所 API 接入验证与 Live 授权流程（Live 默认锁定）。

## 10. 安全与免责声明

- 禁止将 API Key、密码、真实资金账户资料或大型模型文件上传 GitHub。
- 禁止在当前开发电脑安装依赖、Docker、Ollama 或下载大型模型。
- 未经授权不得调用付费 API 或启动真实交易。
- 本项目**不承诺任何盈利**；资本保全与证据化决策优先于交易频率。
