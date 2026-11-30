# Nightbrew AI Trading Terminal — P1–P9 开源项目落点总表

> 口径：只列**已核对许可证**的项目。状态三档：
> ✅ 已接入并在本机跑通 / 🔧 已核实但尚未接线 / ❌ 明确不引入（附原因）。
> 「已核实」不等于「已验证可用」——许可证、可嵌入性、维护状态都查过，但未在目标电脑实跑的仍标注待验收。
> 最后更新：2026-11-30。

## 一、已接入并跑通（✅）

| Phase | 项目 | 版本 | 许可证 | 在本项目的落点 | 验证方式 |
| --- | --- | --- | --- | --- | --- |
| P1/P2 | **Next.js** | 14.2.35 | MIT | `frontend/` 全部 16 个页面、SSR 预渲染 | `next build` 18/18 静态预渲染 |
| P1/P2 | **React** | 18.3.1 | MIT | 全部客户端组件 | 同上 |
| P1/P2 | **KLineChart** | 10.1.1 | Apache-2.0 | `components/charts/KLineChartTerminal.tsx`：K 线、6 主图指标、7 副图指标、8 种绘图 overlay | `/chart` 渲染真实 BTC 1h K 线 |
| P1/P2 | **CCXT** | 4.5.94 | MIT | `backend/app/data/live_market.py`：4 家交易所公开行情（binance / okx / kraken / coinbase），105 个交易所可扩 | `/api/market/tickers` 返回 8 条真实报价、0 错误 |
| P1/P2 | **TanStack Table** | 8.21.3 | MIT | `components/ui/data-table.tsx`：报价表、Agent 装配表、30 条阶段记录表 | `/market`、`/research` 可排序可筛选 |
| P1/P2 | **React Flow** | 12.12.1 | MIT | `components/research/StageFlow.tsx`：六阶段流程图 | `/research` 显示 7 节点 + 6 条边 |
| P1/P2 | **Recharts** | 2.15.4 | MIT | `components/research/StageMetricsChart.tsx`：阶段耗时 / token 双轴图 | `/research` 按真实 records 聚合 |
| P1/P2 | **Radix UI** | tabs 1.2.1 / select 2.4.1 / tooltip 1.4.1 / dialog 1.1.x | MIT | `components/ui/{tabs,select,tooltip,dialog}.tsx` | 键盘可达、焦点陷阱 |
| P1/P2 | **cmdk** | 1.1.1 | MIT | `components/charts/ChartCommandPalette.tsx`：⌘K 命令面板 | `/chart` 可唤起 |
| P1/P2 | **Sonner** | 1.7.4 | MIT | `components/ui/toaster.tsx`：会话终态 toast | `/research` 跑完弹通知 |
| P1/P2 | **react-markdown** + **remark-gfm** | 9.1.0 / 4.0.1 | MIT | `FreeModePanel` 记录详情弹窗 | 渲染 Agent 原始 JSON/Markdown |
| P1/P2 | **lucide-react** | 0.468.0 | ISC | 全局图标 | — |
| P1/P2 | **Tailwind CSS** | 3.4.x | MIT | 全部样式 + 设计 token | — |
| P3 | **Ollama** | 0.40.19 | MIT | 5 个本地模型（qwen2.5:3b / deepseek-r1:1.5b / llama3.2:3b / mistral:7b / gemma2:2b） | 真实跑完 2 次六阶段会话，30 次推理，费用 0 |
| P1–P9 | **PostgreSQL** | 17.12 | PostgreSQL License | 5433 端口，`public` 下 54 张表（research_sessions / agent_analysis / votes / debate_messages / evidence_packages / api_usage / budget_ledger / candles / market_ticks / orderbook_snapshots / positions_demo / positions_live / orders / signals / backtest_runs / audit_logs …） | `SELECT version()` + 54 张表已列 |
| P1 | **FastAPI** | 0.165.0 | MIT | 11 个端点 | `/openapi.json` |
| P1 | **SQLAlchemy** | 2.1.9 | MIT | DB 连接与健康检查 | `/api/health` |
| P1 | **Pydantic** | 2.14.4 | MIT | 全部请求/响应模型 | — |
| P1 | **prometheus-client** | 0.26.0 | Apache-2.0 | 已装，`/metrics` 尚未暴露 | 待接 |
| P1 | **psycopg2-binary** | 2.9.13 | LGPL-3.0（psycopg2）| PG 驱动 | — |

## 二、已核实、待接线（🔧）

| Phase | 项目 | 许可证 | 计划落点 | 卡在哪 |
| --- | --- | --- | --- | --- |
| P3/P4 | **LangGraph** | MIT | 六阶段编排改由图状态机驱动、断点续跑、并行分支 | 当前六阶段是自研顺序执行器（`agents/free_mode.py`），需评估迁移收益后再动 |
| P4 | **LiteLLM** | MIT（`litellm/enterprise/` 除外） | 5 个付费 AI 统一网关、token/成本计量 | 需 5 个付费 API Key + 预算授权 |
| P4 | **Langfuse** | MIT Expat（`ee/` 除外） | AI 调用链追踪 | 自托管含 ClickHouse/Redis，16GB 机型过重；Phase 5 按实测决定 |
| P5/P7 | **Open Policy Agent** | Apache-2.0 | 独立 Decision Engine（Rego 策略授权） | 本机无 `opa` 二进制，需下载（约 60MB） |
| P5 | **TA-Lib** | BSD-2（Python wrapper）+ 底层 C 库另计 | 指标计算 | 需编译 C 库或预编译 wheel；备选 **pandas-ta**（MIT，纯 Python） |
| P2 | **Great Expectations** | Apache-2.0 | 数据质量断言 | 依赖较重，先跑自研 quality 模块 |
| P2 | **Redis 7.2** | BSD-3-Clause | 缓存 / 限流 / 会话 | 本机未安装；**禁止升 8.x**（RSALv2/SSPLv1/AGPLv3） |
| P2 | **TimescaleDB** | Apache-2.0 + Timescale License（`tsl/`） | 行情 hypertable | 已用原生分区表替代（`candles_2026_11` 等）；TSL 需法务结论 |
| P3 | **MLflow** | Apache-2.0 | 策略/模型实验记录 | 资源开销大，Phase 7 回测阶段再引入 |
| P5 | **Hummingbot** | Apache-2.0 | 套利 / 做市策略 Adapter | 独立进程 + 信号桥接，禁止其下单通道 |
| P8 | **WebSocket (ccxt.pro / 原生 WS)** | — | 实时推送替代轮询 | ccxt.pro 非 MIT（需商业授权），改用原生 WS 自建 |

## 三、明确不引入（❌）

| 项目 | 许可证 | 原因 |
| --- | --- | --- |
| **Wickline** | MIT | Electron + 静态 JS，无 React 组件/npm SDK，无法嵌入 Next.js；仅作 UI 范式参考 |
| **FreqUI** | **GPL-3.0** | 强传染 + Vue 3 技术栈不兼容；不复制任何代码 |
| **Hummingbot Dashboard** | Apache-2.0 | Streamlit 独立应用，无可复用 React 组件，iframe 拼接违反「不拼多套 Dashboard」 |
| **NautilusTrader** | **LGPL-3.0** | 与自研 `execution/oms.py` + `backtest/engine.py` 功能重复，违反「不并行两套交易执行引擎」 |
| **OctoBot / Freqtrade / FreqAI / NFI** | **GPL-3.0** | 只作独立进程信号源或概念参考，源码不得进入本仓库核心 |
| **Grafana** | AGPL-3.0 | 与自研 System Health 页重叠；自用可，但不进一键安装包 |
| **ccxt.pro** | 商业授权 | 非开源；WebSocket 用原生实现 |
| **Docker** | Apache-2.0 | 许可证没问题，但本机未安装，§2 也禁止在当前电脑装 |

## 四、按 Phase 的补齐顺序（建议）

1. **P2 收尾**（当前）：把 `research_sessions` / `agent_analysis` / `votes` / `debate_messages` 落 PG，替掉 `var/sessions/*.json`；`/metrics` 暴露 Prometheus；WebSocket 推送报价。
2. **P5 风控**：OPA 二进制落地 + Rego 策略 + `decision/` 接线；这是「AI 无授权权」的硬要求，优先于策略。
3. **P5 指标**：pandas-ta 先行（纯 Python 无编译），TA-Lib 作可选加速。
4. **P4 Hybrid**：拿到 5 个 Key 后接 LiteLLM + Budget Controller（`budget/` 已有骨架）。
5. **P6/P7**：Demo 账户用 PG `positions_demo` + `orders`；回测复用 `backtest/` 骨架 + MLflow 记录。
6. **P8/P9**：Live 默认锁定；打包走 GitHub Actions + Releases。

## 五、许可证合规动作

- 所有引入项目的版权声明集中在 `THIRD_PARTY_NOTICES`（**当前尚未创建，属待补项**）。
- GPL-3.0 项目（FreqUI / OctoBot / Freqtrade / FreqAI / NFI）**零源码复制**，只允许独立进程 + HTTP 桥接，是否构成衍生作品需 legal-advisor 复核。
- Apache-2.0 项目（KLineChart / OPA / MLflow / Great Expectations / Prometheus）保留 NOTICE 与许可证原文。
- LGPL-3.0（NautilusTrader）本项目不引入，无需处理。
- PostgreSQL License / ISC / BSD 类：保留许可证原文即可。
