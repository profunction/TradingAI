# Nightbrew AI Trading Terminal — 开源项目可行性调研报告

> 版本：v1.0 | 核查日期：**2026-11-30** | 作者：tech-engineer（程远）
> 依据：`MASTER_PROMPT.md` 第 2 节（技术栈）、第 19 节（开发前必须核查官方仓库/许可证/维护状态）

---

## 0. 核查方法与口径（可复现）

- **仓库 / 维护状态 / 许可证（SPDX）**：通过 GitHub REST API `GET /repos/{owner}/{repo}` 实时读取 `html_url`、`pushed_at`、`archived`、`license.spdx_id`、`stargazers_count`。`最近更新` 指 `pushed_at`（UTC），不是发布日。
- **API 返回 `NOASSERTION`（非线性标准许可证）时**：再读取仓库 `LICENSE` / `COPYRIGHT` 原文人工判定，表格中标注为「详见备注」。
- **FreqAI**：GitHub 搜索 `freqai in:name user:freqtrade` 返回 0 个仓库；依据 Freqtrade 官方文档确认它是 Freqtrade 的**内置模块**，不是独立仓库。
- **维护状态判定**：`pushed_at` 距今 ≤7 天 = 活跃；8–90 天 = 一般；>90 天 / archived = 停滞（本报告核查日全部非停滞，但 Wickline 仓库创建仅 17 天，标注为「新项目」）。
- **集成可行性口径**：
  - **可直接**：作为库/服务直接引入本项目代码库，许可证无强传染风险。
  - **需 Adapter**：只能经独立进程 / HTTP / 配置桥接，或需要写转换层，不能原样嵌入。
  - **不推荐**：许可证、形态或依赖与项目硬约束冲突，必须有替代方案。
- **重要声明**：本报告只覆盖开源项目本身。**交易所/数据源在 SG/MY 的可用性、Ollama 模型在目标 Windows 电脑的运行性能、模型自身的许可证，均未在云端验证**，见 `DATA_CENTER.md` 与本文末尾的待验证清单。

---

## 1. Trading GUI

| 项目名 | 官方仓库 URL | 许可证 | 最近更新 | 维护状态 | 在本项目的角色 | 集成可行性 | 风险与备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Wickline | https://github.com/keptaduona/wickline | MIT | 2026-11-28 | 活跃，但仓库 2026-11-13 才创建（282★），属新项目 | GUI 交互范式参考（多周期图、绘图工具、指标面板、回测 UI） | **需 Adapter** | README 确认：Electron 桌面端 + `public/` 纯静态 JS Web 应用 + Node 22 `server.mjs`；**没有 React 组件 / npm SDK / Next.js 插件**。图表底层就是 Lightweight Charts。不能作为本项目主框架；建议自行用 Next.js 复刻其 UI 范式，或 iframe 嵌入独立实例。其数据源（Yahoo 非授权流、Binance/Coinbase/Bybit/OKX、CoinGecko、Deribit）与本项目 Central Data Engine 无关，**禁止把 Wickline 的数据当作已验证数据源**。 |
| TradingView Lightweight Charts | https://github.com/tradingview/lightweight-charts | Apache-2.0 | 2026-11-27 | 活跃（18.0k★） | 专业 K 线 / 多周期 / 交易标记绘制的核心图表库 | **可直接** | 只是图表渲染库，不含指标计算、回测、订单管理；指标由 TA-Lib / 自研计算后喂给图表。需锁定大版本并固定 API 用法；遵守 TradingView 商标/品牌使用规则（Apache-2.0 不授予商标权）。 |
| Next.js | https://github.com/vercel/next.js | MIT | 2026-11-29 | 活跃（143.8k★） | Web GUI 前端框架（15 个页面、WebSocket 推送） | **可直接** | 默认分支是 `canary`，必须锁定稳定版；为 Windows 单机自托管使用 `output: 'standalone'`，不依赖 Vercel 专有运行时。 |
| shadcn/ui | https://github.com/shadcn-ui/ui | MIT | 2026-11-27 | 活跃（129.4k★） | 组件库（表格、表单、对话框、深色模式） | **可直接** | 它不是传统 npm 依赖，而是把组件源码复制进项目；需要制定本地副本的升级/差异合并流程，否则后续版本升级会冲突。**2026-11-30 更新**：已按 shadcn/ui 约定把 `select` / `tabs` / `tooltip` / `command` 四个组件源码写入 `frontend/components/ui/`（底层为 Radix primitives，样式映射本项目 CSS 变量），`components/ui/` 不再为空。未引入其 CLI、未做整包拷贝。 |
| **KLineChart** | https://github.com/klinecharts/KLineChart | Apache-2.0 | 2026-11-16 | 活跃（4.3k★），TypeScript | **本项目实际采用的 K 线终端核心** | **可直接** | 零第三方依赖、自带 TS 类型。原生提供 16 种绘图工具（`straightLine` / `horizontalStraightLine` / `rayLine` / `segment` / `priceLine` / `priceChannelLine` / `parallelStraightLine` / `fibonacciLine` 等）与 20+ 内置指标（**仅 BBI / BOLL / EMA / MA / SAR / SMA 可叠加主图**，其余走独立副图）。**纯浏览器库**（模块顶层访问 `window`），Next.js 必须动态 `import()` + 只在 `useEffect` 内 `init`，否则 SSR 直接崩。**没有矩形工具**。 |
| FreqUI | https://github.com/freqtrade/frequi | **GPL-3.0** | 2026-11-29 | 活跃（1.1k★），Vue 3 | 仅作 Freqtrade 配套 UI 的交互参考 | **不推荐** | GPL-3.0 强传染：复制其源码进本项目可能要求整体以 GPL-3.0 开源。技术栈是 Vue 3 + Vuetify，与 Next.js / React 不兼容，无法作为组件嵌入。仅供观察布局思路，**不复制任何代码**。 |
| Hummingbot Dashboard | https://github.com/hummingbot/dashboard | Apache-2.0 | 2025-10-27 | 活跃但近一年更新稀疏（373★），Python | 仅作 Hummingbot 运维台参考 | **需 Adapter（不嵌入）** | 它是 **Streamlit 应用**，独立进程 + 自带页面，没有可复用的 React 组件，无法嵌入 Next.js；只能 iframe / 反代并列展示，风格与本项目终端不一致，违反「不要简单拼接多个不同风格的 Dashboard」。 |

### 1.1 GUI 组件层的开源组合（2026-11-30 已落地）

规范 §3.1 禁止「简单拼接多个不同风格的 Dashboard」。这条约束针对的是**多个图表/页面级框架互相叠加**，不针对职责互不重叠的库。`/chart` 页面现在的组合方式是：只有一个图表内核、一套设计 token，其余库只提供无样式行为原语，视觉全部由 `app/globals.css` 的 CSS 变量决定，因此不存在风格割裂。

| 层 | 项目（实际安装版本） | 许可证 | 承担的职责 | 明确不承担的职责 |
| --- | --- | --- | --- | --- |
| 图表内核 | **KLineChart 10.1.1** | Apache-2.0 | K 线绘制、内置指标计算、16 种绘图 overlay、十字光标 | 不做布局、不做工具栏、不管主题 |
| 阶段流程图 | **React Flow** `@xyflow/react` 12.12.1 | MIT | 六阶段研究的节点/边画布、平移缩放、fitView | 不做业务状态，节点数据由 records 聚合 |
| 统计图表 | **Recharts** 2.15.4 | MIT | 阶段耗时（柱）/ output tokens（折线）双轴图 | 不做 K 线，K 线由 KLineChart 负责 |
| 数据表格 | **TanStack Table** `@tanstack/react-table` 8.21.3 | MIT | 排序、全局筛选、rowModel；DOM 仍由本仓库渲染 | **headless**，不带任何样式 |
| 控件原语 | **Radix UI** `react-tabs` 1.2.1 / `react-select` 2.4.1 / `react-tooltip` 1.4.1 / `react-dialog` 1.1.x | MIT | `role="tablist"` / `"listbox"` / `"dialog"` 语义、roving tabindex、方向键、焦点陷阱、浮层碰撞检测 | **不带任何样式**，只输出 `data-state` / `data-side` 供 CSS 驱动 |
| 命令面板 | **cmdk 1.1.1** | MIT | ⌘K 模糊搜索（`command-score`）、↑↓ 轮转、Enter 执行、分组 | 不自建模态层（其 `Command.Dialog` 的 `overlayClassName` / `contentClassName` 在 1.1.1 的 `.d.ts` 中未声明，本项目改用 fixed 浮层，不用 `@ts-expect-error` 掩盖） |
| 通知 | **Sonner** 1.7.4 | MIT | 会话完成/失败 toast、堆叠、自动消失、跟随主题 | 不做判定的逻辑 |
| Markdown | **react-markdown** 9.1.0 + **remark-gfm** 4.0.1 | MIT | 渲染 Agent 原始输出（多为 JSON / Markdown）为可读排版 | 不执行任何内联 HTML/脚本 |
| 设计 token | **shadcn/ui 约定** | MIT | `--card` / `--muted` / `--primary` / `--border` … 变量命名与 `cn()` 合并工具 | 不引入其 CLI，不整包拷贝源码 |
| 图标 | **lucide-react** 0.468.0 | ISC | 单调线性图标 | — |

落地文件：`frontend/components/ui/{tabs,select,tooltip,command,dialog,toaster,data-table}.tsx`、`frontend/components/research/{StageFlow,StageMetricsChart}.tsx`、`frontend/components/charts/{KLineChartTerminal,ChartCommandPalette}.tsx`。

**首屏体积控制**：React Flow 与 Recharts 各约 100 kB，两者合计曾把 `/research` 首屏顶到 372 kB。现改为 `next/dynamic` + `ssr: false` 按需加载（它们本就依赖真实 DOM 尺寸，SSR 出不了图），`/research` 降到 215 kB / 页面 66.4 kB。

## 2. AI 框架

| 项目名 | 官方仓库 URL | 许可证 | 最近更新 | 维护状态 | 在本项目的角色 | 集成可行性 | 风险与备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| TradingAgents | https://github.com/TauricResearch/TradingAgents | Apache-2.0 | 2026-11-25 | 活跃（124.1k★） | 多 Agent 研究范式 / 证据引用风格参考 | **需 Adapter（不建议作核心引擎）** | **重要变化**：当前 README 显示它是 **TypeScript CLI 产品**（`npm i -g @tauric/tradingagents`），启动需 Tauric API key 才能取 filings/statements/news；支持 OpenAI/Anthropic/Google/DeepSeek/OpenRouter 与自托管 vLLM/Ollama；明确写明「researches and answers; it does not place trades」。它不是可嵌入 FastAPI 的 Python LangGraph 库，且默认依赖付费数据源，与 Free Mode「API 费用为零」冲突。本项目只用其 agent/skill 分类思想，流程编排用 LangGraph 自建。 |
| LangGraph | https://github.com/langchain-ai/langgraph | MIT | 2026-11-29 | 活跃（45.6k★） | 多 Agent 状态机：六阶段研究、讨论轮次、投票、检查点 | **可直接** | 与 FastAPI 异步集成需管理 checkpointer 与并发会话；版本迭代快，需锁版本。**审批/风控逻辑不得写在 LangGraph 图里**，必须由 OPA + Risk Engine 独立裁决。 |
| Ollama | https://github.com/ollama/ollama | MIT | 2026-11-29 | 活跃（188.5k★） | 本地 5 个免费模型的运行时与 HTTP API | **需 Adapter** | 当前电脑禁止安装；Windows 安装、模型下载、4-bit 量化与 VRAM 表现必须目标电脑实测。**Ollama 是 MIT ≠ 模型是 MIT**：Qwen / DeepSeek-R1 / Llama / Mistral / Gemma 各自有独立模型许可证，需逐个核查用于商业场景的条款。需 Model Scheduler 顺序加载/释放。 |
| LiteLLM | https://github.com/BerriAI/litellm | MIT（主目录）；`litellm/enterprise/` 为单独许可 | 2026-11-30 | 活跃（64.1k★） | 5 个付费 AI 统一网关 + 费用/token 记录 | **可直接（避开 enterprise 目录）** | GitHub API 标 `NOASSERTION`，已查 `LICENSE` 原文确认主目录 MIT。`response_cost` 来自动态 model cost map（官方文档明确需保持价格数据同步），**不可硬编码价格**。LiteLLM 的费用记录是事后统计，Budget Controller 必须在调用前做预留 + 并发锁。 |
| Langfuse | https://github.com/langfuse/langfuse | MIT Expat（主目录）；`ee/`、`web/src/ee/`、`worker/src/ee/`、`packages/shared/src/server/ee/` 为单独许可 | 2026-11-30 | 活跃（38.0k★） | AI 调用、辩论消息、token 与费用可观测 | **需 Adapter（延后到 Phase 5 评估）** | 已查 `LICENSE` 原文（© 2023-2026 ClickHouse, Inc.）。自托管完整栈包含 web/worker/PostgreSQL/ClickHouse/Redis 等，对 16GB RAM 目标机负担重，且与本项目自建 Evidence/审计表功能重叠。Phase 2-4 先自研轻量 trace 表 + OpenTelemetry 埋点，Phase 5 再决定是否引入。 |
| Open Policy Agent | https://github.com/open-policy-agent/opa | Apache-2.0 | 2026-11-28 | 活跃（12.5k★） | 独立 Decision Engine（Rego 策略授权） | **可直接** | Go 二进制 / 嵌入式库，Python 侧经 HTTP/gRPC 调用。Rego 有学习成本但规则可单测、可审计，正合「AI 只有研究权、无授权权」。OPA 只负责策略判定，数值风控（仓位/回撤/滑点）仍在 Risk Engine 计算后作为输入事实传入。 |
| MLflow | https://github.com/mlflow/mlflow | Apache-2.0 | 2026-11-30 | 活跃（29.0k★） | 策略 / 模型实验与回测结果记录 | **需 Adapter（延后到 Phase 5）** | 与 Langfuse 功能部分重叠；完整部署含 tracking server + artifact store，对低成本单机偏重。Phase 5 回测优化时再引入，避免 Phase 1-4 依赖膨胀。 |
| NautilusTrader | https://github.com/nautechsystems/nautilus_trader | **LGPL-3.0** | 2026-11-30 | 活跃（31.9k★），Rust-native | 中央执行 / 回测引擎候选（§3.3 要求评估） | **不推荐（本项目已自研）** | LGPL-3.0 属弱传染，独立进程调用风险较低，但 Python binding 直接 import 是否构成衍生作品需 legal-advisor 复核。更关键的是：本项目 `backend/app/execution/oms.py` 与 `backend/app/backtest/engine.py` 已自研并有单测覆盖，引入 NautilusTrader 会造成**两套功能相同的执行引擎并存**，正是规范 §3.3 明令禁止的重复实现。结论：不采用，仅记录核查结果。 |

## 3. 量化策略

| 项目名 | 官方仓库 URL | 许可证 | 最近更新 | 维护状态 | 在本项目的角色 | 集成可行性 | 风险与备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Hummingbot | https://github.com/hummingbot/hummingbot | Apache-2.0 | 2026-11-29 | 活跃（21.4k★） | 套利 / 做市策略逻辑参考 | **需 Adapter** | 独立 Python 应用，不能 import 进核心；其自带下单通道必须禁用，仅经 Strategy Adapter 取信号。**做市策略需要双边挂单与库存风险，与默认 `Spot Only / 禁止杠杆 / 最低流动性` 风控可能冲突**，需逐条策略审计后启用。不得与本项目 OMS 同时操作同一真实账户。 |
| OctoBot | https://github.com/Drakkar-Software/OctoBot | GPL-3.0 | 2026-11-28 | 活跃（7.0k★） | 网格 / DCA 策略概念参考 | **需 Adapter（仅参考，不复制代码）** | GPL-3.0 强传染：若复制其源码进本项目，整体可能须以 GPL-3.0 开源。仅作为独立进程并通过 HTTP/配置桥接时是否构成衍生作品，**需 legal-advisor 复核**。建议只借鉴参数化思路，自研实现。 |
| Freqtrade | https://github.com/freqtrade/freqtrade | GPL-3.0 | 2026-11-29 | 活跃（57.4k★） | 回测 / dry-run / 策略框架参考与候选桥接 | **需 Adapter** | GPL-3.0 同上；默认分支 `develop`。自带实盘执行必须禁用，只取回测与信号能力；不得两个 bot 共用一个账户。若引入需进程隔离 + 许可证复核。 |
| FreqAI | 非独立仓库；内置于 Freqtrade，文档 https://www.freqtrade.io/en/stable/freqai/ | 随 Freqtrade GPL-3.0 | 随 Freqtrade 2026-11-29 | 活跃（作为 Freqtrade 内置模块） | 机器学习预测 / 自适应再训练参考 | **需 Adapter（不作为 Phase 1-4 依赖）** | GitHub `freqtrade` 组织下搜索无独立 `freqai` 仓库；官方安装需额外 `requirements-freqai.txt` 或 `:freqai` 镜像。训练吃 CPU/GPU/RAM。**其「live deployments 中自适配再训练」与 MASTER_PROMPT 第 16 节「禁止 AI 自动修改 Live 策略/风险规则」直接冲突**：若使用必须关闭自动再训练对实盘的写入，仅输出信号供人审。 |
| NostalgiaForInfinity | https://github.com/iterativv/NostalgiaForInfinity | GPL-3.0 | 2026-11-29 | 活跃（3.5k★） | Freqtrade 策略文件，回测对照候选 | **需 Adapter / 默认不启用** | README 明确：它是 Freqtrade 策略；建议 6–12 个开仓、`unlimited stake`、40–80 对、时间周期**必须 5m**。其中「unlimited stake / 无限补仓倾向」与本项目「单笔 0.5%、禁止无限补仓」硬冲突。README 含多家交易所推荐返佣链接，存在利益冲突，只允许作回测对照，不得默认启用。GPL-3.0 同上述复核要求。 |
| TA-Lib（Python wrapper） | https://github.com/TA-Lib/ta-lib-python | BSD-2-Clause（Python wrapper） | 2026-11-28 | 活跃（12.5k★） | EMA/SMA/RSI/MACD/BB/ATR 等指标计算 | **需 Adapter** | Python wrapper 是 BSD-2-Clause，但**底层 C 库 `ta-lib` 是另一套许可证**，分发安装包前必须一并核查。Windows 预编译 wheel / C 库编译需在目标电脑验证；若装不上，备选纯 Python 指标库（本轮未核查，标记「未能验证」）。 |
| CCXT | https://github.com/ccxt/ccxt | MIT | 2026-11-27 | 活跃（45.0k★） | 交易所统一 REST/WS 抽象，Exchange Adapter 底层 | **可直接** | 覆盖 100+ 交易所，但**不代表本项目清单里的交易所都支持**（Luno/Hata/MX Global 等需逐个核对 `exchanges` 列表）。CCXT 不能证明地区合规；速率限制、WS 断线重连、地区封锁由 Central Data Engine 处理。**禁止因 CCXT 有某交易所 ID 就把状态标成 VERIFIED**。 |

## 4. 后端与基础设施

| 项目名 | 官方仓库 URL | 许可证 | 最近更新 | 维护状态 | 在本项目的角色 | 集成可行性 | 风险与备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| FastAPI | https://github.com/fastapi/fastapi | MIT | 2026-11-24 | 活跃（105.1k★） | 后端 REST + WebSocket + SSE 服务 | **可直接** | 与 Pydantic 天然适配 Evidence Package / Function Calling 的强类型校验。 |
| PostgreSQL | https://github.com/postgres/postgres（官方 Git 镜像） | PostgreSQL License（BSD 类；见仓库 `COPYRIGHT`） | 2026-11-29 | 活跃（23.0k★） | 主业务库：账户/订单/研究会话/审计 | **可直接** | GitHub 仓库只是镜像（描述明确「we don't work with pull requests」），不在此提 PR；许可证原文已核查。 |
| TimescaleDB | https://github.com/timescale/timescaledb | Apache-2.0（`tsl/` 目录外）+ Timescale License（`tsl/` 目录内） | 2026-11-29 | 活跃（23.9k★） | 行情时序数据 hypertable / 压缩 / 保留策略 | **需 Adapter（可替代）** | GitHub API 标 `NOASSERTION`，已查 `LICENSE` 原文。**Timescale License 不是 OSI 开源许可，且限制将其作为服务对外提供**（本项目自用一般不触发，但需 legal-advisor 复核）。保守方案：原生 PostgreSQL 分区表 + 定期删除/压缩，去掉 TSL 依赖。 |
| Redis | https://github.com/redis/redis | **Redis 8+：RSALv2 / SSPLv1 / AGPLv3 三选一**；7.2 及以前为 BSD-3-Clause | 2026-11-28 | 活跃（77.7k★） | 热缓存 / 队列 / 会话 | **7.2 可直接；8+ 不推荐** | 已查 `LICENSE.txt` 原文：自 Redis 8 起新代码采用三许可模式，均非 BSD，SSPL/RSAL 对商业使用场景有额外义务。**当前 `docker-compose.yml` 已锁定 `redis:7.2-alpine`（BSD-3-Clause），许可证可用，短期无需改动；但禁止升级到 8.x。** 长期推荐迁移 **Valkey** https://github.com/valkey-io/valkey（BSD-3-Clause，2026-11-29 活跃，27.9k★），协议兼容。建议统一用 `REDIS_URL` 环境变量以便切换。 |
| Prometheus | https://github.com/prometheus/prometheus | Apache-2.0 | 2026-11-29 | 活跃（68.0k★） | 系统/应用指标采集 | **可直接（Phase 5/6 再部署）** | 16GB 目标机上与 Langfuse/MLflow/Grafana 全套叠加资源过重；Phase 1-4 先在 FastAPI 暴露 `/metrics` 格式，采集器延后启用。 |
| Grafana | https://github.com/grafana/grafana | AGPL-3.0 | 2026-11-29 | 活跃（78.3k★） | 系统健康 / 成本 / 数据质量面板 | **需 Adapter（Phase 6 再评估）** | AGPL-3.0：若日后对外提供网络服务，可能触发源码提供义务（自用本地一般不触发，需 legal-advisor 复核）。与本项目自研 GUI 的 System Health 页面功能重叠，优先在自研 GUI 内实现，Grafana 作为可选运维工具。 |

---

## 5. 【不兼容或需要替代的项目】汇总

| # | 项目 | 结论 | 必须采取的替代/缓解措施 | 决策阶段 |
| --- | --- | --- | --- | --- |
| 1 | **Redis 8+** | **不可直接采用**（RSALv2 / SSPLv1 / AGPLv3，非 BSD） | **当前 compose 已用 `redis:7.2-alpine`（BSD-3），合规，短期保留；禁止升级 8.x**。长期迁移 Valkey（BSD-3-Clause，https://github.com/valkey-io/valkey）；配置统一用 `REDIS_URL` 兼容变量。已在 `ARCHITECTURE.md` 中落实。 | Phase 1 定案 |
| 2 | **Wickline** | 不能作为本项目 GUI 框架（Electron + 静态 JS，无组件化嵌入 API；新项目） | 主框架用 **Next.js + KLineChart（主图表）+ Radix/cmdk（控件层）+ shadcn/ui 设计 token**；Wickline 仅作 UI 范式参考，不嵌入、不接其数据源。**2026-11-30 已落地**：`KLineChartTerminal.tsx` 取代 lightweight-charts 作为主图表，工具栏改用 Radix Tabs / Select / Tooltip + cmdk ⌘K 命令面板。 | Phase 1 定案 / 已实施 |
| 3 | **TradingAgents（当前形态）** | 不作为核心多 Agent 引擎（TypeScript CLI + Tauric API key 依赖，与 Free Mode 零费用冲突） | 用 **LangGraph** 自建六阶段图；参考其 agent/skill 分类与「每个数字标来源」的证据风格。 | Phase 1 定案 |
| 4 | **TimescaleDB 的 `tsl/` 部分** | 许可证风险（Timescale License，非 OSI） | 默认用原生 PostgreSQL 分区 + 保留策略；若启用 TimescaleDB，只使用 Apache-2.0 部分，并做许可证复核。 | Phase 1 定案 / 复核在 Phase 6 |
| 5 | **OctoBot / Freqtrade / FreqAI / NFI（GPL-3.0）** | 不得复制源码进本项目核心代码库 | 仅作独立进程 + 信号桥接（Adapter），或只借鉴概念自研；许可证影响由 legal-advisor 出具结论。 | Phase 4 前复核 |
| 6 | **TA-Lib 底层 C 库** | wrapper 是 BSD-2-Clause，但底层库许可证不同 | 打包 Windows 安装包前核查底层库许可证与再分发条款；若有问题改纯 Python 指标实现（待验证）。 | Phase 6 前 |
| 7 | **Langfuse / MLflow 全套自托管** | 资源过重、与自建审计重叠 | Phase 2-4 用轻量自建 trace/evidence 表；Phase 5 按实测 RAM 决定是否引入。 | Phase 5 决策点 |
| 8 | **Grafana** | AGPL + 与自研 System Health 重叠 | Phase 6 前仅在自研 GUI 实现健康页；如需 Grafana，作为可选外部工具，不纳入一键安装包。 | Phase 6 决策点 |
| 9 | **NostalgiaForInfinity 默认参数** | 与 `单笔 0.5% / 禁止无限补仓 / 固定 timeframe` 风控冲突 | 只作回测对照组；任何参数需经 Risk Engine 校验后才可启用。 | Phase 4-5 |
| 10 | **FreqUI / Hummingbot Dashboard / NautilusTrader** | 均不引入：FreqUI 为 **GPL-3.0 + Vue 3**；Hummingbot Dashboard 为 **Streamlit 独立应用**（无可复用 React 组件）；NautilusTrader 为 **LGPL-3.0 且与自研 OMS / 回测引擎功能重复** | 见 §1 / §2 逐条结论；不复制其代码，不做 iframe 拼接，避免「多个不同风格 Dashboard 硬拼」。 | Phase 1 定案 |

---

## 6. 待目标电脑验证清单（云端未验证，禁止假设）

1. Ollama 在 Windows 的安装、模型拉取、4-bit 量化、VRAM/RAM 占用与推理延迟；5 个模型各自许可证。
2. TA-Lib C 库在目标 Windows 的安装方式；CCXT `exchanges` 是否包含 Luno / Hata / Coinhako / Independent Reserve / MX Global。
3. 所有交易所与辅助数据源在 SG/MY 的合法性、可达性与账户权限（详见 `DATA_CENTER.md` 验证矩阵）。
4. Paid AI 的实际单位价格与计费口径（LiteLLM cost map 动态读取，禁止硬编码）。
5. Valkey 作为 Redis 协议替代在所选客户端库（如 `redis-py`）上的兼容性实测。
6. GPL/AGPL/TSL/RSAL 许可证结论的商业场景适用性 —— 转 legal-advisor 复核。

> 本报告中所有「未验证」项在目标电脑实测完成前，一律不得在 GUI 中显示为「已连接 / 已验证 / 可交易」。
