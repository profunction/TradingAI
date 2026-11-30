# Nightbrew AI Trading Terminal — 故障排查指南

> 版本：v1.0（对应仓库当前 `main`） | 日期：2026-11-30 | 作者：data-analyst（范数）
>
> **状态声明**：本文基于对当前代码、脚本、配置模板与既有文档的逐项核对，
> **不是**目标电脑的实测记录。当前云端开发环境未安装
> `pydantic` / `pydantic-settings` / `fastapi` / `httpx` / `pytest`，
> 未启动 Docker / DB / Redis / Ollama / 交易所，也未做任何真实连通验证。
> 因此本文的第一原则见 §0：**先分清「还没实现」与「出了故障」**。
> 诊断命令全部只读、不联网、不装依赖；真实修复须在目标电脑验证后记录。

---

## 0. 三条原则（排查前必读）

1. **未实现 ≠ 故障**：骨架阶段很多能力是「故意不存在」。
   `/api/status.not_yet_implemented`、所有数据源 `UNVERIFIED`、Live 默认锁定、
   行情函数返回 `SOURCE_UNAVAILABLE`，都是**设计行为**，不要试图「修好」它们。
2. **禁止用样例数据填补**：任何「未验证 / 缺失 / 过期」的状态都不得用编造的价格、
   投票、收益或「已连接」标记绕过。绕过 Data Gate / 风控 / 预算门禁等于破坏资本保全。
3. **先复现，再改配置**：`get_settings()` 有 `@lru_cache`，改 `.env` 后必须**重启后端进程**；
   只改文件不看进程，会误判为「配置没生效」。

### 快速决策树

```
服务起不来？
├─ ModuleNotFoundError → §1（依赖/环境）
├─ 端口被占用 / .venv 缺失 → §1
└─ 能启动但状态不对 → 看 /health 与 /api/status
   ├─ 503 degraded → §2（DB/Redis）
   ├─ 403 RBAC_DENIED → §3（权限）
   ├─ 所有源 UNVERIFIED → §4（数据源，设计行为）
   ├─ 付费调用被拒 / 授权暂停 → §5（预算）
   ├─ 订单被拒 / Live 锁定 → §6（交易）
   └─ 前端空白 / 跨域失败 → §8（前端）
```

---

## 1. 启动与依赖

| 症状 | 可能原因 | 处理 |
| --- | --- | --- |
| `ModuleNotFoundError: No module named 'pydantic'` / `'pydantic_settings'` / `'fastapi'` / `'httpx'` | **当前是云端开发电脑，按项目约定禁止安装依赖**；`backend/app/config.py`、`main.py`、`api/routes.py`、`agents/*` 需要这些可选依赖 | 这不是故障。纯标准库模块（decision / risk / oms / strategies / budget / llm / security / data / scripts）仍可用 `unittest` 直接测。目标电脑执行 `install.bat` 或 `pip install -e '.[dev]'` 后再启动完整服务 |
| `ModuleNotFoundError: No module named 'pytest'` | 既有测试文件 `test_backtest.py` / `test_config.py` / `test_free_mode.py` / `test_health.py` 使用 pytest | **既有状态，不是本次交付引入**。本机跑 `python -m unittest discover` 会出现 4 个 import error；改用 `python -m unittest tests.test_integration tests.test_data_engine_integration`，以及 `tests.test_decision_risk_oms` 等纯标准库文件 |
| `uvicorn: command not found` | 未激活 `.venv` | 用 `.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000` |
| `start.bat` 报「未找到 .venv」或「未找到 .env」 | 未运行 `install.bat` / 未复制模板 | `copy .env.example .env` 后运行 `install.bat`；脚本返回码 2 |
| 端口 8000 / 3000 已被占用 | 上次进程未退出 | `netstat -ano \| findstr ":8000"` 找 PID → `taskkill /PID <pid> /F`；或运行 `stop.bat`（幂等） |
| 「编译通过但运行报 `NameError`」 | `compileall` 只检查语法，**不会执行模块顶层代码** | 交付前必须逐个执行 `python -c "import <模块>"`。本项目已有先例：`backtest/engine.py` 曾因 `Any` 未导入在 import 时才暴露 |
| 改了 `.env` 但行为没变 | `get_settings()` 带 `@lru_cache`，进程内单例 | 重启后端进程；`Settings` 还配置了 `extra="ignore"`，**拼错的变量名会被静默忽略** |

**本机可执行的只读自检**（无需安装任何依赖）：

```bash
python -m compileall -q backend tests scripts
python -c "import importlib; [importlib.import_module(m) for m in ['backend.app.decision.engine','backend.app.risk.engine','backend.app.execution.oms','backend.app.data.engine','backend.app.data.gate','backend.app.budget.controller','backend.app.security.audit','scripts.probe_sources']]; print('import OK')"
python -m unittest tests.test_integration tests.test_data_engine_integration -v
```

---

## 2. `/health` 与依赖检查

| 症状 | 判断 | 处理 |
| --- | --- | --- |
| `checks.database = "not_checked"` / `checks.redis = "not_checked"` | **默认行为**。`HEALTH_CHECK_DEPENDENCIES=false` 时只报进程存活 | 不是故障。需要真实探测才设 `true`（`CONFIGURATION.md` §7.4） |
| `503 {"status":"degraded"}` | 依赖检查已开启且 DB 或 Redis 之一不可用 | 看 `checks` 里哪个是 `unavailable: <异常类型>`；`docker compose ps`、`docker compose logs postgres` / `logs redis` |
| `unavailable: OperationalError` | DB 连接串/密码/端口错误，或容器未就绪 | 核对 `POSTGRES_*` 或 `DATABASE_URL`；`POSTGRES_PASSWORD` 留空时目标电脑需生成强随机密码；端口只绑 `127.0.0.1:${POSTGRES_PORT}` |
| `unavailable: ConnectionError` / `TimeoutError` | Redis 未启动或 `REDIS_URL` 错误 | 核对 `REDIS_URL` 是否覆盖明细；确认镜像是 `redis:7.2-alpine`；`DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.5` 过短时可适当调大 |
| 只返回异常类型名，看不到细节 | **安全设计**：避免泄露连接串/密码 | 到容器日志或本机 `psql` / `redis-cli` 单独复现，不要在 API 响应里找密码 |

```bash
curl -sS http://127.0.0.1:8000/health
curl -sS http://127.0.0.1:8000/api/status
docker compose ps
```

---

## 3. API 与权限

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| `403 {"detail":{"error":"RBAC_DENIED"}}` | 未提供 `X-Role`（默认 `viewer`），或角色无权限 | 只读端点传 `-H "X-Role: viewer"`；Kill Switch 必须 `operator` / `admin` |
| `POST /api/oms/kill-switch` 用 `admin` 仍 403 | 角色名拼写错误 / 使用了 `ai_agent` | 合法值只有 `viewer` / `operator` / `admin` / `ai_agent`；`ai_agent` 无任何写权限（`assert_no_ai_write`） |
| `permission_model = "role_only_fallback"` | RBAC 缺少 `Permission.KILL_SWITCH` 时的兼容路径 | 当前 `rbac.py` 已有 `KILL_SWITCH`，正常应为 `"kill_switch"`；出现 fallback 说明代码版本不一致，核对 `ROLE_PERMISSIONS` |
| `500 {"detail":{"error":"KILL_SWITCH_FAILED"}}` | `oms.kill_switch()` 执行异常 | 查 OMS 状态与审计日志；响应只给异常类型名，不伪造成功 |
| 浏览器跨域请求带 `X-Role` 被 CORS 拒绝 | `allow_headers` **已含** `X-Role`（`["Authorization","Content-Type","X-Role"]`）；通常是 `CORS_ORIGINS` 与实际前端地址不匹配，或反向代理剥离了请求头 | 核对 `CONFIGURATION.md` §4.1 与 `API.md` §1；`X-Role` 仍只是本地回环角色来源，**公网暴露前必须接入真实身份体系**。**不要用通配符来源绕过** |
| `/api/status.available_endpoints` 里没有 `/api/oms/*` | Phase 1 静态清单遗留 | 不是端点缺失；以 `/openapi.json` 与 `API.md` §2 为准 |
| `422 Unprocessable Entity` | 请求头/参数类型校验失败 | 检查 `X-Role` 是否为字符串、路径与动词是否正确 |

```bash
curl -sS http://127.0.0.1:8000/api/oms/status -H "X-Role: viewer"
curl -sS http://127.0.0.1:8000/api/exchange/sources -H "X-Role: viewer"
curl -sS -X POST http://127.0.0.1:8000/api/oms/kill-switch -H "X-Role: operator"
```

> `stop.bat` 在 Kill Switch 端点不可达时**只停止本地进程并打印警告**，
> 不宣称撤单或 Live 锁定已生效。真实撤单行为必须在目标电脑造未终态订单后验证。

---

## 4. 数据源 / 快照 / Data Gate

| 症状 | 判断 | 处理 |
| --- | --- | --- |
| `/api/exchange/sources` 全部 `status="UNVERIFIED"`、`enabled=false` | **设计行为**：探针清单不是验证结果 | 在目标电脑执行 `python scripts\probe_sources.py` 并按六条件实测 + 人工签署 `verified_by`；**禁止把配置里写了 URL 当成已连接** |
| 行情 Function 返回 `SOURCE_UNAVAILABLE` 且 `data=[]` | 云端无已验证数据源（验收 T01） | 不是故障。未验证源不得返回任何价格；不得用缓存旧值静默填补 |
| `network_access: "NONE"` | 该端点**不联网**，只输出清单 | 正确行为；真实探针是独立脚本 |
| `STALE_SNAPSHOT` | 会话绑定的 `snapshot_id` 与本次调用不一致，或快照已 EXPIRED/INVALID | 重新冻结快照并**重做整轮研究**；旧投票不复用 |
| `SNAPSHOT_DIGEST_INVALID` / `INVALID` | `payload` 被改动，SHA256 校验失败 | 视为真实数据错误，快照判 `INVALID`，禁止授权；查 `data_quality_events` 与审计链 |
| Data Gate `BLOCK` | 任一硬条件命中：无 `snapshot_id`、非 `FROZEN`、价格 >10s、盘口 >5s、时钟 >5s（1–5s 亦 STALE 阻断）、`DIVERGENT`、关键字段 `MISSING/MALFORMED/UNAVAILABLE`、断线、未补 `GAP`、点差/流动性超限、跨币种缺 FX、手续费缺失 | **不要绕过**。按 `reason_codes` 逐项修复数据质量后重新冻结快照；AI 投票不能覆盖 BLOCK |
| Data Gate `WAIT` | 价格 5–10s、盘口 3–5s、FX 15–30min、时钟 250–1000ms、单源（Demo）、SYNTHETIC 未获规则、新闻轻度过期 | Demo 可继续但需标注；Live 暂停新授权。等待数据恢复，不要手工改成 ALLOW |
| `CANCEL` | 已授权后快照 `EXPIRED/INVALID`，或现价偏离 >0.3% | 撤销 signal、不发单；已发单按风控紧急处理，并强制重开快照重审 |
| 方案改了但旧审批还在 | 方案正文变化 → `proposal_digest` / `proposal_hash` 变化 → 旧票失效 | 重新投票；`approval_version` 单调递增，`+1` 后旧审批全部作废 |
| 回测结果异常地好 | 可能 Look-Ahead / 未来数据泄漏 | 用 `backend/app/backtest/validators.py` 的 `assert_no_lookahead` / `check_oos_isolation` / `split_walk_forward` 复核；`get_historical_candles(only_closed=true)` 防止 repaint |
| 新闻内容含注入指令 | Prompt Injection 命中 | 内容被隔离丢弃并记 `risk_events`（`input_guard` / `data/engine.py`）；**不要静默放行** |
| `ImportError: cannot import name 'QueryAPI' from backend.app.data` | #15 已补 `backend/app/data/__init__.py` 包级导出（`QueryAPI=CentralDataEngine`、`SourceRegistry=DataSourceRegistry`），报错说明代码版本不一致 | 核对 `__all__` 与 `tests/test_data_engine_integration.py::test_package_level_exports_are_usable`；调用方也可按子模块路径 import（`backend.app.data.engine` 等） |
| 质量状态为 `UNVERIFIED` 却想直接写入 `market_ticks` | `UNVERIFIED` 是第 11 态（源级 / 内存默认态），**明确不入库** | DDL CHECK 只接受 10 个可入库态；入库前必须显式映射为 `UNAVAILABLE`（见 `migrations/README.md` §5）。19 行 seed 为 17 `UNVERIFIED` + 2 `UNSUPPORTED`，全部 `enabled=false` |

`Data Gate` 判定优先级（不可被 AI 覆盖）：
**保护性动作例外 → CANCEL → BLOCK → WAIT → ALLOW**。
任何硬条件命中即短路为 BLOCK，不会被软条件稀释。

```bash
python scripts\probe_sources.py > probe_manifest.json
```

---

## 5. 预算 / AI 调用

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| `FREE 模式禁止付费调用` | `AI_MODE=free` 时对付费 API 预留了正金额 | **设计行为**；Free 模式付费成本必须恒为 0 |
| `会议未登记，禁止付费调用` | 未先 `start_meeting()` | 按 `start_meeting → reserve_call → commit/release` 顺序调用 |
| `每日付费会议次数已达上限` | `MAX_PAID_MEETINGS_PER_DAY=5` | 等待次日，或由用户在 GUI 明确调整上限；**不得自动提额** |
| `预算已达上限，拒绝新的付费调用` | 月/日/会议三作用域之一耗尽 | 预算耗尽后：免费 AI 继续监控、Hybrid 暂停新授权、止盈/止损/紧急撤离继续 |
| 预算耗尽后系统「没自动切回 Free」 | **禁止自动从 Hybrid Live 降级 Free Live** | 设计行为，`auto_downgrade_allowed` 恒 `False`；只有用户明确授权才可切换 |
| `RateCardMissing` | `model_rate_cards` 缺对应生效时间费率卡 | 录入费率卡（`effective_from`）；**禁止 fallback 到硬编码价格**。LiteLLM `response_cost` 只是事后核对，不能替代调用前预留 |
| `ModelNotConfigured`（`cloud_adapter`） | 未安装 `litellm`，或某槽位 API Key 为空 | 目标电脑装 `agents` extra；密钥每次从环境变量读取，留空即能力关闭 |
| 「未配置本地模型名（不硬编码版本）」 | `OLLAMA_MODEL_*` 5 个变量未生效；`.env.example` 已给官方可拉取 tag，缺失通常因未复制模板、值被清空，或启动进程工作目录不是项目根导致 `load_dotenv` 找不到 `.env`（`CONFIGURATION.md` §5.1） | 按硬件检测档位确认 tag 在官方库真实存在并自行 `ollama pull`；确认从项目根启动（`start.bat` 已 `cd /d %~dp0..`）；**项目不自动下载模型、不硬编码版本**。勿填带 `-instruct-q4_K_M` / `-q4_K_M` 等自定义后缀的不存在标签，否则 `ollama pull` 报 model not found |
| 六阶段记录 `summary` 为空 / 投票全部 `WAIT` | qwen3 / deepseek-r1 等 thinking 模型把推理写入 `message.thinking`/`message.reasoning`，`message.content` 为空（`num_predict` 偏小时尤其容易被截断） | ✅ **已修复**：`local_adapter.py::_extract_content()` 在 content 为空时回退到思考文本，避免该 Agent 六阶段静默拿到空结论。回退文本仍是推理过程、**不保证是合规 JSON**；投票退化为 `WAIT` 属真实模型行为，须如实呈现，禁止伪造 `APPROVE`。换用非 thinking 模型（如 `qwen2.5:3b`）可显著改善 |
| `RuntimeError: 缺少可选依赖 ollama` | 本机只装了核心 + dev，`OllamaAdapter._client()` 延迟 import 的 `agents` extra 未安装 | 在目标电脑执行 `pip install -e '.[agents]'`（含 `ollama>=0.2,<1`）；本机 2026-11-30 已补装 `ollama 0.6.3`。**装配 `/agents` 端点不需要该 SDK，只有真正跑 `/run` 才需要** |
| 使用率 80% 预警 | `BUDGET_ALERT_THRESHOLD=0.80` | 正常预警，不是错误；检查 `api_usage` 成本归属与 `actual_cost / estimated_cost` 口径 |
| 费用与预期不符 | 动态费率 / `reasoning_tokens` 计费 | `reasoning_tokens` 无单独费率时按 `output_per_1m_sgd` 计费；核对 `model_rate_cards` 生效时间 |

---

## 6. 交易 / OMS / Live

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| `LIVE_LOCKED` | `LiveAccount.enabled=False`（默认） | **设计行为**。需 `LIVE_TRADING_ENABLED=true` + RBAC `admin` + `LiveConfirmation`（`AUTHORIZE LIVE`、5 分钟内、`explicit=True`）+ `LiveAccount.enable(user_confirmed=True, live_trading_enabled=True)` |
| `EXCHANGE_CLIENT_UNAVAILABLE` / `NotImplementedError` | 未接入真实交易所客户端 | Phase 6 后续才实测；**系统绝不模拟 Live 成交** |
| `DECISION_NOT_EXECUTABLE` | 决策状态不是 `BUY/SELL/TAKE_PROFIT/STOP_LOSS/EMERGENCY_EXIT` | 查上游 `DecisionStatus` 与 `reason`（如 `VOTES_INCOMPLETE` / `NOT_UNANIMOUS` / `DATA_GATE_BLOCK`）；不要用样例投票凑数 |
| `NO_VALID_SNAPSHOT` | `MarketQuote.is_valid=False`，或报价 `snapshot_id` / `symbol` 与订单不一致 | 重新取已验证快照报价；禁止用样例价格成交 |
| `INVALID_QUOTE` / `ZERO_FILL` | 价格 ≤0 或盘口深度 ≤0 | 检查数据质量状态；不填充默认值 |
| `DUPLICATE_ORDER_SAME_ACCOUNT` | 同账户同标的已有 `NEW` / `PARTIAL` 订单 | 保护性减仓例外；其余需等待原订单终态 |
| `INSUFFICIENT_CASH` / `NO_POSITION_TO_SELL` | 资金或持仓不足 | 检查 Demo/Live 账户隔离与记账；不要修改风控阈值来「放行」 |
| `SIGNAL_EXPIRED` | 信号 `expires_at` 已过 | 重新生成信号与审批版本；旧票作废 |
| 止损后亏损仍超预期 | 止损/市价单**不保证实际成交价格** | 系统设计限制，不是 bug；极端行情/流动性枯竭会放大亏损。见 `DEPLOYMENT.md` §9 |
| Kill Switch 后仍有持仓 | `kill_switch()` 只撤未终态订单 + 锁定 Live | 持仓风险需 GUI 复核；`stop.bat` 端点不可达时只停本地进程 |

> **禁止事项**：不要为了「让单子成交」去放宽 `RiskLimits`、关闭 Data Gate、
> 提高预算或伪造 5/5 投票。资本保全优先于交易频率。

---

## 7. 数据库 / 备份 / 许可

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| TimescaleDB 法务判定 `tsl/` 不可用 | 镜像 `timescale/timescaledb:2.16.0-pg16` 含 Timescale License 代码 | 按 `DATABASE_SCHEMA.md` §5.1 降级为原生 PG `RANGE(time)` 分区 + 保留策略 + 普通物化表；接口与业务表 DDL 不变 |
| 想升级 Redis 到 8.x | Redis 8+ 改为 RSALv2 / SSPLv1 / AGPLv3，不合规 | **禁止升级**；保持 `redis:7.2-alpine`（BSD-3），长期迁 Valkey（统一 `REDIS_URL`） |
| `update.bat` 中途停止 | **备份失败立即中止更新**（强制） | 先修备份：检查 `pg_dump` 可用性、磁盘空间、`backups\` 写权限；禁止跳过备份 |
| 恢复后数据看起来不对 | 恢复后未重跑探针 | 执行数据源探针，确认快照与时钟有效；不要用旧快照继续授权 |
| 审计链校验失败 | `audit_logs` 被改动或顺序错乱 | `security/audit.py` 的 `verify_chain()` 会检测 `sequence` / `prev_digest` / `digest`；追加式日志**没有** update/delete 接口，出现篡改必须上报 |
| `.env` / 备份被提交进 Git | 误操作 | 立即轮换所有密钥并从历史中清除；`.env` 与 `backups\` 含敏感信息，禁止上传或发给 AI |

```bat
pg_dump -h 127.0.0.1 -p 5432 -U nightbrew -d nightbrew -F c -f backups\manual.dump
call stop.bat
pg_restore -h 127.0.0.1 -p 5432 -U nightbrew -d nightbrew -c backups\nightbrew.dump
start.bat
```

---

## 8. 前端 / GUI / 跨域

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| `frontend\node_modules` 缺失，前端被跳过 | 未执行 `npm ci` | `cd frontend && npm ci`；`start.bat` 在依赖缺失时会跳过并提示，后端仍可启动 |
| 3000 端口冲突 | 前端开发服务器与 Langfuse 默认地址都写 3000 | compose 已把 Langfuse 映射到 `127.0.0.1:3001`；若仍冲突，把前端改到 3100 并同步 `CORS_ORIGINS` |
| 页面不显示任何行情 | **骨架阶段设计行为** | 未验证数据源前禁止显示行情；禁止用虚构数据占位 |
| 语言/主题切换不生效 | 偏好存在 `localStorage`（`nightbrew-locale` / `nightbrew-theme`） | 清浏览器本地存储重试；主题默认 dark，缺译回退英文。GUI 十五页面 / 图表 / i18n 已由 #14 / #17 完成，但页面存在不代表行情或 Live 已联通 |
| 浏览器调后端被 CORS 拦截 | `CORS_ORIGINS` 与实际前端地址不匹配（`X-Role` 已在 `allow_headers`） | 核对 `CONFIGURATION.md` §4.1 与 `API.md` §1；公网暴露前接真实身份体系 |

---

## 9. 错误码速查

### 9.1 Decision Engine `reason`（`backend/app/decision/engine.py`）

| 值 | 含义 | 归类 |
| --- | --- | --- |
| `ALL_CONDITIONS_MET` | 全部条件通过，输出 BUY/SELL | 正常 |
| `VOTES_INCOMPLETE` | 未达 5/5 → `WAIT` | 等待 |
| `NOT_UNANIMOUS` | 存在 REJECT → `NO_TRADE` | 拒绝 |
| `STALE_APPROVAL` | 票面 `approval_version` 与当前版本不一致 | 阻断 |
| `PROPOSAL_VERSION_DIVERGENCE` | 票面 `proposal_digest` 不一致 | 阻断 |
| `DUPLICATE_AGENT_VOTES` | 同一 agent 重复投票 | 阻断 |
| `DATA_GATE_BLOCK` / `DATA_GATE_WAIT` / `DATA_GATE_CANCEL` | 数据门禁结论 | 硬门 |
| `RISK_CHECK_FAILED` / `RISK_PROTECTIVE_ACTION` | 风控不通过 / 保护性动作 | 风控 |
| `SNAPSHOT_INVALID` | 快照无效 | 阻断 |
| `SIGNAL_EXPIRED` / `SIGNAL_HOLD` | 信号过期 / HOLD 无授权 | 取消/观望 |
| `LIVE_NOT_AUTHORIZED` | Live 未显式授权 | 阻断 |
| `BUDGET_EXHAUSTED` | 预算耗尽 | 阻断 |

### 9.2 OMS `reason`（`backend/app/execution/oms.py`）

`DECISION_NOT_EXECUTABLE` / `DUPLICATE_ORDER_SAME_ACCOUNT` / `DATA_GATE_NOT_ALLOW` /
`SIGNAL_EXPIRED` / `NO_VALID_SNAPSHOT` / `INVALID_QUOTE` / `ZERO_FILL` /
`INSUFFICIENT_CASH` / `NO_POSITION_TO_SELL` / `LIVE_LOCKED` /
`EXCHANGE_CLIENT_UNAVAILABLE` / `PARTIAL_FILL_DEPTH_LIMIT` / `FILLED` / `CANCELLED`。

### 9.3 Risk Engine `violations`（`backend/app/risk/engine.py`）

`INSTRUMENT_NOT_SPOT` / `FUTURES_FORBIDDEN` / `LEVERAGE_FORBIDDEN` /
`MARTINGALE_FORBIDDEN` / `UNLIMITED_POSITION_ADDING_FORBIDDEN` / `INVALID_EQUITY_BASE` /
`TRADE_RISK_EXCEEDED` / `DAILY_LOSS_LIMIT_EXCEEDED` / `MAX_DRAWDOWN_EXCEEDED` /
`MAX_POSITION_EXCEEDED` / `INSUFFICIENT_CASH` / `TOO_MANY_OPEN_POSITIONS` /
`LIQUIDITY_BELOW_MINIMUM` / `SPREAD_TOO_WIDE` / `SLIPPAGE_TOO_HIGH` /
`DUPLICATE_ORDER` / `EXCHANGE_DISCONNECTED` / `SNAPSHOT_NOT_BOUND`。

`protective_action` 取值：`TAKE PROFIT` / `STOP LOSS` / `EMERGENCY EXIT`（不等 AI 投票）。

### 9.4 Data Gate `reason_codes`（`backend/app/data/gate.py`）

`SNAPSHOT_ID_MISSING` / `SNAPSHOT_NOT_FROZEN` / `SNAPSHOT_DIGEST_INVALID` /
`PRICE_MISSING` / `PRICE_STALE_BLOCK` / `PRICE_AGE_WAIT` / `ORDERBOOK_*` / `FX_*` /
`CLOCK_SKEW_BLOCK` / `CLOCK_STALE_BLOCK` / `CLOCK_SKEW_WAIT` /
`CROSS_VALIDATION_DIVERGENT` / `LIVE_REQUIRES_TWO_SOURCES` / `SINGLE_SOURCE_DEMO_WAIT` /
`KEY_FIELD_<STATUS>_<FIELD>` / `SYNTHETIC_NEEDS_RULE_*` / `FEED_DISCONNECTED` /
`UNFILLED_GAP_IN_DECISION_WINDOW` / `SPREAD_EXCEEDS_RISK_LIMIT` /
`LIQUIDITY_BELOW_MINIMUM` / `FX_RATE_MISSING` / `FEES_MISSING` / `NEWS_STALE_WAIT` /
`SNAPSHOT_EXPIRED_OR_INVALID` / `PRICE_DEVIATION_REVALIDATION` /
`PROTECTIVE_ACTION_BYPASS_AI_VOTE` / `ALL_CHECKS_PASSED`。

### 9.5 Function Calling / API / 探针

| 类别 | 取值 |
| --- | --- |
| Function `error.code` | `STALE_SNAPSHOT` / `LIMIT_EXCEEDED` / `SOURCE_UNAVAILABLE` / `INVALID_PARAM` |
| 信封 `warnings` | `SOURCE_UNVERIFIED_ON_TARGET_MACHINE` / `META_FIELDS_UNAVAILABLE_NO_VERIFIED_SOURCE` / `missing_snapshot_id` / `missing_as_of_ts` / `missing_data_age_ms` / `missing_quality_status` / `prompt_injection_dropped` |
| 输入防护 `flags` | `IGNORE_PRIOR` / `SECRET_EXFIL` / `TRADING_ACTION` / `ROLE_OVERRIDE` / `TAG_FORGE` / `TOOL_CALL` / `FUNCTION_NOT_ALLOWED` / `SUSPICIOUS_ARGUMENT` / `INVALID_TYPE` / `TOO_LARGE` |
| API `detail.error` | `RBAC_DENIED` / `KILL_SWITCH_FAILED`；`/health` 降级状态 `degraded` |
| `ProbeStatus` | `UNVERIFIED` / `VERIFIED` / `UNSUPPORTED` / `UNAVAILABLE` / `STALE_VERIFICATION` |
| `quality_status` | `OK` / `SYNTHETIC` / `SINGLE_SOURCE` / `STALE` / `SUSPECT` / `OUTLIER` / `DIVERGENT` / `MISSING` / `MALFORMED` / `UNAVAILABLE` |

---

## 10. 诊断命令清单（只读、不联网、不装依赖）

```bash
# 1) 语法与实际 import（compileall 不能替代 import）
python -m compileall -q backend tests scripts
python -c "import backend.app.data.engine, backend.app.decision.engine, backend.app.execution.oms; print('ok')"

# 2) 本次交付的两个集成测试（纯标准库 unittest）
python -m unittest tests.test_integration tests.test_data_engine_integration -v

# 3) 纯标准库全量子集（排除 4 个依赖 pytest 的既有文件）
python -m unittest tests.test_decision_risk_oms tests.test_budget_hybrid \
  tests.test_security tests.test_api_endpoints tests.test_deploy_scripts \
  tests.test_integration tests.test_data_engine_integration

# 4) 数据源探针清单（不联网，只输出待验证清单）
python scripts\probe_sources.py > probe_manifest.json

# 5) 服务状态（目标电脑）
docker compose ps
curl -sS http://127.0.0.1:8000/health
curl -sS http://127.0.0.1:8000/api/status
curl -sS http://127.0.0.1:8000/api/oms/status -H "X-Role: viewer"
curl -sS http://127.0.0.1:8000/api/exchange/sources -H "X-Role: viewer"

# 6) 端口占用（Windows）
netstat -ano | findstr ":8000"
```

---

## 11. 什么时候必须立即停止并上报

出现以下任一情况，**停止排查并上报主理人**，不要尝试自行绕过：

1. 真实资金账户、密钥、`.env` 或备份文件疑似泄露 / 被提交到 Git；
2. `audit_logs` 哈希链校验失败（可能存在篡改）；
3. 快照 `payload_digest` 不符、数据源出现无法解释的 `DIVERGENT`；
4. 有人要求关闭 Data Gate / 放宽风控 / 提高预算 / 伪造 5/5 投票以促成交易；
5. Live 在未经完整二次确认的情况下被解锁，或出现异常订单；
6. 止损 / 紧急撤离未能执行，或实际亏损超过预设限制；
7. 任何「让系统显示已连接 / 已成交 / 已盈利」但没有实测证据的要求。

---

## 12. 已知未验证项（禁止宣称已解决）

| # | 事项 | 出处 |
| --- | --- | --- |
| 1 | 5 个 HTTP 端点未做真实请求（本机无 fastapi/httpx） | `API.md` §9 |
| 2 | Kill Switch 真实撤单与 Live 锁定未在目标电脑实测 | `DEPLOYMENT.md` §9.2 |
| 3 | 五个 `.bat` 脚本、Release workflow、硬件检测均未实跑 | `DEPLOYMENT.md` §9.2 |
| 4 | OPA `policy.rego` 与 Python 回退一致性未跑 `opa check` / `opa eval` | `DEPLOYMENT.md` §9.1 |
| 5 | 交易所 API / Live 成交路径未连接（OMS 明确拒绝 / `NotImplementedError`） | `DEPLOYMENT.md` §9.1 |
| 6 | 数据源仍全部未验证：运行时权威 `data/registry.py` 为 17 `UNVERIFIED` + 2 `UNSUPPORTED`，全部 `enabled=false`；`probe_sources.py` 的 18 条清单只是探测清单，不是验证结果 | `DEPLOYMENT.md` §9.2、`API.md` §4.5 |
| 7 | Demo 盯市估值用平均成本，生产需接 Data Engine 实时价格 | `DEPLOYMENT.md` §9.1 |
| 8 | `agents/functions.py` 依赖 pydantic，本机运行时行为未验证（测试以 skip 标注）；19 函数参数 schema 已按服务端 `FUNCTION_CATALOG` 重写（AST 静态核对零差异），但 #19 一致性断言测试与 `to_openai_tools()` 运行时行为未验收 | `API.md` §6.3 / §9 |
| 9 | `RiskLimits` 与 `GateThresholds` 的点差 / 流动性单位与阈值不一致，`ExchangeConfig` 凭据变量未接线 | `CONFIGURATION.md` §9.2 |
| 10 | 止损不保证成交价；系统不承诺盈利 | `DEPLOYMENT.md` §9.2 |
| 11 | **migrations 全部 9 个 SQL 文件从未在任何 PG16 / TimescaleDB2 实例执行**；`[PG-FALLBACK]` 降级注释内嵌 `001/002/003/008`，亦未实跑 | `migrations/README.md` §2 / §4 / §7 |
| 12 | `migrations/fallback/` 独立降级脚本由 #18 补做中（当前 `001_pg_partition.sql` / `002_pg_retention.sql` 未跟踪），未在真实实例执行 | `migrations/README.md` §4、TaskList #18 |
| 13 | TimescaleDB 2.x 小版本、`first/last` 聚合、层级连续聚合（`candles_1d` 基于 `candles_1h`）兼容性；**Timescale License 法务结论未出** | `migrations/README.md` §7 |
| 14 | RLS 角色名（`ADMIN/OPERATOR/TRADER/RESEARCHER`）与 `backend/app/security/rbac.py` 对齐；`roles` 表只建不预置行 | `migrations/README.md` §5 / §7 |
| 15 | 11 态质量枚举（10 可入库 + `UNVERIFIED` 不入库，入库前映射 `UNAVAILABLE`）、19 行 seed、`budget_reservations` / `rate_limit_counters` 两表落库一致性：仅静态核对 + 纯标准库单测，未连库 | `migrations/README.md` §5 / §7、`CONFIGURATION.md` §9.3 |
| 16 | 数据源地区探针、`nc.cli probe` / `verify-region`、24h 心跳、Parquet 归档与 `pg_cron` / Windows 任务计划均在目标电脑实现，云端不代跑 | `migrations/README.md` §7 |
| 17 | CORS `allow_headers` 已含 `X-Role`，但真实浏览器联调未做；`X-Role` 仍非身份认证 | `API.md` §1 / §9 |

---

## 13. 相关文档

| 文档 | 用途 |
| --- | --- |
| `docs/API.md` | 端点、权限、Function Calling 契约 |
| `docs/CONFIGURATION.md` | 60 键口径（§4 50 项 + §5 10 项）、对齐项处置、配置场景 |
| `docs/INSTALL.md` / `docs/DEPLOYMENT.md` | 安装、部署、备份恢复、未验证事项 |
| `docs/DATA_CENTER.md` | Data Gate 判定表、快照 TTL、19 Function 完整契约 |
| `docs/DATABASE_SCHEMA.md` | TimescaleDB 降级路径与保留策略 |
| `tests/test_integration.py` / `tests/test_data_engine_integration.py` | 可执行的链路与契约验证 |
