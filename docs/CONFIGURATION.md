# Nightbrew AI Trading Terminal — 配置指南

> 版本：v1.0（对应仓库当前 `main`） | 日期：2026-11-30 | 作者：data-analyst（范数）
>
> **状态声明**：本文逐项核对 `.env.example`、`backend/app/config.py`、`docker-compose.yml`、
> `backend/app/budget/controller.py`、`backend/app/risk/engine.py`、
> `backend/app/data/gate.py`、`frontend/lib/i18n.tsx`、`frontend/lib/theme-init.ts`
> 与 `backend/app/llm/cloud_adapter.py` 的**当前代码事实**。
> 本机为云端开发环境，**未安装 pydantic / pydantic-settings / fastapi，
> 未启动任何服务，也未做任何真实连通验证**；本文描述的是「代码怎么读配置」，
> 不是「已经跑通」。目标电脑的实际验证见 `docs/INSTALL.md` 与 `docs/DEPLOYMENT.md`。
> 本文不修改 `.env.example`；模板已补齐 10 个模型 ID 变量（§9.2 对齐项 #1 已修复），
> 数量口径按当前代码实测，文末 §9.3 保留未验证项。

---

## 1. 配置从哪里来

```
环境变量（进程级，最高优先级）
        ↓ 覆盖
项目根目录 .env 文件（由 .env.example 复制）
        ↓ 覆盖
backend/app/config.py 的 Settings 字段默认值
```

| 行为 | 实现 | 影响 |
| --- | --- | --- |
| 读取 .env | `SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")` | `.env` 必须放在**项目根目录**（进程 CWD） |
| 大小写 | `case_sensitive=False` | `POSTGRES_HOST` 与 `postgres_host` 等价 |
| 未知键 | `extra="ignore"` | 写错变量名**不会报错**，会被静默忽略（见 §8 排错） |
| 进程内单例 | `@lru_cache get_settings()` | **修改 `.env` 后必须重启后端进程**，热改不生效 |
| 密钥 | 全部无默认值（空字符串） | 留空 = 该能力未配置 / 保持关闭；不打印、不记录 |
| 连接串派生 | `sqlalchemy_url` / `redis_connection_url` 两个 property | 不对外暴露，避免日志泄露密码；密码用 `quote_plus` 编码 |

**配置优先级细节**：

- `DATABASE_URL` 非空时**覆盖** `POSTGRES_HOST/PORT/DB/USER/PASSWORD` 明细。
- `REDIS_URL` 非空时**覆盖** `REDIS_HOST/PORT/DB/PASSWORD` 明细。
  将来迁 Valkey 沿用同一变量名，无需改代码。
- `/health` 默认只报告进程存活；`HEALTH_CHECK_DEPENDENCIES=true` 才真实连接 DB/Redis。

---

## 2. 快速开始（目标电脑）

```bat
copy .env.example .env
:: 只改你自己的值；不要把 .env 提交 Git、发给任何人或任何 AI
docker compose up -d
start.bat
```

```bash
# 等价的手动启动（Git Bash / Linux）
cp .env.example .env
docker compose up -d
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
curl http://127.0.0.1:8000/api/status
```

**首次必须处理**：

1. `POSTGRES_PASSWORD`、`GRAFANA_ADMIN_PASSWORD`：生成强随机密码，不要用示例值。
2. 所有 `*_API_KEY` / `*_API_SECRET` / `*_PASSPHRASE`：**留空**即完全不接入。
3. `LIVE_TRADING_ENABLED=false`、`AUTO_TOPUP_ENABLED=false`、
   `EXCHANGE_API_CAN_WITHDRAW=false` 保持默认，**不得修改**。
4. 若启用 Free Mode，确认 §5 的 5 个 `OLLAMA_MODEL_*` 指向已在目标电脑 `ollama pull` 过的官方 tag（模板已给可拉取默认值，但填了变量 ≠ 模型已下载）。
5. `.env` 已被 `.gitignore` 排除；备份目录同样含敏感信息，不得进 Git。

---

## 3. 数量口径（重要澄清）

| 口径 | 数量 | 说明 |
| --- | --- | --- |
| `.env.example` 中的配置键 | **60** | 本文 §4（50 项）+ §5（10 项）逐项说明 |
| `backend/app/config.py` 的 `Settings` 字段 | **46** | 与任务描述中「46 个字段」对应；46 个字段在模板中**均有同名键**（已脚本校验） |
| 仅 docker-compose 服务使用、应用不读取 | **4** | `LANGFUSE_NEXTAUTH_SECRET`、`LANGFUSE_SALT`、`GRAFANA_ADMIN_USER`、`GRAFANA_ADMIN_PASSWORD` |
| 模板已列出但 `Settings` **未声明**的模型 ID 变量 | **10** | 5 个 `OLLAMA_MODEL_*` + 5 个 `MODEL_*`，见 §5；由代码经 `os.environ` 显式读取 |

> 因此「46」与「60」不是矛盾：**60 = 46（Settings 字段）+ 4（容器专用）+ 10（模型 ID 变量）**，
> 已用脚本对当前 `.env.example` 与 `config.py` 实测校验，三者之和严格等于 60。
> `Settings` 配置了 `extra="ignore"`：4 个容器键与 10 个模型 ID 变量都不属于 `Settings` 字段，
> 前者被安全忽略，后者由 `local_adapter.py` / `cloud_adapter.py` 直接读环境变量，不受 `extra` 影响。
> 模板补齐前 §5 曾是「模板缺口」，#15 落地 / 主理人裁决后已修复（见 §9.2 对齐项 #1）。

---

## 4. 逐项配置说明（50 项：46 个 `Settings` 字段 + 4 个容器专用键）

「敏感」列：值为 `是` 表示密钥/密码/凭据，**禁止写进仓库、日志、AI 对话或截图**。
另外 10 个模型 ID 变量已补进 `.env.example`（模板合计 60 键），但不是 `Settings` 字段，
统一在 §5 逐项说明；§4 + §5 合计覆盖模板全部 60 键。

### 4.1 应用基础（6 项，全部进入 `Settings`）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `APP_NAME` | `str` / `Nightbrew AI Trading Terminal` | 否 | 应用显示名 |
| `ENVIRONMENT` | `str` / `development` | 否 | `development` \| `staging` \| `production`；当前仅作标记 |
| `LOG_LEVEL` | `str` / `INFO` | 否 | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` |
| `PHASE` | `int` / `1` | 否 | 骨架阶段标记，`/api/status.phase` 返回 |
| `STAGE` | `str` / `skeleton` | 否 | 骨架阶段标记，`/api/status.stage` 返回 |
| `CORS_ORIGINS` | `str` / `http://localhost:3000` | 否 | 逗号分隔的允许来源；`main.py` 按逗号切分，**不使用通配符**。`allow_headers` 已含 `X-Role`（#15 后修复，见 `API.md` §1），但仍非真实身份认证 |

### 4.2 数据库 / TimescaleDB（7 项，全部进入 `Settings`）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `POSTGRES_HOST` | `str` / `localhost` | 否 | 目标电脑本地；compose 只绑定 `127.0.0.1` |
| `POSTGRES_PORT` | `int` / `5432` | 否 | 宿主映射端口 |
| `POSTGRES_DB` | `str` / `nightbrew` | 否 | 数据库名 |
| `POSTGRES_USER` | `str` / `nightbrew` | 否 | 数据库用户 |
| `POSTGRES_PASSWORD` | `str` / 空 | **是** | 留空 = 未配置；目标电脑生成强随机密码 |
| `DATABASE_URL` | `str` / 空 | **是** | 非空即覆盖上面明细；形如 `postgresql+psycopg2://user:pass@host:5432/nightbrew` |
| `TIMESCALE_ENABLED` | `bool` / `true` | 否 | 时序数据使用 hypertable。镜像 `timescale/timescaledb:2.16.0-pg16` 含 `tsl/`（Timescale License），需 legal-advisor 复核；若不可用按 `DATABASE_SCHEMA.md` §5.1 降级为原生 PG `RANGE(time)` 分区 + 保留策略 + 普通物化表 |

### 4.3 Redis / Valkey（5 项，全部进入 `Settings`）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `REDIS_URL` | `str` / 空 | **是** | 非空即覆盖下面明细；统一变量名，将来切 Valkey 不改代码 |
| `REDIS_HOST` | `str` / `localhost` | 否 | 仅当 `REDIS_URL` 为空时使用 |
| `REDIS_PORT` | `int` / `6379` | 否 | 宿主映射端口 |
| `REDIS_DB` | `int` / `0` | 否 | 逻辑库编号 |
| `REDIS_PASSWORD` | `str` / 空 | **是** | 留空 = 未配置 |

> **许可红线**：compose 固定 `redis:7.2-alpine`（BSD-3-Clause，合规）。
> Redis 8+ 改为 RSALv2 / SSPLv1 / AGPLv3 三许可，**禁止升级**。

### 4.4 健康检查（2 项，全部进入 `Settings`）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `HEALTH_CHECK_DEPENDENCIES` | `bool` / `false` | 否 | 默认 `/health` 只报进程存活；`true` 时真实执行 DB `SELECT 1` + Redis `PING`，任一失败返回 503 |
| `DEPENDENCY_CHECK_TIMEOUT_SECONDS` | `float` / `0.5` | 否 | DB/Redis 探测超时；失败只返回异常类型名，不泄露连接串 |

### 4.5 交易所 API（5 项，全部进入 `Settings`）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `EXCHANGE_ID` | `str` / `okx` | 否 | `okx` \| `coinbase` \| `kraken` \| `binance` \| `luno` 等；未实测前只是候选 |
| `EXCHANGE_API_KEY` | `str` / 空 | **是** | 留空 = 不接入；**仅交易权限，严禁提现** |
| `EXCHANGE_API_SECRET` | `str` / 空 | **是** | 同上 |
| `EXCHANGE_API_PASSPHRASE` | `str` / 空 | **是** | 部分交易所需要 |
| `EXCHANGE_API_CAN_WITHDRAW` | `bool` / `false` | 否 | **必须恒为 `false`**；`Field` 描述明确「AI 不得修改此值」 |

> 注意：`backend/app/execution/exchange_bridge.py` 的 `ExchangeConfig` 默认
> `api_key_env` / `api_secret_env` / `passphrase_env` 都为空字符串，由**调用方显式传入
> 环境变量名**。也就是说 `.env.example` 里的 `EXCHANGE_API_KEY` 等键目前只是「约定名」，
> 尚未与 `ExchangeConfig` 完成接线（见 §5.3 与 §9.2 对齐项 #2）。

### 4.6 付费 AI Key（5 项，全部进入 `Settings`）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `OPENAI_API_KEY` | `str` / 空 | **是** | 留空 = 不调用该付费 API |
| `ANTHROPIC_API_KEY` | `str` / 空 | **是** | 同上 |
| `GOOGLE_API_KEY` | `str` / 空 | **是** | 同上 |
| `DEEPSEEK_API_KEY` | `str` / 空 | **是** | 同上 |
| `QWEN_API_KEY` | `str` / 空 | **是** | 同上 |

`backend/app/llm/cloud_adapter.py` 的 5 个 `PaidModelSlot` 与上述键一一对应，
**每次调用时**从环境变量读取密钥（不存对象属性、不写日志、不进 `repr`）。
LiteLLM 只用主许可目录（MIT），**禁止启用 `litellm/enterprise/`**。

### 4.7 本地免费 AI（1 项，进入 `Settings`）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `OLLAMA_BASE_URL` | `str` / `http://localhost:11434` | 否 | Ollama 本地 HTTP 地址；模型由用户按硬件检测结果手动 `ollama pull`，**本项目不自动下载模型** |

### 4.8 AI 模式与资金模式（4 项，全部进入 `Settings`）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `AI_MODE` | `str` / `free` | 否 | `free`（5 个本地免费 AI，S$0 API 成本）\| `hybrid`（+5 个付费 AI 审核） |
| `MODEL_PROVIDER` | `str` / `ollama` | 否 | `ollama` \| `litellm`；切换需用户明确授权 |
| `PAPER_TRADING_ENABLED` | `bool` / `true` | 否 | Demo 模拟资金默认开启；报价仍须来自已验证快照 |
| `LIVE_TRADING_ENABLED` | `bool` / `false` | 否 | **Live 真实资金默认锁定**；仅用户显式授权后可开启，且仍需 `LiveAccount.enable()` 双重条件 |

### 4.9 预算控制（7 项，全部进入 `Settings`；币种 SGD）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `BUDGET_MONTHLY_SGD` | `float` / `15.0` | 否 | 每月上限 S$15 |
| `BUDGET_DAILY_SGD` | `float` / `0.50` | 否 | 每日上限 S$0.50 |
| `BUDGET_PER_MEETING_SGD` | `float` / `0.10` | 否 | 每次会议上限 S$0.10 |
| `MAX_PAID_MEETINGS_PER_DAY` | `int` / `5` | 否 | 每日最多 5 次付费会议 |
| `MAX_DEBATE_ROUNDS` | `int` / `3` | 否 | 每次会议最多 3 轮讨论 |
| `BUDGET_ALERT_THRESHOLD` | `float` / `0.80` | 否 | 使用率 80% 预警 |
| `AUTO_TOPUP_ENABLED` | `bool` / `false` | 否 | **强制关闭**：即使配置为 `true`，`BudgetLimits.__post_init__` 也会改回 `false` 并置 `auto_topup_blocked=True` 留痕 |

`BudgetLimits.from_settings()` 用 `getattr` 从任意同名属性对象构造（不 import `config`，
避免纯标准库环境依赖 pydantic）。其余内建默认值：
`reservation_ttl_seconds=300`（预留 5 分钟过期）。

**预算耗尽时的确定性行为**（`authorization_effect()`，AI 不可覆盖）：

| 行为 | 是否允许 |
| --- | --- |
| 新付费 API 调用 | 否 |
| 免费 AI 继续监控 | 是 |
| Hybrid 新交易授权 | 暂停 |
| 止盈 / 止损 / 紧急撤离 | 是（不依赖 AI 投票与预算） |
| 自动从 Hybrid Live 降级 Free Live | **永远否** |

**费率不是配置项**：`model_rate_cards` 按 `effective_from <= called_at ORDER BY
effective_from DESC LIMIT 1` 动态取价；缺费率卡抛 `RateCardMissing`，
**禁止 fallback 到硬编码价格**。LiteLLM `response_cost` 只是事后核对，
必须在调用前 `reserve_call()` 预留额度并用 `budget_ledger` 行锁 / `version` 防并发超额。

### 4.10 Langfuse 可观测性（6 项：4 进 `Settings`，2 仅容器使用）

| 变量 | 类型 / 默认值 | 敏感 | 读取方 |
| --- | --- | --- | --- |
| `LANGFUSE_ENABLED` | `bool` / `false` | 否 | `Settings` |
| `LANGFUSE_HOST` | `str` / `http://localhost:3000` | 否 | `Settings` + compose `NEXTAUTH_URL` |
| `LANGFUSE_PUBLIC_KEY` | `str` / 空 | **是** | `Settings` |
| `LANGFUSE_SECRET_KEY` | `str` / 空 | **是** | `Settings` |
| `LANGFUSE_NEXTAUTH_SECRET` | `str` / 空 | **是** | **仅 compose** → 容器 `NEXTAUTH_SECRET` |
| `LANGFUSE_SALT` | `str` / 空 | **是** | **仅 compose** → 容器 `SALT` |

启用方式：`docker compose --profile observability up -d`。
Langfuse 容器映射 `127.0.0.1:3001:3000`；`LANGFUSE_HOST` 默认 3000 与前端开发服务器冲突时，
请调整前端到 3100 或改映射。Langfuse 只用主目录（MIT Expat），
**不得启用 `ee/` 与 `web/src/ee/`**。

### 4.11 Grafana（2 项：均仅容器使用）

| 变量 | 类型 / 默认值 | 敏感 | 说明 |
| --- | --- | --- | --- |
| `GRAFANA_ADMIN_USER` | `str` / `admin` | 否 | 仅 compose → `GF_SECURITY_ADMIN_USER` |
| `GRAFANA_ADMIN_PASSWORD` | `str` / 空 | **是** | 仅 compose → `GF_SECURITY_ADMIN_PASSWORD`；留空 = 未配置，目标电脑生成强随机密码 |

Grafana 映射 `127.0.0.1:3002:3000`；`GF_USERS_ALLOW_SIGN_UP="false"`。
**禁止使用默认 admin/admin 暴露到公网**。

### 4.12 端口总表（来自 compose / start.bat / INSTALL.md）

| 服务 | 绑定 | 端口 |
| --- | --- | --- |
| 后端 FastAPI | `127.0.0.1` | 8000 |
| 前端 Next.js | `127.0.0.1` | 3000 |
| PostgreSQL + TimescaleDB | `127.0.0.1` | 5432 |
| Redis 7.2 | `127.0.0.1` | 6379 |
| Prometheus | `127.0.0.1` | 9090 |
| Grafana | `127.0.0.1` | 3002 |
| Langfuse | `127.0.0.1` | 3001 |

---

## 5. 模板已列出但 `Settings` 未声明的模型 ID 变量（10 项）

以下 10 个变量**已补进 `.env.example`**（§9.2 对齐项 #1 已修复，模板由 50 键增至 60 键），
但它们不是 `Settings` 字段：`local_adapter.py` / `cloud_adapter.py` 经 `os.environ` 显式读取，
`Settings(extra="ignore")` 不影响它们。免费模型默认值均为 Ollama 官方库真实 tag
（registry manifest 实测返回 200，官方默认即 Q4_K_M 4-bit 量化），可按硬件档位替换；
**但填了变量不等于模型已下载：仍必须在目标电脑执行 `ollama pull`，且不代表已连通 / 已定价**。

### 5.1 免费本地模型 ID（5 个，模板已给官方可拉取 tag，**缺失即报错**）

`backend/app/agents/local_adapter.py` 的 `FREE_MODEL_ENV_VARS`：

| 变量名 | 槽位 | 模板默认 tag |
| --- | --- | --- |
| `OLLAMA_MODEL_QWEN` | `qwen` | `qwen2.5:7b` |
| `OLLAMA_MODEL_DEEPSEEK_R1` | `deepseek_r1` | `deepseek-r1:7b` |
| `OLLAMA_MODEL_LLAMA` | `llama` | `llama3.1:8b` |
| `OLLAMA_MODEL_MISTRAL` | `mistral` | `mistral:7b` |
| `OLLAMA_MODEL_GEMMA` | `gemma` | `gemma2:9b`（官方无 `gemma2:7b`） |

`load_free_model_ids()` 在任一缺失时抛
`RuntimeError("未配置本地模型名（不硬编码版本）：...")`。
值由用户在目标电脑按 `scripts/detect_hardware.py` 的档位建议自行填写并 `ollama pull`，
**代码不写死版本，也不自动下载模型**；5 个槽位必须保持不同模型家族，
禁止全部指向同一模型（会降低独立分析的抗相关性）。

> **加载链路（易踩坑）**：这 10 个模型 ID 不是 `Settings` 字段，由 `os.environ` 直接读取。
> `config.py::ensure_dotenv_loaded()` 在 `get_settings()` 与 `load_free_model_ids()` 中
> 调用 `load_dotenv(override=False)`，把项目根 `.env` 注入 `os.environ`；
> 进程已有的真实环境变量优先，不被 `.env` 覆盖。若启动进程的工作目录不是项目根，
> `.env` 不会被找到，仍会报「未配置本地模型名」（`start.bat` 已 `cd /d %~dp0..`）。
> 生产装配入口 `build_free_agents()` 据此构造 5 个 `OllamaAgent` 并强制 5 个不同模型家族；
> 装配过程不调用模型、不 import `ollama`、不下载模型。

#### 5.1.1 硬件档位与标签建议（2026-11-30 修复）

`scripts/detect_hardware.py` 按 RAM / VRAM / 磁盘判定 `MINIMAL` / `SMALL_4BIT_SEQUENTIAL` /
`MEDIUM_4BIT` / `LARGE_GPU`。此前脚本判定 MINIMAL 却仍照抄标准档 7b/9b 标签推荐，
低内存机器装完跑不动；现已按档位输出：MINIMAL 读取 `.env.example` 中 MINIMAL 注释块的
3B 级标签，其余档位仍以 `.env.example` 当前生效值为单一来源。**档位只决定建议 pull 什么，
运行时 5 个模型始终以目标电脑 `.env` 为准。**

| 槽位 | MINIMAL 档标签 | 说明 |
| --- | --- | --- |
| `OLLAMA_MODEL_QWEN` | `qwen2.5:3b` | 非 thinking 模型，输出稳定 |
| `OLLAMA_MODEL_DEEPSEEK_R1` | `deepseek-r1:1.5b` | R1 家族最小 |
| `OLLAMA_MODEL_LLAMA` | `llama3.2:3b` | — |
| `OLLAMA_MODEL_MISTRAL` | `mistral:7b` | 该家族最小官方模型，无 3B 版 |
| `OLLAMA_MODEL_GEMMA` | `gemma2:2b` | — |

5 个标签均经 Ollama 官方 registry manifest 验证返回 200，且仍是 5 个不同家族。
本机（15.5GB RAM / CPU Only）判定 MINIMAL，`.env` 已切到该档；`qwen3:14b` 单独加载后
RAM 仅剩 0.4GB，无法与 GUI / 后端共存。目标电脑按自身检测结果换回标准档或 14b 档，
**换档必须同步 `ollama pull`**。

> **thinking 模型注意**：qwen3 / deepseek-r1 会把推理过程写入 `message.thinking` /
> `message.reasoning`，`message.content` 可能为空（尤其 `num_predict` 偏小时被截断）。
> `local_adapter.py::_extract_content()` 已在 content 为空时回退到思考文本，避免该 Agent
> 六阶段静默拿到空结论；回退内容仍属不可信模型输出，由 `wrap_untrusted` 隔离。
> 这不保证模型一定输出合规 JSON，投票退化为 `WAIT` 属真实模型行为，须如实呈现，
> 禁止伪造 `APPROVE`。

### 5.2 付费模型 ID（5 个，可选，缺失用可覆盖默认值）

`backend/app/llm/cloud_adapter.py` 的 `PAID_MODEL_SLOTS`：`resolve_model_id()`
从环境变量读取，未设置时用默认标识（**默认值只是标识占位，不是价格**）。

| 变量名 | 默认模型标识 | 对应 Key |
| --- | --- | --- |
| `MODEL_OPENAI_GPT` | `openai/gpt-4o-mini` | `OPENAI_API_KEY` |
| `MODEL_ANTHROPIC_CLAUDE` | `anthropic/claude-3-5-haiku-latest` | `ANTHROPIC_API_KEY` |
| `MODEL_GOOGLE_GEMINI` | `gemini/gemini-1.5-flash` | `GOOGLE_API_KEY` |
| `MODEL_DEEPSEEK` | `deepseek/deepseek-chat` | `DEEPSEEK_API_KEY` |
| `MODEL_QWEN` | `openai/qwen-plus` | `QWEN_API_KEY` |

### 5.3 仍需接线的项（非模板缺口）

- **加密主密钥**：`backend/app/security/crypto.py` 的 `FernetBackend(key_env)` /
  `AesGcmBackend(key_env)` 由调用方传入环境变量名，缺失时明确抛 `CryptoError`，
  **禁止使用默认密钥**。Fernet 需 URL-safe base64 32 字节；AES-GCM 需 base64 编码 32 字节。
  目前没有约定的固定变量名，需在目标电脑部署时确定并写入 `.env`（不进仓库）。
- **交易所凭据变量名**：`ExchangeConfig` 的 `api_key_env` / `api_secret_env` /
  `passphrase_env` 默认空，需由组装层显式指向 `EXCHANGE_API_KEY` 等键。
- **`data/adapters.py`**：`AdapterConfig.credential_env_names()` 同样按变量名读取，
  不保存密钥值。

---

## 6. 不在 `.env` 中的配置（代码默认值 / 前端偏好）

### 6.1 风险阈值（`backend/app/risk/engine.py` `RiskLimits`）

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `max_trade_risk_pct` | `0.005` | 单笔风险 0.5% |
| `max_daily_loss_pct` | `0.01` | 日损 1% |
| `max_drawdown_pct` | `0.05` | 最大回撤 5% |
| `max_position_pct` | `0.20` | 单品种名义仓位上限 |
| `min_liquidity_usd` | `5000` | 最低流动性 |
| `max_spread_bps` | `25` | 最大点差（基点） |
| `max_slippage_bps` | `30` | 最大滑点（基点） |
| `max_open_positions` | `10` | 最大持仓品种数 |

- 通过 `RiskEngine(RiskLimits(...))` 注入，**全部可配置**；AI 没有修改权限。
- 当前 `.env.example` **没有**这些阈值，也没有对应环境变量。
- ⚠️ **口径不一致（需对齐）**：`backend/app/data/gate.py` 的 `GateThresholds` 使用
  `max_spread_pct=0.5`（百分比）与 `min_liquidity_usd=10000`，
  与 `RiskLimits` 的 `max_spread_bps=25` / `min_liquidity_usd=5000` **单位和数值都不同**。
  两处都是「拒绝新授权」的门禁，建议统一单位与阈值后再上生产（见 §9）。

### 6.2 Data Gate 阈值（`backend/app/data/gate.py` `GateThresholds`）

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `price_warn_ms` / `price_block_ms` | 5000 / 10000 | 价格 5s WAIT、>10s BLOCK |
| `book_warn_ms` / `book_block_ms` | 3000 / 5000 | 盘口 3s WAIT、>5s BLOCK |
| `fx_warn_ms` / `fx_block_ms` | 900000 / 1800000 | FX 15min WAIT、30min BLOCK |
| `clock_warn_ms` / `clock_suspect_ms` / `clock_block_ms` | 250 / 1000 / 5000 | 时钟 <250ms OK，250–1000ms WAIT，≥1s STALE 阻断，>5s 硬阻断 |
| `min_sources_for_live` | 2 | Live 至少 2 个独立源 |
| `revalidation_threshold_pct` | 0.3 | 现价偏离 >0.3% 触发重开快照 |

### 6.3 三语言 / 双主题（前端 localStorage，**不是 .env**）

| 项 | 当前事实 | 位置 |
| --- | --- | --- |
| 语言 | `en` / `zh` / `ms`（English / 简体中文 / Bahasa Melayu） | `frontend/lib/i18n.tsx` `LOCALES` |
| 语言持久化键 | `nightbrew-locale` | `LOCALE_STORAGE_KEY` |
| 主题 | `light` / `dark`，**默认 dark**，Tailwind `.dark` class | `frontend/lib/theme.tsx` |
| 主题持久化键 | `nightbrew-theme` | `frontend/lib/theme-init.ts` `THEME_STORAGE_KEY` |
| 防闪烁 | hydration 前同步脚本 `THEME_INIT_SCRIPT` | `frontend/lib/theme-init.ts` |

- 这些是浏览器本地偏好，缺译时回退英文（`Partial` 字典），不请求网络、不生成数据。
- GUI 十五页面 / 图表 / i18n 已由任务 #14 / #17 完成（TaskList 均为 `completed`），
  但**页面存在不等于后端端点已就绪或数据源已连接**，不得据此宣称行情 / Live 可用。
- 环境变量 `CORS_ORIGINS` 影响前端能否跨域访问后端；`allow_headers` 已含 `X-Role`
  （见 `API.md` §1），真实浏览器联调仍未验证。

---

## 7. 配置场景（操作食谱）

### 7.1 Free Mode 零成本（默认，推荐起步）

```dotenv
AI_MODE=free
MODEL_PROVIDER=ollama
PAPER_TRADING_ENABLED=true
LIVE_TRADING_ENABLED=false
# 5 个付费 AI Key 全部留空
```

- 付费 API 调用必拒；`BudgetController.reserve_call(amount>0, mode="FREE")` 返回拒绝。
- 需补齐 §5.1 的 5 个 `OLLAMA_MODEL_*`，否则 `load_free_model_ids()` 报错。
- 费用恒为 S$0；`METRICS.md` 要求 Free Mode 的付费成本口径恒为 0。

### 7.2 Hybrid Mode（用户明确授权后才启用）

```dotenv
AI_MODE=hybrid
MODEL_PROVIDER=litellm
# 按需填写至少一个 *_API_KEY；模型 ID 可用 §5.2 变量覆盖
BUDGET_MONTHLY_SGD=15.0
BUDGET_DAILY_SGD=0.50
BUDGET_PER_MEETING_SGD=0.10
AUTO_TOPUP_ENABLED=false
```

前置条件：目标电脑已装 `agents` extra（`litellm` 等）、已完成费率卡 `model_rate_cards`
录入、已通过 Budget Controller 的 `reserve → commit/release` 流程。
**预算耗尽时只允许监控与保护性退出，不允许自动降级。**

### 7.3 Live 解锁流程（多层门禁，缺一不可）

```
LIVE_TRADING_ENABLED=true
  + RBAC.authorize_live(admin, LiveConfirmation(
        phrase="AUTHORIZE LIVE", explicit=True, confirmed_at=5 分钟内))
  + LiveAccount.enable(user_confirmed=True, live_trading_enabled=True)
  + 交易所 API Key 仅「交易」权限且 EXCHANGE_API_CAN_WITHDRAW=false
  + 数据源已 VERIFIED、Data Gate = ALLOW、风控通过、5/5 同意
```

- `LiveConfirmation` 的 `CONFIRMATION_TTL_SECONDS=300`；确认时间必须带时区。
- **即使决策层放行，OMS 的 Live 账户默认仍锁定**，`LiveAccount._apply_fill`
  在未接入真实交易所时返回 `EXCHANGE_CLIENT_UNAVAILABLE` / `NotImplementedError`，
  **绝不模拟成交**。
- `stop.bat` / Kill Switch 会 `disable()` Live，需重新走完整授权流程。

### 7.4 开启真实健康检查

```dotenv
HEALTH_CHECK_DEPENDENCIES=true
DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.5
```

此后 `/health` 会真实连接 DB/Redis；任一不可用返回 503 `degraded`。
**默认 `not_checked` 不是故障**，只是未探测（见 `TROUBLESHOOTING.md` §3.2）。

### 7.5 数据源验证（不是「填 URL 就算连上」）

```bat
python scripts\probe_sources.py > probe_manifest.json
```

- 探针脚本**不联网**，只输出清单与判定规则；所有条目默认 `UNVERIFIED` / `enabled=false`。
- 判定 `VERIFIED` 需同时满足六项：REST 时间接口可达、地区/账户资格确认、
  时钟偏移合格、24h WS 心跳成功率 ≥99%、限频已观测、`verified_by` 非空（人工签署）。
- 无公开 API → `UNSUPPORTED`；网络不通 → `UNAVAILABLE`；超过 30 天 → `STALE_VERIFICATION`。
- **禁止用样例数据填补任何未验证来源**；GUI 不得把「配置存在」显示为「已连接」。
- `backend/app/data/registry.py` 的 `DataSourceRegistry` 当前默认
  17 个 `UNVERIFIED` + 2 个 `UNSUPPORTED`，全部 `enabled=false`（另见 §9 对齐项）。

---

## 8. 密钥与敏感信息管理

| 规则 | 实现 |
| --- | --- |
| 模板不填真实密钥 | 所有 `*_KEY` / `*_SECRET` / `*_PASSWORD` 留空 |
| `.env` 不进 Git | `.gitignore` 排除；`update.bat` 备份目录同样含敏感信息 |
| 不发给 AI | 交易所 Key 与加密主密钥绝不进入 Evidence Package / Prompt |
| 加密存储接口 | `crypto.py` `FernetBackend` / `AesGcmBackend`；`EncryptedSecret.__repr__`/`__str__` 恒为 `<EncryptedSecret:hidden>` |
| 不写日志 | `config.py` 不打印密钥；连接串 property 不对外暴露；`cloud_adapter` 每次调用从环境变量读取 |
| 禁止提现 | `EXCHANGE_API_CAN_WITHDRAW` 恒 `false` |
| 禁止自动充值 | `AUTO_TOPUP_ENABLED` 被 `BudgetLimits` 强制改回 `false` |
| Live 默认锁定 | `LIVE_TRADING_ENABLED=false` + `LiveAccount.enabled=False` 双保险 |
| 审计 | `audit_logs` 追加式 + 哈希链（`security/audit.py` `verify_chain()`） |

---

## 9. 配置校验清单与已发现的对齐项

### 9.1 启动前核对

- [ ] `.env` 存在且未被 Git 跟踪；`POSTGRES_PASSWORD` / `GRAFANA_ADMIN_PASSWORD` 为强随机值
- [ ] 5 个付费 AI Key 按需留空；`AI_MODE` 与 `MODEL_PROVIDER` 一致
- [ ] `LIVE_TRADING_ENABLED=false`、`EXCHANGE_API_CAN_WITHDRAW=false`、`AUTO_TOPUP_ENABLED=false`
- [ ] 若启用 Free Mode，5 个 `OLLAMA_MODEL_*` 已补齐（§5.1）
- [ ] `CORS_ORIGINS` 与实际前端地址一致；数据库/Redis 仅绑定 `127.0.0.1`
- [ ] 修改 `.env` 后**重启后端进程**（`get_settings()` 有 `lru_cache`）
- [ ] `docker compose ps` 健康检查通过；`/api/status` 返回的配置开关与预期一致
- [ ] 数据源探针在目标电脑执行并人工签署 `verified_by` 前，GUI 不显示任何「已连接」

### 9.2 对齐项处置记录（主理人裁决，2026-11-30）

| # | 问题 | 影响 | 处置状态 |
| --- | --- | --- | --- |
| 1 | `.env.example` 缺 10 个模型 ID 变量（§5.1 / §5.2） | Free Mode 启动即报「未配置本地模型名」 | ✅ **已修复**：模板补齐 5 个 `OLLAMA_MODEL_*` + 5 个 `MODEL_*` 付费槽位，注释说明占位值须按目标电脑硬件档位改成真实 tag |
| 6 | `CORS_ORIGINS` 生效但 `allow_headers` 未含 `X-Role` | 浏览器跨域携带角色头会预检失败 | ✅ **已修复**：`backend/app/main.py` 的 `allow_headers` 加入 `X-Role`，并注明这不是真实身份认证 |
| 5 | `agents/functions.py` 与 `data/engine.py` 的 19 函数参数名曾不一致 | AI 侧工具定义与服务端目录对不上，Function Call 会被 `unknown parameter` 拒绝 | 🔧 **代码已重写，#19 验收中**：以服务端 `FUNCTION_CATALOG` 为唯一权威；经 AST 静态核对 19 个函数名与参数集合零差异。本机无 pydantic，新增一致性断言与运行时行为**未验证**，不得宣称已验收 |
| 4 | `probe_sources.py` 清单 18 条全 `UNVERIFIED`；`data/registry.py` 19 条（17 UNVERIFIED + 2 UNSUPPORTED） | 两套注册表计数与状态不同 | ✅ **裁决**：`data/registry.py` 为运行时权威（Data Gate 与 Query API 以它为准）；`probe_sources.py` 仅作目标电脑「探测清单」，不参与运行时判定。两者用途不同，不合并，但 GUI 展示须以 registry 状态为准 |
| 3 | `RiskLimits` 与 `GateThresholds` 的点差/流动性单位与阈值不一致（§6.1） | 两道门禁判定口径不同 | ⚠️ **保留但已定性**：两处独立拦截、行为偏保守（任一超限即拒绝），不会导致误放行；**上生产前必须统一为同一单位与同一数值**，属目标电脑验收项 |
| 2 | `ExchangeConfig` 的凭据环境变量名未与 `EXCHANGE_API_*` 接线 | 交易所能力即使填了 Key 也不会生效 | ⚠️ **保留**：Live 默认锁定、交易所 UNVERIFIED，属 Phase 6 目标电脑接线项，禁止在云端伪造连通 |
| 7 | `Settings(extra="ignore")` 会静默忽略拼错的变量 | 配置错误不易发现 | ⚠️ **保留**：建议启动时打印「已读取的非默认键数量」自检信息 |

### 9.3 未验证项（禁止宣称已解决）

- ✅ **本机已实跑（2026-11-30）**：Python 3.12 `.venv` 已装核心 + dev + `ollama` SDK；
  `Settings` 加载与 `.env` 注入链路由 `tests/test_free_mode.py` 回归测试覆盖。
- ✅ **本机已启动**：FastAPI @`127.0.0.1:8000`、Next.js dev @`127.0.0.1:3000`、
  Ollama @`11434`、便携 PostgreSQL 17.12 @`127.0.0.1:5433`（5432 为机器原有 PG，未触碰）。
  `/health`、`/api/status`、`/api/research/free/agents`（后端直连 + 前端 rewrite）均 HTTP 200。
- ⚠️ **仍未启动**：Docker / Redis / Langfuse / Grafana / Prometheus；`/health` 依赖检查
  默认关闭，`database` / `redis` 返回 `not_checked`，**不等于已连通**。
- 未连接任何交易所；Live 成交路径在 OMS 中明确拒绝 / `NotImplementedError`。
- ✅ `scripts/detect_hardware.py` 已实跑，本机判定 `MINIMAL`（15.5GB / CPU Only）；
  档位阈值仍需在目标电脑复测后调整。
- GUI 十五页面 / 三语言 / 双主题已完成，但**页面可打开不等于数据源探针与 Live 已联通**；
  真实浏览器联调（含 CORS 携带 `X-Role` 的预检）仍未做。
- ✅ **`migrations/fallback/` 降级路径 8 文件已在便携 PostgreSQL 17.12 实跑**，
  `ON_ERROR_STOP=1` 零错误，建成 54 表 / 138 索引 / 3 RLS 策略 / 19 行源 seed；
  S02/S03/S05/S07/S09 等数据库级负向验收实测拒绝（详见 `migrations/fallback/README.md`）。
- ⚠️ **主路径 9 个 TimescaleDB SQL 仍未在任何 TimescaleDB 实例执行**；
  `[PG-FALLBACK]` 降级注释内嵌于 `001/002/003/008`，主路径与降级路径互斥，
  需在目标电脑 TimescaleDB 实机验收。
- TimescaleDB 2.x 具体小版本、`first/last` 聚合、层级连续聚合（`candles_1d` 基于
  `candles_1h`）兼容性需实机确认；**Timescale License 法务结论未出**（须 legal-advisor 复核）。
- RLS 策略里的角色名（`ADMIN/OPERATOR/TRADER/RESEARCHER`）需与
  `backend/app/security/rbac.py` 最终定义对齐后再启用细粒度策略；`roles` 表只建不预置行。
- 数据源地区探针、`nc.cli probe` / `verify-region`、24h 心跳、Parquet 归档脚本与
  `pg_cron` / Windows 任务计划均在目标电脑实现，云端不代跑。
- 11 态质量枚举中 `UNVERIFIED` 为源级 / 内存默认态，**不入库**，入库前映射为
  `UNAVAILABLE`；DDL CHECK 保持 10 个可入库态。该映射与 19 行 seed
  （9 交易所 + 10 辅助源，17 `UNVERIFIED` + 2 `UNSUPPORTED`，全部 `enabled=false`）
  目前只有静态核对与纯标准库单测覆盖，**未连库验证**。
- `007_budget_audit.sql` 的 `budget_reservations` / `rate_limit_counters` 两表已建，
  但落库写入逻辑由 Budget Controller 与 Function Calling 层在后续 Phase 接入；
  `model_rate_cards` / `roles` 不预置行。

---

## 10. 相关文档

| 文档 | 用途 |
| --- | --- |
| `docs/API.md` | 端点清单、请求/响应、权限与 Function Calling 契约 |
| `docs/TROUBLESHOOTING.md` | 症状 → 原因 → 处理，错误码速查 |
| `docs/INSTALL.md` | 安装步骤与依赖组 |
| `docs/DEPLOYMENT.md` | 目标电脑部署、备份恢复、安全基线 |
| `docs/DATA_CENTER.md` | 数据源、快照、Data Gate、19 Function |
| `docs/METRICS.md` | 指标口径（含 Free 模式成本恒 0） |
| `backend/app/config.py` | `Settings` 字段定义（本文的事实源） |
