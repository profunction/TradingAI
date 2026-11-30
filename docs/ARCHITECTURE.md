# Nightbrew AI Trading Terminal — 系统架构设计

> 版本：v1.0（Phase 1） | 日期：2026-11-30 | 作者：tech-engineer（程远）
> 依据：`MASTER_PROMPT.md`、`docs/OPEN_SOURCE_RESEARCH.md`、`docs/DATA_CENTER.md`
>
> **标注约定**：`【假设】` = 云端设计假设，未被目标电脑验证；`【目标机验证】` = 必须在目标 Windows 电脑实测后才能启用；`【已核查】` = 已通过官方文档/GitHub API 核实。

---

## 1. 架构总览与核心原则

### 1.1 六条不可逾越的边界

| # | 边界 | 落地机制 |
| --- | --- | --- |
| B1 | **AI 只有研究与投票权，没有下单权** | AI 只能调用 `submit_vote()` 与只读 Function；下单接口不在 AI 工具白名单内。最终授权由 OPA Decision Engine 输出。 |
| B2 | **数据不合法 ⇒ 不允许任何新授权** | Central Data Engine 的 Data Gate 是 Decision Engine **之前的独立确定性检查**（非 AI 可覆盖的软检查），输出 `ALLOW/WAIT/BLOCK/CANCEL`；`STALE/MISSING/DIVERGENT/UNAVAILABLE` 一律 `BLOCK/CANCEL`。 |
| B3 | **Demo 与 Live 完全隔离** | 独立账户 ID、独立 OMS 实例、独立仓位/订单/风控表、独立开关；资金路径无交叉引用。 |
| B4 | **一致快照，独立验证** | 同一轮研究绑定同一 `snapshot_id`（格式 `SNP-{yyyyMMddTHHmmssSSSZ}-{FREE\|HYBRID\|SYSTEM}-{SEQ:04d}`）；`research_sessions` 强制绑定，`agent_analysis`/`votes`/`evidence_packages`/`signals` 全部引用同一 ID。Agent 可另发 `query_id` 做独立取数，但必须单独记录，不得覆盖共享快照。 |
| B5 | **止损/紧急撤离不等待 AI 投票** | Risk Engine 的 Kill Switch 与保护性平仓是独立于研究图的同步路径。 |
| B6 | **未验证即未连接** | 所有外部源默认 `UNVERIFIED`；GUI 禁止将配置存在显示为连接成功。 |

### 1.2 分层视图

```
┌─────────────────────────────────────────────────────────────────────┐
│ L6 展示层   Next.js GUI（15 页）+ shadcn/ui + Lightweight Charts    │
├─────────────────────────────────────────────────────────────────────┤
│ L5 应用层   FastAPI REST / WebSocket / SSE · Auth · RBAC · Audit   │
├─────────────────────────────────────────────────────────────────────┤
│ L4 决策层   OPA Decision Engine  │  Risk Engine  │  OMS / Broker    │
│            （授权）              （数值风控）     （下单/幂等）      │
├─────────────────────────────────────────────────────────────────────┤
│ L3 智能层   LangGraph 研究图 · Ollama(5免费) · LiteLLM(5付费)       │
│            Budget Controller · Evidence Package · Trace/审计        │
├─────────────────────────────────────────────────────────────────────┤
│ L2 数据层   Central Data Engine（Source Adapter→Normalize→Quality  │
│      →Snapshot Manager→Query API→Data Gate）+ Redis7.2/Valkey + PG  │
├─────────────────────────────────────────────────────────────────────┤
│ L1 执行层   Strategy Adapters（Hummingbot/OctoBot/Freqtrade/NFI）  │
│            · Exchange Adapters（CCXT + 官方 API）· Backtest Engine  │
├─────────────────────────────────────────────────────────────────────┤
│ L0 基础设施 Docker Compose · PG/TimescaleDB · Redis7.2/Valkey · 监控 │
│            · GitHub Actions CI · 一键脚本 · 备份/恢复               │
└─────────────────────────────────────────────────────────────────────┘
```

**依赖方向严格自上而下**：L3 不得直接调用 L4 的下单接口；L1 的策略不得直接写 L2 的授权状态；L6 不得直连数据库。

**与现有代码骨架的路径对齐**：表中的 `core/*` 是**逻辑分层代号，不是新增顶层目录**。实际落地映射为 M01→`frontend/`，M02→`backend/app/main.py`，M03→`backend/app/data/`，M04→`backend/app/db/`，M05→`backend/app/agents/`，M08→`backend/app/decision/`，M09→`backend/app/risk/`，M10→`backend/app/execution/`，M11→`backend/app/strategies/`，M14→`infra/`。新增子包（如 `budget/`、`llm/`、`backtest/`）由 code-programmer 在 `backend/app/` 下创建。

---

## 2. 模块清单（按 Phase 交付）

| 模块 ID | 模块 | 职责 | 关键实现 | 阶段 | 状态 |
| --- | --- | --- | --- | --- | --- |
| M01 | `web/` GUI | 15 个页面、实时图表、AI 会议室、信号卡、成本页 | Next.js + shadcn/ui + Lightweight Charts | P1（骨架）/P4（信号） | 【假设】云端可建骨架，图表交互需目标机验证 |
| M02 | `api/` BFF | REST、WebSocket 推送、鉴权、审计中间件 | FastAPI + Pydantic | P1 | 【假设】 |
| M03 | `core/data/` Central Data Engine | 采集、规范化、质量、快照、查询、Data Gate | 详见 `DATA_CENTER.md` | P1（接口与 Mock 单测） | 【目标机验证】数据源真实性 |
| M04 | `core/storage/` | PostgreSQL + TimescaleDB 可选扩展 + Redis 7.2 / **Valkey** 热缓存 | SQLAlchemy + Alembic 迁移 | P1 | 【已核查】compose 已锁 `redis:7.2-alpine`（BSD-3，合规）；禁止升 8.x，长期迁 Valkey |
| M05 | `core/agents/` | 六阶段 LangGraph 图、5 免费 Agent、讨论与投票 | LangGraph + Ollama HTTP API | P2 | 【目标机验证】本地模型速度与质量 |
| M06 | `core/llm/` | LiteLLM 网关、Evidence Package 组装、Function Calling 白名单 | LiteLLM（非 enterprise 目录） | P3 | 【已核查】主目录 MIT，价格动态 |
| M07 | `core/budget/` | Budget Controller：预预留、并发锁、限流、降级 | **`budget_ledger` 行锁 + version 乐观并发**；费率读 `model_rate_cards.effective_from`，禁止硬编码；Redis/Valkey 仅做缓存计数 | P3 | 【数据侧契约已定义】 |
| M08 | `core/decision/` | OPA Rego 策略评估，输出 BUY/SELL/WAIT/BLOCK… | OPA（HTTP/gRPC） | P4 | 【已核查】Apache-2.0 |
| M09 | `core/risk/` | 仓位、回撤、滑点、流动性、Kill Switch | 确定性 Python 规则 + 单测 | P4 | 【假设】参数需回测校准 |
| M10 | `core/oms/` | 中央订单管理、幂等键、Demo/Live 隔离、成交回写 | 单一 OMS 实例 + 双账户上下文 | P4（Demo）/P6（Live） | 【假设】Live 默认锁定 |
| M11 | `core/strategy/` | Strategy Adapter 框架 + 市场状态分类 | Adapter Pattern（§7） | P4 | 【已核查】GPL 项目进程隔离 |
| M12 | `core/backtest/` | 回测、Walk-Forward、蒙特卡洛、Free/Hybrid 对比 | 自建事件驱动回测器 + Freqtrade 桥接（可选） | P5 | 【假设】防 Look-Ahead 需测试 |
| M13 | `core/security/` | 密钥加密、RBAC、审计、Prompt Injection 防护、限流 | cryptography + 白名单 + 输入消毒 | P6 | 【已核查】密钥禁止入 Git |
| M14 | `infra/` | Compose、CI、迁移、一键脚本、备份恢复 | Docker Compose + GitHub Actions + Inno Setup | P1（骨架）/P6（安装包） | 【目标机验证】Windows 安装 |

---

## 3. 端到端数据流图

```mermaid
flowchart TB
    subgraph EXT[外部世界]
      EX[交易所 REST/WS<br/>OKX/Coinbase/Kraken/...]
      AX[辅助数据<br/>CoinGecko/FRED/新闻/监管]
    end

    subgraph DC[Central Data Engine - L2]
      SA[Source Adapter<br/>CCXT + 官方直连]
      NO[Normalizer<br/>Canonical Record 8 字段]
      QG[Quality Gate<br/>去重/异常/缺失/时同步]
      CV[Cross Validator<br/>多源共识]
      SM[Snapshot Manager<br/>不可变 snapshot_id]
      QA[Query API<br/>19 个只读 Functions<br/>≤8KB / 上限 32KB]
      VG[(Data Gate<br/>ALLOW/WAIT/BLOCK/CANCEL)]
      CACHE[(Redis 7.2 / Valkey 热缓存)]
      TS[(PostgreSQL<br/>+ 可选 TimescaleDB)]
    end

    subgraph AI[L3 智能层]
      LG[LangGraph 研究图<br/>6 阶段 / 最多 3 轮]
      FREE[5x Ollama 本地模型]
      PAID[5x LiteLLM 付费模型]
      EP[Evidence Package]
      BC[Budget Controller]
      TR[轻量 Trace / 审计表]
    end

    subgraph DEC[L4 决策与执行]
      RISK[Risk Engine<br/>数值风控 + Kill Switch]
      OPA[OPA Decision Engine<br/>Rego 授权]
      OMS[中央 OMS<br/>幂等 / 双账户隔离]
      DEMO[(Demo 账户)]
      LIVE[(Live 账户<br/>默认锁定)]
    end

    subgraph UI[L5-L6 展示]
      API[FastAPI REST/WS]
      WEB[Next.js GUI<br/>15 页 / 图表 / 会议室]
    end

    EX --> SA
    AX --> SA
    SA --> NO --> QG --> CV --> SM
    SM --> CACHE
    SM --> TS
    SM --> QA
    QA --> LG
    LG <--> FREE
    LG <--> PAID
    PAID --> BC
    LG --> EP --> TR
    SM --> VG
    EP --> VG
    VG --> OPA
    RISK --> OPA
    OPA --> OMS
    OMS --> DEMO
    OMS --> LIVE
    OMS -->|成交/持仓回写| RISK
    OMS -->|成交/持仓回写| API
    CACHE --> API
    TS --> API
    API --> WEB
    WEB -->|用户授权/预算设置/停止指令| API --> OMS

    style VG fill:#ffe4b5,stroke:#d2691e
    style OPA fill:#ffd6d6,stroke:#c00
    style RISK fill:#ffd6d6,stroke:#c00
    style LIVE fill:#f0f0f0,stroke:#999,stroke-dasharray: 5 5
```

**关键路径说明**：
- 研究图只能经 `Query API` 读数据；AI 工具白名单中没有 `place_order`。
- `Data Gate` 必须输出 `ALLOW`（其余 `WAIT/BLOCK/CANCEL` 直接终止），且 `Risk Engine` 通过，`OPA` 才可能输出 `BUY/SELL`。
- `Kill Switch` 路径：Risk Engine → OMS 直接平仓/撤单，**不经过 LangGraph、不等待投票**。

**数据侧契约对齐（与 data-analyst 的 `DATA_CENTER.md` / `DATABASE_SCHEMA.md` 一致）**：
- Function Calling 共 19 个，**全部只读**，无下单/撤单/转账函数；默认响应 ≤8KB、硬上限 32KB；每个返回都带 `snapshot_id`、`as_of_ts`、`data_age_ms`、`quality_status`。
- 数据模型：PG16 + TimescaleDB 2；hypertable = `market_ticks` / `candles` / `orderbook_snapshots` / `fx_rates`；连续聚合 `candles_1h`、`candles_1d`；压缩 + 保留 + Parquet 归档。**若 legal-advisor 判定 Timescale License 不可用，按 `DATABASE_SCHEMA.md` §5.1 降级为原生 PG RANGE(time) 分区 + 保留策略 + 普通物化表；接口与业务表 DDL 不变，不影响 Phase 4/5。**
- 关键支撑表：`data_source_registry`（默认全 `UNVERIFIED`）、`fx_rates`、`data_quality_events`、`model_rate_cards`、`budget_ledger`、`account_balances`。
- 所有外部源在目标电脑验证前 `enabled=false`，架构图与 GUI 均不得显示为已连接。

---

## 4. Cloud-First 开发与部署流

```mermaid
flowchart LR
    A[当前电脑<br/>仅写代码/文档] -->|git push| B[(GitHub 私有仓库<br/>profunction/TradingAI)]
    B --> C[GitHub Actions<br/>lint / pytest / 类型检查 / 依赖审计]
    C -->|绿| D[云端产物<br/>镜像/构建清单/Release 草稿]
    D -->|目标电脑下载| E[install.bat<br/>硬件检测 + 依赖 + 模型]
    E --> F[本地探针 nc.cli probe<br/>数据源/交易所/地区验证]
    F -->|全通过| G[start.bat<br/>启动系统]
    F -->|有失败| H[GUI 显示 UNVERIFIED<br/>禁用对应交易对]
    G --> I[目标电脑实测<br/>模型性能/延迟/回测]
    I -->|问题反馈| A
    D -->|打 Tag| J[GitHub Releases<br/>NightbrewSetup.exe + SHA256]
    J -->|update.bat| E
```

**硬性规则**：
1. 当前电脑**禁止**安装 Docker / Ollama / 模型 / 项目运行依赖；云端只做静态检查与纯逻辑单测。
2. 仓库必须在 GitHub Settings 改为 **Private** 后推送；禁止提交 API Key、密码、真实账户资料、大模型文件。
3. 每阶段结束 Commit + Push；Actions 红则不得进入下一 Phase。
4. `install.bat` 先做硬件检测（`CPU/RAM/GPU/VRAM/磁盘`），再决定模型档位；**不按当前电脑配置设计最终系统**。
5. `update.bat` 更新前自动备份数据库与配置；`stop.bat` 必须能触发 Kill Switch。
6. 云端无法完成的事项（模型实测、交易所地区资格、延迟）一律列入 `docs/OPEN_SOURCE_RESEARCH.md` 第 6 节清单。

---

## 5. Agent 研究流程（六阶段）

```mermaid
stateDiagram-v2
    [*] --> Trigger: 事件触发(突破/量异常/新闻/持仓风险)
    Trigger --> Snapshot: 绑定 snapshot_id
    state "1 Independent Analysis\n独立分析(禁看他人结论)" as S1
    state "2 Peer Review\n相互审核" as S2
    state "3 Cross Verification\n交叉验证(原始数据/指标重算)" as S3
    state "4 Debate\n辩论(最多3轮)" as S4
    state "5 Revision\n修订(保留反对意见)" as S5
    state "6 Final Vote\n最终投票" as S6
    Snapshot --> S1
    S1 --> S2
    S2 --> S3
    S3 --> S4
    S4 --> S5: 存在分歧且未超3轮
    S5 --> S4
    S4 --> S6: 分歧解决/达上限
    S6 --> Verdict{全员一致?}
    Verdict -->|否| WAIT: WAIT / NO TRADE
    Verdict -->|是| Expiry{方案仍有效?}
    Expiry -->|否| ReTrigger: 重新检查交易条件
    Expiry -->|是| DataGate: 送 Data Gate + Risk Engine
    ReTrigger --> Snapshot
    DataGate --> OPA: 独立风险审核 → 授权判定
    WAIT --> [*]
    OPA --> [*]
```

### 5.1 两种模式的投票门槛

| 模式 | 研究层 | 审核层 | 通过条件 | API 费用 |
| --- | --- | --- | --- | --- |
| **Hybrid** | 5 免费 AI 独立研究 + 互相审核 | 5 付费 AI 独立审核 + 交叉验证 + 辩论 | **5/5 付费同意同一版本方案**；免费层有分歧但数据质量与初筛风险通过时仍可上报 | S$15/月上限，调用前预留 |
| **Free** | 5 免费 AI 独立研究 + 互相审核 + 交叉验证 | 同层互审 | **5/5 免费同意** | 零 |

- 免费 AI 在 Hybrid 中**无最终投票权**；付费层结论不回传免费层重投。
- 任何真实数据错误或风险违规，无论投票结果，一律 `BLOCK`。
- 方案一旦修改，**旧版本全部审批失效**（`approval_version` + 内容哈希绑定）。
- 反对意见必须完整保留（`dissent[]` 字段），禁止只留共识。

### 5.2 每阶段强制记录字段

`agent_id`、`model_id`、`stage`、`snapshot_id`、`data_version`、`independent_output`、`support_evidence[]`、`dissent_evidence[]`、`peer_reviews[]`、`revision_log[]`、`final_conclusion`、`started_at`、`finished_at`、`input_tokens`、`output_tokens`、`cached_tokens`、`reasoning_tokens`、`api_calls`、`actual_cost`、`estimated_cost`。

### 5.3 事件驱动，禁止高频 LLM

普通程序 + 量化策略 24/7 监控；只有触发条件成立才启动研究图。套利与紧急风控走快速路径，不等待 LLM。若研究结束时价格已变化超过阈值，方案自动过期并重新取快照。

---

## 6. Decision Engine 与 Risk Engine 边界

| 维度 | OPA Decision Engine（策略授权） | Risk Engine（数值风控） |
| --- | --- | --- |
| 形态 | Rego 策略文件，版本化、可单测 | 确定性 Python 规则 + 参数表 |
| 输入 | `votes[]`、`approval_version`、`snapshot_valid`、`data_gate ∈ {ALLOW,WAIT,BLOCK,CANCEL}`（仅 `ALLOW` 放行）、`risk_report`、`budget_ok`、`live_authorized`、`signal_not_expired`、`mode` | 账户净值、持仓、订单簿深度、点差、滑点、成交历史、市场状态 |
| 判定 | 「是否满足全部必要条件」——布尔策略 | 「风险数值是否超限」——计算 + 阈值 |
| 输出 | `BUY/SELL/HOLD/WAIT/NO TRADE/BLOCK/CANCEL/TAKE PROFIT/STOP LOSS/EMERGENCY EXIT` | `risk_report{pass, violations[]}` + 保护性动作指令 |
| 能否被 AI 覆盖 | **否** | **否** |
| 谁能改 | 用户（GUI）+ 代码发布（CI 审核）；AI 无写权限 | 用户 + 回测校准；AI 无写权限 |
| 默认规则 | 5/5 同意、数据有效、未过期、预算内、Live 已授权 | Spot Only、禁杠杆/期货/Martingale、单笔 0.5%、日损 1%、回撤 5%、最大仓位/最低流动性/点差/滑点、防重复下单、Kill Switch |

**典型流程**：`Risk Engine` 先算 `risk_report` → 与投票/数据/预算事实一起交给 `OPA` → OPA 输出最终状态 → `OMS` 只在状态为 `BUY/SELL/TAKE PROFIT/STOP LOSS/EMERGENCY EXIT` 时执行，且生成幂等键。保护性动作（止损/Kill Switch）由 Risk Engine 直接下给 OMS，OPA 事后记录为 `AUTO_RISK_ACTION`。

---

## 7. Demo / Live 隔离设计

| 隔离维度 | Demo | Live |
| --- | --- | --- |
| 账户 ID | `demo:{mode}:{session}` | `live:{mode}:{user}` |
| 初始资金 | USD 1,000（可改） | 真实交易所资金 |
| 市场数据 | 同一 Central Data Engine 快照（真实行情） | 同一快照 |
| 成交模型 | 模拟手续费/滑点/订单簿深度/部分成交 | 交易所真实成交 |
| OMS 实例 | 独立对象，禁止跨账户引用 | 独立对象 |
| 数据表 | `positions_demo`；`orders.account_type=DEMO`；独立余额记录 | `positions_live`；`orders.account_type=LIVE`；独立余额记录 |
| 幂等 | `orders.client_order_id` 物理唯一约束，Demo/Live 各自动生成独立幂等键，禁止跨账户复用 | 同左 |
| 默认状态 | 启用 | **锁定**，需用户显式授权 + 二次确认 |
| API Key | 不需要 | 加密存储、无提现权限、禁止发送给 AI |
| Kill Switch | 本地模拟 | 真实撤单 + 保护性平仓 |

四种组合（Free+Demo、Hybrid+Demo、Free+Live、Hybrid+Live）可并行；Free Demo 与 Hybrid Demo 可同时运行做公平对比。**禁止 Hybrid Live 在预算耗尽后自动降级为 Free Live**（MASTER_PROMPT 第 7 节）；此时只暂停新授权，已有仓位继续受保护。

---

## 8. Adapter Pattern 设计

```mermaid
classDiagram
    class SourceAdapter {
        <<interface>>
        +probe() SourceStatus
        +fetch_ticker(symbol) RawPayload
        +subscribe_ohlcv(symbol, tf) AsyncIterator
        +fetch_orderbook(symbol) RawPayload
    }
    class CcxtAdapter {
        +exchange_id: str
        +region_permitted: bool
    }
    class OfficialRestAdapter {
        +base_url: str
        +api_version: str
    }
    class StrategyAdapter {
        <<interface>>
        +market_state(snapshot) MarketState
        +generate_signal(snapshot) Signal
        +expected_net_return(signal) Decimal
        +disable_order_execution() void
    }
    class FreqtradeBridge {
        +process: subprocess
        +signal_file: path
    }
    class HummingbotBridge {
        +process: subprocess
        +strategy_config: path
    }
    class LocalModelAdapter {
        <<interface>>
        +chat(messages, budget) Completion
        +token_usage() Usage
        +unload() void
    }
    class OllamaAdapter {
        +model: str
        +quant: str
    }
    class CloudModelAdapter {
        +model_id: str
    }
    class BudgetController {
        +reserve(estimate) ReservationId
        +commit(id, actual)
        +release(id)
    }
    SourceAdapter <|.. CcxtAdapter
    SourceAdapter <|.. OfficialRestAdapter
    StrategyAdapter <|.. FreqtradeBridge
    StrategyAdapter <|.. HummingbotBridge
    LocalModelAdapter <|.. OllamaAdapter
    LocalModelAdapter <|.. CloudModelAdapter
    CloudModelAdapter --> BudgetController: 调用前预留
```

### 8.1 统一约定

1. **注册表 + 状态机**：每个 Adapter 在注册表中声明 `capabilities[]`、`status`、`verified_at`；未验证状态不可被调用。
2. **不能 import 就进程隔离**：GPL 项目（Freqtrade/OctoBot/Hummingbot/NFI）一律 subprocess + 文件/HTTP 信号桥，**禁止复制源码进核心库**。
3. **禁用自带下单**：所有策略 Adapter 初始化时调用 `disable_order_execution()`；下单权只在 OMS。
4. **配置驱动**：模型版本、交易所、策略、风险阈值全部来自配置/DB，不硬编码。
5. **可替换**：`REDIS_URL` / `VALKEY_URL` 统一环境变量，Valkey 与 Redis 7.2 可切换；`MODEL_PROVIDER` 切换 Ollama 与 LiteLLM。

### 8.2 关键接口示例（契约，非实现）

```python
# core/strategy/ports.py（接口示意，具体编码由 code-programmer 完成）
from abc import ABC, abstractmethod
from decimal import Decimal

class StrategyAdapter(ABC):
    @abstractmethod
    def generate_signal(self, snapshot_id: str) -> "Signal": ...

    @abstractmethod
    def expected_net_return(self, sig: "Signal") -> Decimal:
        """必须扣除手续费、滑点和其他成本"""


class Signal(BaseModel):
    snapshot_id: str          # 绑定数据快照，过期即作废
    symbol: str
    direction: Literal["BUY", "SELL", "HOLD"]
    entry_zone: tuple[Decimal, Decimal]
    stop_loss: Decimal
    take_profit: Decimal
    expected_net_return: Decimal
    data_timestamp: datetime
    expires_at: datetime      # 过期的交易方案自动取消
```

---

## 9. 假设 vs 目标电脑验证（对照表）

| 事项 | 类型 | 处理 |
| --- | --- | --- |
| 分层与模块边界、依赖方向 | 【假设】 | 云端用单测验证接口契约 |
| 50 万级 tick 在 16GB RAM 上的表现 | 【假设】 | 目标机压测后调整保留周期与缓存容量 |
| 5 个本地模型可在 16GB/32GB 上按序加载 | 【目标机验证】 | `install.bat` 先检测 VRAM/RAM，再选 4-bit 档位 |
| 窗口期/延迟下 AI 討論是否赶得上行情 | 【目标机验证】 | 目标机测端到端延迟；超阈值走快速路径 |
| 交易所 SG/MY 资格与 API 权限 | 【目标机验证】 | `nc.cli probe` + 人工合规确认 |
| Redis 8+ 许可不合规；当前 `redis:7.2-alpine` 合规 | 【已核查】 | 短期保留 7.2 并禁止升级；长期迁 Valkey，配置统一 `REDIS_URL` |
| Wickline 不能嵌入 Next.js | 【已核查】 | 不纳入主框架 |
| TradingAgents 是 TS CLI 且需 Tauric key | 【已核查】 | 不作核心引擎 |
| OPA / LiteLLM / Langfuse / LangGraph 许可证 | 【已核查】 | 见 `OPEN_SOURCE_RESEARCH.md` |
| GPL/AGPL/TSL 商业适用性 | 【待法务】 | 转 legal-advisor 出结论后再定 Freqtrade/TimescaleDB/Grafana 启用范围 |
| 止损实际成交价可能超过预设亏损 | 【风险声明】 | GUI 与文档必须明示，禁止承诺 |

---

## 10. 后续 Phase 的依赖检查点

- **进入 Phase 2 前**：M01/M02 骨架可跑；M03 接口契约与假数据单测通过；确认 Redis 镜像仍为 `7.2-alpine`（禁止升 8.x），长期迁移 Valkey 的方案已记录。
- **进入 Phase 3 前**：M05 六阶段图在 Mock 模型下跑通；`submit_vote()` 无下单权限的测试通过。
- **进入 Phase 4 前**：Budget Controller 并发预留测试通过；OPA 策略单测覆盖 5/5 门槛与 BLOCK 条件；Risk Engine 参数有回测初值。
- **进入 Phase 5 前**：Demo OMS 隔离测试通过；所有数据源完成目标机验证并写入 `data_source_registry`。
- **进入 Phase 6 前**：安全测试（密钥、注入、越权、幂等）通过；许可证复核完成；Live 默认锁定与 Kill Switch 实测通过。
