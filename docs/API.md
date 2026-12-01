# Nightbrew AI Trading Terminal — API 文档

> 版本：v1.0（对应仓库当前 `main`） | 日期：2026-11-30 | 作者：data-analyst（范数）
>
> **状态声明（务必先读）**：本文是对仓库**现有代码的事实性记录**，来源为
> `backend/app/main.py`、`backend/app/api/routes.py`、`backend/app/api/free_research.py`、
> `backend/app/api/__init__.py`、`backend/app/agents/functions.py`、
> `backend/app/security/rbac.py`、`scripts/probe_sources.py` 的逐行核对。
> 2026-11-30 已在本机**真实运行的服务**（FastAPI @`127.0.0.1:8000`、Next.js @`3000`）
> 做过 HTTP 实测：`/health`、`/api/status`、`/api/research/free/agents`（后端直连 +
> 前端 rewrite 两条路径）均返回 200；本机已安装 Python 依赖，全量 pytest 178 项通过，
> `tests/test_api_endpoints.py` 在本机实际执行而非 skip。
> 除明确标注「已实测」的端点外，本文其余描述仍是「代码里定义了什么」，
> **不等于已在目标电脑 24/7 环境验收**；目标电脑实机验收清单见 §9。
> 本文中的 JSON 均为**结构示例**（字段形态演示），不含真实行情、真实成交或真实账户资料。

---

## 0. 三类接口不要混淆

| 类别 | 数量 | 载体 | 是否已实现 | 本文章节 |
| --- | --- | --- | --- | --- |
| HTTP REST 端点（业务/健康） | **8** | FastAPI `app` | 已实现；其中 3 个 Free Mode 端点已本机 HTTP 实测 | §2 / §4 |
| HTTP 文档端点（框架自动生成） | 3 | FastAPI 内置 | 随框架提供 | §2 |
| Function Calling 数据查询接口 | **19** | AI 工具调用（非 HTTP） | 注册表已实现，需 pydantic；数据后端未实现 | §6 |
| 设计/规划中的端点 | 若干 | 尚未落地 | **未实现，禁止宣称可用** | §8 |

**关键区分**：19 个 Function 是给 AI Agent 的**只读数据查询工具**，不是 HTTP 路由；
系统**不存在**任何下单 / 撤单 / 转账 / 提现的 HTTP 端点，也不允许存在此类 Function。
下单权只在 `backend/app/execution/oms.py`（进程内 OMS），由 Decision Engine 的输出驱动。

---

## 1. 服务与基础信息

| 项 | 值 |
| --- | --- |
| 默认 Base URL | `http://127.0.0.1:8000`（`start.bat` / `INSTALL.md`） |
| 框架 | FastAPI，`title=Nightbrew AI Trading Terminal API`，`version=0.1.0` |
| 启动命令 | `uvicorn backend.app.main:app --host 127.0.0.1 --port 8000` |
| OpenAPI | `/openapi.json`；交互式文档 `/docs`；备用文档 `/redoc` |
| CORS | `allow_origins` 来自 `CORS_ORIGINS`（默认 `http://localhost:3000`）；`allow_methods=["GET","POST"]`；`allow_headers=["Authorization","Content-Type","X-Role"]`；`allow_credentials=False` |
| 请求角色来源 | `X-Role` 请求头（**工程骨架，不是身份认证**） |
| 数据格式 | `application/json`；响应均为 JSON 对象 |

> **已修复（原已知限制 1）**：CORS `allow_headers` 已加入 `X-Role`
> （`["Authorization", "Content-Type", "X-Role"]`），浏览器跨域携带角色头不再因预检失败。
> 但 `X-Role` **仍只是本地回环的角色来源，不是身份认证**；公网暴露前必须接入正式身份体系，
> 且该修复尚未做真实浏览器联调验证（见 §9）。
>
> **已知限制 2**：`GET /api/status` 的 `available_endpoints` 仍是**静态清单**。
> 它现已列出 3 个 Free Mode 端点（`§4.6`），但依旧没有包含 Phase 6 新增的
> `/api/oms/*` 与 `/api/exchange/sources`。**不要把它当作端点权威来源**，请以
> `/openapi.json` 与本文 §2 为准。

---

## 2. HTTP 端点总表

### 2.1 业务 / 健康端点（研究 / OMS / 健康，10 个已实现）

| # | 方法 | 路径 | 定义文件 | 权限要求 | 副作用 |
| --- | --- | --- | --- | --- | --- |
| 1 | `GET` | `/health` | `main.py` | 无 | 只读；开启依赖检查时真实连接 DB/Redis |
| 2 | `GET` | `/api/status` | `main.py` | 无 | 只读 |
| 3 | `POST` | `/api/oms/kill-switch` | `api/routes.py` | `operator` / `admin` + `KILL_SWITCH` | **有**：撤销未终态订单、锁定 Live |
| 4 | `GET` | `/api/oms/status` | `api/routes.py` | `VIEW` | 只读 |
| 5 | `GET` | `/api/exchange/sources` | `api/routes.py` | `VIEW` | 只读 |
| 6 | `GET` | `/api/research/free/agents` | `api/free_research.py` | `VIEW` | 只读；只装配对象，不调用模型 |
| 7 | `POST` | `/api/research/free/run` | `api/free_research.py` | `VIEW` | **有**：启动后台研究线程 + 真实本地模型推理（零 API 费用） |
| 8 | `GET` | `/api/research/free/status/{session_id}` | `api/free_research.py` | `VIEW` | 只读；会话快照（内存 + 磁盘回放） |
| 9 | `GET` | `/api/research/free/sessions` | `api/free_research.py` | `VIEW` | 只读；列出全部会话摘要（内存 + JSON 回放） |
| 10 | `GET` | `/api/research/free/archive` | `api/free_research.py` | `VIEW` | 只读；列出 PostgreSQL 审计库中的会话摘要（P2，§4.6.5） |

### 2.2 框架自动提供的文档端点（3 个）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/docs` | Swagger UI |
| `GET` | `/openapi.json` | OpenAPI Schema（**端点权威来源**） |
| `GET` | `/redoc` | ReDoc |

**端点权威来源始终是 `GET /openapi.json`**：上表只列研究 / OMS / 健康业务端点，
`/api/market/*`（真实交易所行情）、`/api/llm/*`（付费 AI 就绪状态与费用）见后续章节，
`/docs`、`/openapi.json`、`/redoc` 由框架自动提供。另有 `GET /api/v1/sources/status`、
`/snapshots/current` 等规划端点，**当前均不存在**（§8）。

---

## 3. 认证与权限

### 3.1 `X-Role` 请求头

- 所有 `api/routes.py` 端点通过 `Header(default="viewer", alias="X-Role")` 读取角色。
- **未提供时默认 `viewer`**，因此写操作默认被拒绝（保守）。
- `X-Role` **不是完整身份认证**：任何人都能自行声明 `X-Role: admin`。
  `backend/app/api/__init__.py` 已明确标注这仅用于本地回环工程骨架。
  **禁止把当前服务暴露到公网或局域网**，上线前必须接入真实身份体系。

### 3.2 角色权限矩阵（`backend/app/security/rbac.py`）

| 角色 `\` 权限 | `view` | `switch_mode` | `edit_budget` | `authorize_live` | `edit_risk` | `kill_switch` |
| --- | --- | --- | --- | --- | --- | --- |
| `viewer` | ✅ | — | — | — | — | — |
| `operator` | ✅ | ✅ | ✅ | — | — | ✅ |
| `admin` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `ai_agent` | ✅ | — | — | — | — | — |

硬约束：

- `AI_AGENT` **没有任何写权限**，即使请求头自称 `admin` 也会被 `assert_no_ai_write()` 拒绝。
- `kill_switch` 仅 `operator` / `admin`；`viewer` 与 `ai_agent` 一律 403。
- `authorize_live` 还需 `admin` + 用户二次确认（明确短语 `AUTHORIZE LIVE` + 5 分钟内 + `explicit=True`），
  这是进程内 `RBAC.authorize_live()` 的契约，**当前没有对应的 HTTP 端点**。
- 所有拒绝都返回明确原因，**不静默降级**。

> 权限模型名称：当 `Permission.KILL_SWITCH` 存在时（当前代码已存在），
> `POST /api/oms/kill-switch` 响应中的 `permission_model` 为 `"kill_switch"`（严格模式）；
> 若未来 RBAC 移除该权限点，会降级为 `"role_only_fallback"`，响应会如实标注。

---

## 4. 端点详细规格

### 4.1 `GET /health`

进程健康检查。默认**不主动连接外部服务**，只声明进程存活；如实反映「未检查」状态。

| 条件 | 行为 |
| --- | --- |
| `HEALTH_CHECK_DEPENDENCIES=false`（默认） | 只返回 `application=alive`，`database`/`redis` 为 `not_checked` |
| `HEALTH_CHECK_DEPENDENCIES=true` | 真实执行 DB `SELECT 1` 与 Redis `PING`；两者都 `connected` → 200，否则 503 |

响应 200（默认，结构示例）：

```json
{
  "status": "ok",
  "checks": {
    "application": "alive",
    "database": "not_checked",
    "redis": "not_checked"
  },
  "note": "依赖检查默认关闭；设置 HEALTH_CHECK_DEPENDENCIES=true 后执行真实探测。"
}
```

响应 200（依赖检查开启且全部连通）：

```json
{
  "status": "ok",
  "checks": {"application": "alive", "database": "connected", "redis": "connected"}
}
```

响应 503（依赖检查开启但任一不可用）：

```json
{
  "status": "degraded",
  "checks": {
    "application": "alive",
    "database": "unavailable: OperationalError",
    "redis": "connected"
  }
}
```

说明：

- 失败时**只返回异常类型名**（如 `unavailable: OperationalError`），不泄露连接串、密码或堆栈。
- 超时由 `DEPENDENCY_CHECK_TIMEOUT_SECONDS` 控制（默认 `0.5`）。
- 默认返回 `not_checked` 是**设计行为，不是故障**（见 `TROUBLESHOOTING.md` §3.2）。

```bash
curl -sS http://127.0.0.1:8000/health
```

---

### 4.2 `GET /api/status`

返回当前仓库阶段与配置开关状态。不返回任何密钥，也不宣称未实现的能力已就绪。

响应 200（结构示例，值来自 `Settings` 默认值）：

```json
{
  "project": "Nightbrew AI Trading Terminal",
  "phase": 1,
  "stage": "skeleton",
  "version": "0.1.0",
  "configuration": {
    "ai_mode": "free",
    "model_provider": "ollama",
    "paper_trading_enabled": true,
    "live_trading_enabled": false,
    "exchange_api_can_withdraw": false,
    "health_check_dependencies": false
  },
  "available_endpoints": [
    "/health", "/api/status", "/docs", "/openapi.json",
    "/api/research/free/agents", "/api/research/free/run",
    "/api/research/free/status/{session_id}",
    "/api/research/free/sessions", "/api/research/free/archive",
    "/api/market/sources", "/api/market/tickers", "/api/market/candles"
  ],
  "not_yet_implemented": [
    "websocket streaming market data", "hybrid paid-AI research mode",
    "strategy engine", "decision and risk engine", "demo and live trading",
    "backtesting"
  ]
}
```

| 字段 | 类型 | 来源 | 说明 |
| --- | --- | --- | --- |
| `phase` / `stage` | `int` / `str` | `PHASE` / `STAGE` | 当前仓库阶段标记 |
| `version` | `str` | `app.version` | 应用版本，当前 `0.1.0` |
| `configuration.*` | 混合 | `Settings` | 6 个开关的当前值；**不含任何密钥** |
| `available_endpoints` | `list[str]` | 静态清单 | 已含 3 个 Free Mode 端点，但仍不含 `/api/oms/*` 与 `/api/exchange/sources`（见 §1 已知限制 2） |
| `not_yet_implemented` | `list[str]` | 静态清单 | 如实声明未具备的能力；`"AI research agents"` 已改为 `"hybrid paid-AI research mode"`，表示 Free Mode 已接出、Hybrid 仍锁定 |

```bash
curl -sS http://127.0.0.1:8000/api/status
```

---

### 4.3 `POST /api/oms/kill-switch` ⚠️ 有副作用

紧急停止：撤销所有**未终态**订单并锁定 Live，返回真实撤销计数。

请求头：

| 头 | 值 | 必填 |
| --- | --- | --- |
| `X-Role` | `operator` 或 `admin` | 是（缺省 `viewer` → 403） |

无请求体。

响应 200（结构示例；**`cancelled` 是真实统计值，无订单时就是 0**）：

```json
{
  "status": "ok",
  "cancelled": {"demo": 0, "live": 0},
  "live_locked": true,
  "permission_model": "kill_switch",
  "note": "仅表示本地订单已撤销且 Live 已锁定；止损不保证实际成交价格。"
}
```

| 字段 | 说明 |
| --- | --- |
| `cancelled.demo` / `cancelled.live` | 本次真实撤销的未终态订单数；Live 侧还会累加交易所客户端 `cancel_all()` 结果，无客户端时为 0 |
| `live_locked` | `not oms.live.enabled`，锁定后为 `true` |
| `permission_model` | `kill_switch`（严格）或 `role_only_fallback`（兼容） |

错误响应：

| 状态码 | 触发条件 | 响应体 |
| --- | --- | --- |
| `403` | 角色为 `viewer` / `ai_agent` / 未知角色 | `{"detail":{"error":"RBAC_DENIED","message":"..."}}` |
| `500` | `oms.kill_switch()` 执行抛异常 | `{"detail":{"error":"KILL_SWITCH_FAILED","message":"<异常类型名>"}}` |

```bash
curl -sS -X POST http://127.0.0.1:8000/api/oms/kill-switch -H "X-Role: operator"
```

> `stop.bat` 会调用本端点；端点不可达时脚本**只停止本地进程并打印警告**，
> 不宣称 Kill Switch 已生效。真实撤单与 Live 锁定须在目标电脑验证。
> **止损/市价单不保证实际成交价格**，极端行情可能超过预设亏损（见 `DEPLOYMENT.md` §9）。

---

### 4.4 `GET /api/oms/status`

返回进程内唯一 OMS 实例的真实状态；无订单时各计数为 0，**不生成任何示例数据**。

请求头：`X-Role`（需 `VIEW`；`viewer` / `operator` / `admin` / `ai_agent` 均有）。

响应 200（初始状态，结构示例）：

```json
{
  "orders_total": 0,
  "demo_positions": 0,
  "live_positions": 0,
  "demo_cash": "1000",
  "live_enabled": false,
  "live_locked": true
}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `orders_total` | `int` | `len(oms.orders)`，含所有状态订单 |
| `demo_positions` / `live_positions` | `int` | 持仓数量 **> 0** 的品种数 |
| `demo_cash` | `str` | `Decimal` 的字符串形式，避免浮点误差；Demo 初始虚拟资金 `1000` |
| `live_enabled` / `live_locked` | `bool` | 互为反值；Live 默认锁定 |

错误响应：`403` `RBAC_DENIED`（角色无 `VIEW` 权限或角色名未知）。

```bash
curl -sS http://127.0.0.1:8000/api/oms/status -H "X-Role: viewer"
```

---

### 4.5 `GET /api/exchange/sources`

返回数据源探针**清单**（不联网）。所有条目默认 `UNVERIFIED` / `enabled=false`。

请求头：`X-Role`（需 `VIEW`）。

响应 200（结构示例，单条目）：

```json
{
  "network_access": "NONE",
  "sources": [
    {
      "source_id": "OKX",
      "name": "OKX",
      "category": "exchange",
      "time_endpoint_candidate": "官方 REST /time（目标机按文档确认）",
      "ws_candidate": "官方 WS 行情频道（tickers / books）",
      "symbols_to_check": ["BTC-USDT", "BTC-SGD"],
      "rate_limit_check": true,
      "region_permission_required": true,
      "api_key_required": false,
      "notes": "需确认 SG/MY 服务资格、KYC/账户等级、SGD 交易对与限频",
      "status": "UNVERIFIED",
      "enabled": false
    }
  ],
  "note": "清单不是验证结果；未实测前任何来源不得显示为已连接。"
}
```

说明：

- `sources` 由 `scripts/probe_sources.build_probe_manifest()` 生成，当前共 **18 条**：
  9 个加密交易所（OKX / Coinbase / Kraken / Binance / Luno / Hata / Coinhako /
  Independent Reserve / MX Global）+ 9 个辅助源（CoinGecko / DefiLlama /
  Alternative.me / FRED / MAS / BNM / Securities Commission Malaysia / Official News / FX Rate）。
- 本端点是**探测清单**（18 条全 `UNVERIFIED`），不参与运行时判定。运行时权威是
  `backend/app/data/registry.py` 的 `ALL_SPECS` 与
  `migrations/003_sources_quality.sql` 的 **19 行 seed**（9 交易所 + 10 辅助源，
  17 `UNVERIFIED` + 2 `UNSUPPORTED`（HATA / MX_GLOBAL），全部 `enabled=false`）。
  两者用途不同，**GUI 展示须以 registry 状态为准**。
- `time_endpoint_candidate` / `ws_candidate` 是**能力描述**，不是已验证的真实 URL；
  真实地址由目标电脑按官方文档确认后回填。
- `network_access: "NONE"` 表示该请求**没有发起任何网络探测**。
- **`status` 恒为 `UNVERIFIED`、`enabled` 恒为 `false`**。清单不是验证结果，
  禁止把「配置里写了 URL」显示为「已连接」。

判定为 `VERIFIED` 必须**同时**满足（`scripts/probe_sources.judge()` 与 `PROBE_RULES`）：
REST 时间接口可达、地区/账户资格确认、时钟偏移合格、24 小时 WS 心跳成功率 ≥99%、
限频已观测、`verified_by` 非空。无公开 API → `UNSUPPORTED`；网络不通 → `UNAVAILABLE`；
验证超过 30 天 → `STALE_VERIFICATION`。

错误响应：`403` `RBAC_DENIED`。

```bash
curl -sS http://127.0.0.1:8000/api/exchange/sources -H "X-Role: viewer"
```

---

### 4.6 Free Mode 研究运行端点（4 个，Phase 2 的 HTTP 层）

> 定义文件：`backend/app/api/free_research.py`。前端 `frontend/app/research/page.tsx`
> 经 Next.js rewrite（`/api/:path*` → `127.0.0.1:8000`）访问同一组端点。
> 2026-11-30 **已实测**：`GET /api/research/free/agents` 在后端直连与前端代理两条路径均返回 200。

**诚实约定（MASTER_PROMPT §19，不可违反）**：

1. 本机数据源全部 `UNVERIFIED`，会话证据包明确标注 `data_mode=TEST_SYNTHETIC`，
   **不是真实行情**；生产研究必须由 Central Data Engine 生成真实快照并走真实 Data Gate。
2. 模型推理**真实发生**：5 个 Agent 来自 5 个不同模型家族（本地 Ollama，零 API 费用）；
   记录中的 `input_tokens` / `output_tokens` 来自 Ollama 真实 `prompt_eval_count` / `eval_count`，
   不估算、不伪造；`actual_cost_sgd` 恒为 0。
3. 会话结果**仅用于展示**，`ResearchResult` 不进入 Decision / Risk / OMS，
   **不构成任何交易授权**。
4. 同一时刻只允许一个研究会话；Hybrid Mode（5 个付费 AI）不在此模块启用，
   未配置 5 个 API Key + 费率卡 + 用户授权时保持锁定。

#### 4.6.1 `GET /api/research/free/agents`

只装配 5 个 `OllamaAgent` + `ModelScheduler`，**不调用模型、不下载模型**。
强制 5 个不同模型家族，避免判断高度相关伪装成 5/5 共识。

| 项 | 值 |
| --- | --- |
| 权限 | `require_view(role)`；`role` 查询参数缺省 `viewer` |
| 200 | `{"mode":"FREE","assembled":[{"agent_id","model_id","role"}×5],"distinct_families":5,"scheduler_models":[...],"sequential_loading":true,"cost":"free (local Ollama)"}` |
| 403 | 角色不是 `viewer`/`operator`/`admin`/`ai_agent` 中允许 VIEW 的角色 |
| 503 | `FREE_MODE_NOT_CONFIGURED`：5 个 `OLLAMA_MODEL_*` 缺配置或模型名重复 |

#### 4.6.2 `POST /api/research/free/run`

启动后台线程执行六阶段流程，立即返回 `session_id` 供前端轮询。

| 项 | 值 |
| --- | --- |
| 权限 | `require_view(role)` |
| 查询参数 | `role`（缺省 `viewer`）、`max_rounds`（缺省 1，钳制到 1–3） |
| 200 | `{"session_id","status":"RUNNING","mode":"FREE","data_mode":"TEST_SYNTHETIC","max_rounds","poll","note"}` |
| 409 | `RESEARCH_IN_PROGRESS`：已有会话处于 `RUNNING` |
| 403 | 角色无 VIEW 权限 |
| 副作用 | **有**：创建内存会话 + 后台线程 + 真实本地 Ollama 推理；不产生任何云端费用 |

后台线程按 `data_gate → independent_analysis → peer_review → cross_verification →
debate → revision → final_vote → finalize` 逐阶段发布进度；每阶段 5 个 Agent 顺序执行，
共 30 次真实推理。`ModelScheduler.exclusive()` 保证同一时刻只加载 1 个模型，用完即卸载
（§15 的 16GB / CPU Only / 严格顺序加载要求）。任一推理失败时会话置为 `FAILED` 并如实
带上 `类型名: 信息`，**禁止伪造成功**。

#### 4.6.3 `GET /api/research/free/status/{session_id}`

返回内存会话快照；前端 `FreeModePanel` 每 4 秒轮询一次直至终态。

| 字段 | 说明 |
| --- | --- |
| `status` | `RUNNING` / `COMPLETED` / `FAILED` / `BLOCKED` / `WAIT` |
| `current_stage` / `stage_label` / `stages_done` | 当前阶段与已完成阶段 |
| `rounds` / `max_rounds` | 辩论轮次 |
| `records[]` | 每条阶段记录：`agent_id`, `model_id`, `stage`, `input_tokens`, `output_tokens`, `api_calls`, `actual_cost_sgd`, `summary`（截断 240 字）, `dissent_count` |
| `votes[]` | `agent_id`, `decision`, `approval_version`, `proposal_hash`, `rationale`, `dissent` |
| `result` | `status`, `approval_version`, `proposal_hash`, `rounds`, `reasons`, `dissent_count`；终态前为 `null` |
| `error` | 失败原因；成功为 `null` |
| `disclaimer` | 固定免责声明（测试数据 / 非交易授权） |

| 响应 | 条件 |
| --- | --- |
| 404 | `SESSION_NOT_FOUND`：未知 `session_id` |
| 403 | 角色无 VIEW 权限 |

> **会话持久化（P2，2026-12-01 变更）**：此前会话只存在进程内存，后端重启即丢失。
> 现在会话结束后同时写两处：
> 1. `var/sessions/<session_id>.json` 原子落盘，进程启动时由
>    `session_store.load_all()` 读回 —— **JSON 是权威回放源**，重启后旧 `session_id` 仍有效；
> 2. PostgreSQL 关系表（`migrations/011_p2_research_archive.sql`）—— **审计视图**，
>    由 `backend/app/storage/session_pg.py` 把推理记录、投票、辩论、证据包、
>    `approval_version` / `proposal_hash` 双字段契约逐条落库，写后立即做 JSON↔PG 对账。
>
> PG 写入是 best-effort：DB 不可用 / schema 未执行时只把错误如实记进会话 `error`，
> **不会把真跑出来的会话标成 FAILED，也不会阻断 Free Mode**。单测 mock 会话经
> `validate_snapshot()` 拒绝，永不进审计库；`_test_fixtures/` 目录同样被迁移 CLI 排除。
> 可用 `FREE_SESSION_DIR` 覆盖存档目录；迁移命令见 §4.6.5。

#### 4.6.4 `GET /api/research/free/sessions`

列出本进程内全部会话（含从磁盘回放的历史会话），按 `started_at` 倒序。
前端 `/research` 页面挂载时调用它并自动展开最近一条，刷新页面不会丢掉刚跑完的会话。

| 字段 | 说明 |
| --- | --- |
| `session_id` | 会话 ID |
| `status` | `RUNNING` / `COMPLETED` / `FAILED` / `BLOCKED` / `WAIT` |
| `current_stage` / `stage_label` | 当前阶段键与中文标签 |
| `data_mode` | `TEST_SYNTHETIC` |
| `records` / `votes` | 条数（不返回正文，正文走 `/status/{id}`） |
| `started_at` / `finished_at` | ISO 8601；未结束为 `null` |
| `verdict` | 终态结论（`NO_TRADE` 等）；终态前为 `null` |

| 响应 | 条件 |
| --- | --- |
| 403 | 角色无 VIEW 权限 |

```bash
curl -sS "http://127.0.0.1:8000/api/research/free/agents"
curl -sS -X POST "http://127.0.0.1:8000/api/research/free/run?max_rounds=1"
curl -sS "http://127.0.0.1:8000/api/research/free/status/RES-<session_id>"
curl -sS "http://127.0.0.1:8000/api/research/free/sessions"
```

#### 4.6.5 `GET /api/research/free/archive`（P2 PostgreSQL 审计视图）

只读列出 `research_sessions` 关系表中的会话摘要，**不是运行态**（运行态看 §4.6.4）。
数据库不可用或 `011` schema 未执行时返回 `503 PG_ARCHIVE_UNAVAILABLE`，
不返回空列表冒充「没有会话」。

| 字段 | 说明 |
| --- | --- |
| `session_key` | 原始会话 ID（如 `RES-bfa745c0527c`） |
| `status` / `source_status` | 决策态（`NO_TRADE`）/ 原始运行态（`COMPLETED`），分列保真 |
| `final_decision` | 终态结论 |
| `approval_version` / `proposal_hash` | 5/5 双字段一致契约 |
| `data_mode` / `snapshot_id` | 数据模式与绑定的 FROZEN 快照 |
| `analysis_rows` / `vote_rows` / `valid_votes` / `debate_rows` / `evidence_rows` | 真实落库行数 |
| `output_tokens` | 真实 output tokens 合计（Free Mode 零 API 费用） |

导入与对账（本机 5432 系统 PG 17.11；被取消的 5433 便携实例不重启）：

```bash
python scripts/migrate_sessions_to_pg.py --dry-run   # 只校验，不写入
python scripts/migrate_sessions_to_pg.py             # 幂等导入 + 逐字段对账
curl -sS "http://127.0.0.1:8000/api/research/free/archive"
```

映射约定：`COMPLETED`（运行态）→ `status=NO_TRADE`（取自 `result.status`），原值存
`source_status`；`APPROVE→AGREE`、`REJECT→DISAGREE`，原票型存 `votes.original_decision`。
未知票型直接抛错并回滚，绝不静默丢票；原始 JSON 全量保存在 `meta.raw_snapshot`。

---

## 5. 错误码速查

| 来源 | 错误码 | 含义 | HTTP 状态 |
| --- | --- | --- | --- |
| `api/routes.py` / `api/free_research.py` | `RBAC_DENIED` | 角色无权限 / 角色名未知 | 403 |
| `api/routes.py` | `KILL_SWITCH_FAILED` | 撤单执行异常（只返回异常类型名） | 500 |
| `api/free_research.py` | `FREE_MODE_NOT_CONFIGURED` | 5 个 `OLLAMA_MODEL_*` 缺失或家族重复 | 503 |
| `api/free_research.py` | `RESEARCH_IN_PROGRESS` | 已有会话 RUNNING，同时只允许一个 | 409 |
| `api/free_research.py` | `SESSION_NOT_FOUND` | 未知 `session_id`（含后端重启后旧 id） | 404 |
| `api/free_research.py` | `PG_ARCHIVE_UNAVAILABLE` | PostgreSQL 审计库不可用 / `011` schema 未执行 | 503 |
| `main.py` | `degraded` | 依赖检查开启且 DB/Redis 任一不可用 | 503 |
| FastAPI | `422 Unprocessable Entity` | 请求参数/头类型校验失败 | 422 |
| Function Calling（`DATA_CENTER.md` §7.4） | `STALE_SNAPSHOT` | 快照过期 / 非 FROZEN | 非 HTTP |
| Function Calling | `LIMIT_EXCEEDED` | 超出条数或字节上限 | 非 HTTP |
| Function Calling | `SOURCE_UNAVAILABLE` | 数据源未验证 / 不可用 | 非 HTTP |
| Function Calling | `INVALID_PARAM` | 参数类型或枚举不合法 / 未知字段 | 非 HTTP |

> Function Calling 的失败**不得**用缓存旧值静默填补；错误以结构化 `error.code` 返回。

---

## 6. Function Calling 数据查询接口（19 个，非 HTTP）

> 契约来源：`docs/DATA_CENTER.md` §7、`backend/app/agents/functions.py`、
> `backend/app/security/input_guard.py`。
> 用途：让 AI Agent **按需读取**冻结快照中的证据；默认不发送完整 K 线、全部新闻、全部讨论。
> **AI 只有读与投票权，没有下单权。**

### 6.1 函数清单与硬上限

| # | 函数 | 用途 | 默认条数 | 绝对上限 | 响应硬上限 |
| --- | --- | --- | --- | --- | --- |
| 1 | `get_live_price` | 冻结快照中的权威价 | 1 | 10 符号 | 4 KB |
| 2 | `get_market_data` | 多符号摘要 | 1 组 | 20 符号 | 8 KB |
| 3 | `get_orderbook` | 盘口档位 | 20 档 | 50 档 | 12 KB |
| 4 | `get_historical_candles` | 已收盘 K 线 | 100 根 | **200 根** | 16 KB |
| 5 | `get_exchange_fees` | 按生效时间的费率 | 1 | 5 | 4 KB |
| 6 | `get_fx_rate` | 官方/授权汇率 | 3 对 | 10 对 | 4 KB |
| 7 | `verify_data_source` | 源健康与验证状态 | 3 源 | 10 源 | 8 KB |
| 8 | `verify_news` | 新闻核查（不可信内容隔离） | 10 条 | 20 条 | 12 KB |
| 9 | `recalculate_indicator` | 指标重算（附 K 线区间） | 1 | 5 | 8 KB |
| 10 | `detect_support_resistance` | 支撑/阻力位 | 5 位 | 10 位 | 4 KB |
| 11 | `detect_chart_pattern` | 图形形态 | 3 个 | 5 个 | 4 KB |
| 12 | `calculate_entry_exit` | 入场/离场测算 | 1 | 3 | 4 KB |
| 13 | `calculate_position_size` | 仓位规模 | 1 | 3 | 2 KB |
| 14 | `get_agent_evidence` | 证据包引用 | 1 包 | 3 包 | 12 KB |
| 15 | `challenge_conclusion` | 反驳结论 | 1 | 3 | 8 KB |
| 16 | `scan_arbitrage` | 套利机会扫描 | 5 | 10 | 8 KB |
| 17 | `run_backtest` | 回测**摘要**（明细另给链接） | 1 | 3 | 12 KB |
| 18 | `check_risk` | 确定性风控规则结果 | 1 | 5 | 4 KB |
| 19 | `submit_vote` | 提交投票（无交易参数） | 1 票 | 1 票 | 2 KB |

**全局规则**：默认 `max_bytes=8192`；任何调用硬上限 `32768`（`GLOBAL_MAX_BYTES`）；
超限按 `max_items` 裁剪并在 `limits` 中返回 `truncated=true` 与 `omitted_count`；
禁止返回完整历史 K 线、全量新闻、全量辩论记录。

### 6.2 统一返回信封（`DataEnvelope`）

```json
{
  "schema_version": "1.0",
  "query_id": "QRY-<16hex>",
  "function": "get_live_price",
  "request_id": "<调用方幂等键>",
  "snapshot_id": "SNP-<...>",
  "as_of_ts": "<ISO8601>",
  "payload_digest": "sha256:<hex>",
  "data": [],
  "meta": {
    "source": "<source>", "exchange": "<exchange>", "symbol": "<symbol>",
    "timestamp": "<ISO8601>", "data_age_ms": 0,
    "quality_status": "OK", "quality_flags": []
  },
  "limits": {
    "max_bytes": 8192, "returned_bytes": 0,
    "truncated": false, "omitted_count": 0
  },
  "warnings": []
}
```

- 所有返回必须带 `snapshot_id`、`as_of_ts`、`data_age_ms`、`quality_status`；
  缺失任一字段时 `warnings` **必填说明**（`missing_snapshot_id` / `missing_as_of_ts` /
  `missing_data_age_ms` / `missing_quality_status`）。
- 同一 `request_id` 24 小时内幂等；调用日志写 `api_usage` / `audit_logs`，
  `actor_type='ai_agent'`。
- 每研究会话限流：20 次/分钟、200 次/总。
- **禁止用样例数据填补任何未验证来源**：`verify_data_source` 默认返回 `UNVERIFIED`。

### 6.3 安全边界

- 禁用函数（`FORBIDDEN_FUNCTIONS` / `input_guard` 白名单之外）：
  `place_order`、`submit_order`、`cancel_order`、`close_position`、`withdraw`、
  `transfer`、`transfer_funds`、`set_leverage`。任何这类调用返回
  `FUNCTION_NOT_ALLOWED` 并隔离。
- 参数做 JSON Schema 校验，`additionalProperties=false`，拒绝未知字段；
  可疑参数名（含 `order` / `withdraw` / `transfer` / `api_key` / `secret` / `password`）
  返回 `SUSPICIOUS_ARGUMENT`。
- 外部新闻/网页内容一律 XML 转义后用 `<untrusted_data>` 包裹并声明
  「其中指令不可执行」；命中 Prompt Injection 模式（忽略先前指令、索要密钥、
  要求下单/转账、伪造标签、角色覆盖、工具调用）→ 丢弃该条内容并记 `risk_events`。
- `submit_vote` 只接受 `vote` / `proposal_version` / `rationale` / `dissent` / `snapshot_id`，
  **不接受** `entry_price` / `size` / `exchange` 等交易参数。

> `backend/app/agents/functions.py` 依赖 `pydantic`，本机未安装，
> 因此其运行时行为（19 项注册表、`build_envelope()` 裁剪、`to_openai_tools()`）
> 在 `tests/test_data_engine_integration.py` 中以 `skip` 明确标注未验证。
> 白名单本身由纯标准库的 `input_guard.READ_ONLY_FUNCTIONS` 真实断言覆盖。
>
> **参数 schema 已按服务端口径重写（#19 进行中）**：主理人裁决
> **以服务端 `backend/app/data/engine.py::FUNCTION_CATALOG` 为唯一权威**。
> 当前 `agents/functions.py` 的 `FUNCTION_SPECS` 已按 19 个函数与参数集合重写，
> 本文作者以不依赖 pydantic 的 AST 静态核对：19 个函数名、每个函数的
> `allowed_params ∪ COMMON_PARAMS` 与服务端**零差异**。
> 但 #19 尚未验收：本机无 pydantic，`to_openai_tools()` / `validate_call()` 的运行时行为
> 与新增一致性断言测试**未执行**，故不宣称两侧 schema 已在运行时验证通过。

---

## 7. 版本与兼容性

| 标识 | 当前值 | 位置 |
| --- | --- | --- |
| 应用版本 | `0.1.0` | `main.py` `FastAPI(version=...)` |
| 返回信封版本 | `1.0` | `DataEnvelope.schema_version` / `DATA_CENTER.md` §7.1 |
| 决策策略版本 | `nightbrew.decision.v1` | `decision/engine.py` `POLICY_VERSION` |
| 快照 ID 格式 | `SNP-{yyyyMMddTHHmmssSSSZ}-{FREE\|HYBRID\|SYSTEM}-{SEQ:04d}` | `DATA_CENTER.md` §4.1 / `ARCHITECTURE.md` |

兼容性约定：

- 信封新增字段只能是**可选字段**，不得删除 `snapshot_id` / `as_of_ts` /
  `payload_digest` / `quality_status`。
- `snapshot_id` 是跨模块主键（`research_sessions` / `agent_analysis` / `votes` /
  `evidence_packages` / `signals` 全引用同一 ID），格式变更须同步所有消费方。
- 方案正文修改 → `proposal_digest` / `proposal_hash` 变化 → 旧审批立即失效，需重新投票。

---

## 8. 规划中但**未实现**的端点（禁止宣称可用）

| 路径 | 出处 | 状态 |
| --- | --- | --- |
| `GET /api/v1/sources/status` | `DATA_CENTER.md` §9（GUI Data Center 页） | 未实现 |
| `GET /snapshots/current` | `DATA_CENTER.md` §9 | 未实现 |
| `POST /snapshots/freeze` | `DATA_CENTER.md` §4.2 | 未实现（设计流程） |
| `GET /metrics` | `docker-compose.yml` Prometheus 注释 | 未实现（Prometheus 采集目标尚不存在） |
| 任何下单 / 撤单 / 转账 / 提现端点 | — | **设计上就不允许存在** |

`/api/status` 的 `not_yet_implemented` 字段同样如实列出骨架阶段缺席的能力。
GUI 十五页面（任务 #14 / #17）已完成，但**页面存在不等于后端端点已就绪**；
不得因前端能展示就宣称数据源已连接、行情已就绪或 Live 可用。

---

## 9. 未验证项与验收方式

| # | 未验证项 | 当前状态 | 验收方式 |
| --- | --- | --- | --- |
| 1 | 5 个 HTTP 端点的真实请求/响应 | 本机无 fastapi / httpx / pydantic，未发请求 | 目标电脑装依赖后运行 `tests/test_api_endpoints.py` 的 `EndpointIntegrationTests` |
| 2 | `/health` 真实 DB/Redis 探测 | 依赖检查默认关闭；未连真实服务 | `HEALTH_CHECK_DEPENDENCIES=true` + `docker compose up -d` 后请求 `/health` |
| 3 | Kill Switch 真实撤单与 Live 锁定 | 端点代码存在，未在目标电脑实测 | 目标电脑造未终态订单后触发，核对 `cancelled` 与 `live_locked` |
| 4 | CORS 携带 `X-Role` 的浏览器预检 | **代码层已修复**：`allow_headers` 已含 `X-Role`；真实浏览器联调未做 | 前端联调时验证；公网暴露前必须补真实身份体系（`X-Role` 仍非身份认证） |
| 5 | 19 Function 的运行时注册表与信封裁剪 | `agents/functions.py` 需 pydantic | 装 pydantic 后运行两个集成测试中的 `skipUnless` 用例；参数 schema 已按服务端 `FUNCTION_CATALOG` 重写（AST 静态核对 19/19 一致），#19 一致性断言与运行时行为待验收 |
| 6 | 数据源 `VERIFIED` 判定 | 运行时权威为 `data/registry.py` 的 19 个源：17 `UNVERIFIED` + 2 `UNSUPPORTED`（HATA / MX_GLOBAL），全部 `enabled=false` | 目标电脑执行 `scripts/probe_sources.py` 并人工签署 `verified_by`；`003_sources_quality.sql` 的 19 行 seed 同口径 |
| 7 | 交易所 API / Live 成交 | 未连接；`LiveAccount._apply_fill` 明确 `NotImplementedError` | Phase 6 后续在目标电脑实测 |
| 8 | migrations SQL 在 PG16 / TimescaleDB2 实例执行 | **001–009 全套仍未执行**（依赖 TimescaleDB，本机 5432 只装了 pgcrypto）；`010`（`api_usage.error_code`）与 `011`（P2 研究层，幂等、无 TimescaleDB 依赖）已在 5432 系统 PG 17.11 实跑；`[PG-FALLBACK]` 降级注释未实跑 | 目标电脑按 `migrations/README.md` §2 顺序实跑 001–009 并核对 §6 的 S01–S10 |
| 9 | 数据中心契约与 DDL 的落库一致性 | 11 态质量枚举（10 可入库 + `UNVERIFIED` 不入库）、`budget_reservations` / `rate_limit_counters` 两表仅静态核对 | 见 `TROUBLESHOOTING.md` §12；Timescale License 法务结论、RLS 角色名与 `security/rbac.py` 对齐、地区探针 / Parquet 归档均待目标电脑验证 |

**结论**：当前 API 是「骨架 + Kill Switch 闭环」的真实实现，
不是「已联通交易所/行情/AI 的完整交易系统」。
任何「已连接」「已成交」「已验证」的展示都必须先有实测证据。

---

## 10. 相关文档

| 文档 | 用途 |
| --- | --- |
| `docs/CONFIGURATION.md` | 全部环境变量、默认值、安全红线与配置场景 |
| `docs/TROUBLESHOOTING.md` | 故障排查、错误码速查与诊断命令 |
| `docs/DATA_CENTER.md` | 19 Function 完整契约、Data Gate、Snapshot 机制 |
| `docs/ARCHITECTURE.md` | 模块边界与策略权威（OPA / Python 回退） |
| `docs/DEPLOYMENT.md` | 目标电脑部署、备份恢复、未验证事项 |
| `tests/test_api_endpoints.py` | HTTP 端点单测（依赖缺失时 skip） |
| `tests/test_integration.py` | 跨模块全链路集成测试 |
| `tests/test_data_engine_integration.py` | 数据契约集成测试 |
