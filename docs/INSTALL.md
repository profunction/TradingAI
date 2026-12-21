# Nightbrew AI Trading Terminal — 源码安装

Windows 可以先按 [README](../README.md#在-windows-上打开终端) 使用源码脚本。
下面是手动安装流程。浏览公开行情所需的 `exchange` 依赖已包含在 `install.bat` 中，
Docker 用于本地数据库等基础设施，Ollama 用于免费 AI 研究。

## 0. 适用电脑

- 当前开发电脑：只做云端代码管理与 CI，**不要**安装 Docker / Ollama / AI 模型。
- 目标电脑：正式运行完整系统；Windows 10/11，建议 16GB RAM 起步、32GB 推荐，
  至少 100GB 可用磁盘。安装时自动检测 CPU / RAM / GPU / VRAM / 磁盘并选择合适模型（Phase 6）。

## 1. 前置条件

- Git
- Python 3.11 或更高版本
- Node.js 20 或更高版本
- Docker Desktop（含 Docker Compose，仅需数据库等基础设施时安装）

## 2. 获取代码

先克隆公开仓库并切换到主分支。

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

## 5. 启动后端

```bash
python -m venv .venv
source .venv/Scripts/activate     # Windows Git Bash
python -m pip install -e '.[dev,exchange]'
uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

验证：

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/api/status
```

`/health` 默认只返回进程存活状态。如需真实探测 DB/Redis，
在 `.env` 设置 `HEALTH_CHECK_DEPENDENCIES=true`，不可用时返回 503。

## 6. 启动前端

```bash
cd frontend
npm ci
npm run dev -- --hostname 127.0.0.1 --port 3000
```

浏览器打开 `http://127.0.0.1:3000`。`/market` 显示公开报价，`/chart` 显示公开 K 线。
如果行情请求失败，页面会显示数据源报错。`/research` 需要 Ollama 和配置好的本地模型。

## 7. 运行测试

```bash
pytest
cd frontend && npm run build
```

CI（GitHub Actions）会自动执行 Ruff、pytest、前端 build 与 gitleaks 秘密扫描。

## 8. 技术边界（来自开源核查，安装时不可违背）

- Redis 固定 `redis:7.2-alpine`（BSD-3）；**禁止升级到 8.x**（三许可模式）。长期迁移 Valkey 时，应用侧统一使用 `REDIS_URL`，无需改代码。
- 专业 K 线使用 KLineChart（Apache-2.0）；Wickline 是 Electron + 静态 JS 应用，没有 React 组件 / npm SDK，不能作为前端框架嵌入。
- LiteLLM 仅使用主许可目录（MIT），不启用 `litellm/enterprise/`；Langfuse 仅使用主目录（MIT Expat），不启用 `ee/` 与 `web/src/ee/`。
- AI 工具白名单中没有下单接口；下单权只在 OMS。止损与 Kill Switch 走不等待 AI 投票的快速路径。
- Bridge 类 GPL/AGPL 策略项目（Freqtrade / OctoBot / Hummingbot / NFI）以子进程 + 文件/HTTP 信号桥隔离，不复制源码进核心库。

## 9. Phase 6 将补充

- 验收现有硬件检测、部署脚本和备份流程。
- 验收并发布 Windows 安装包（含 SHA256 与更新日志）。
- 验证交易所账户 API 与 Live 授权流程（Live 默认锁定）。

## 10. 安全与免责声明

- 禁止将 API Key、密码、真实资金账户资料或大型模型文件上传 GitHub。
- 禁止在当前开发电脑安装依赖、Docker、Ollama 或下载大型模型。
- 未经授权不得调用付费 API 或启动真实交易。
- 本项目**不承诺任何盈利**；资本保全与证据化决策优先于交易频率。
