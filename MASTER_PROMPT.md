# Nightbrew AI Trading Terminal — Master Development Prompt

> 版本：v2.0（Cloud-First 修订版）
> 最后更新：2026-11-30
> 说明：本版在原文最前面加入 Cloud-First Development & Remote Computer Deployment 章节。

---

## Cloud-First Development & Remote Computer Deployment

本项目必须采用 Cloud + GitHub + Remote Computer Deployment 架构。

1. 连接我的 GitHub 账号，使用仓库：`profunction/TradingAI`（https://github.com/profunction/TradingAI.git）。该仓库当前为空且为 Public；按本项目安全要求，须在 GitHub Settings 中改为 Private 后才能推送代码。
2. 所有代码开发、开源项目整合及初步测试必须优先在 Cloud 环境完成。
3. 禁止在当前电脑安装项目依赖、Docker、Ollama 或下载大型 AI 模型。
4. 每完成一个开发阶段，必须 Commit 和 Push 到 GitHub。
5. 使用 GitHub Actions 自动进行代码检查及测试。
6. 开发完成后，我将在另一台 Windows 电脑下载及运行整个系统。
7. 不得根据当前电脑的硬件限制设计最终系统。
8. 在目标电脑安装时，自动检测 CPU、RAM、GPU、VRAM 和可用硬盘空间，并选择合适的本地 AI 模型。
9. 提供 Windows 一键安装及启动脚本：
   - `install.bat`
   - `start.bat`
   - `stop.bat`
   - `update.bat`
   - `uninstall.bat`
10. 自动安装必要依赖及下载所需 AI 模型。
11. 支持通过 GitHub 获取后续软件更新，更新前备份数据库及配置。
12. 禁止将 API Key、密码、真实资金账户资料及大型模型文件上传 GitHub。
13. 未经授权，不得购买服务器、调用付费 API 或启动真实交易。
14. 云端无法完成的硬件及模型测试，必须安排在目标电脑安装后执行。

**最终目标**：当前电脑只负责管理云端开发任务，另一台电脑负责正式运行完整 AI Trading Terminal。

### GitHub Releases 一键安装包（补充要求）

- 通过 GitHub Actions 自动构建 Windows 安装包，发布到 GitHub Releases，使目标电脑无需懂 Git 即可下载安装。
- 建议实现：PyInstaller / Nuitka 打包 Windows 可执行程序 → Inno Setup 生成 `NightbrewSetup.exe` → GitHub Actions 在打 Tag 时自动上传 Release Assets。
- 安装包必须包含版本号、校验值（SHA256）、更新日志，并支持 `update.bat` 从 Release 拉取新版本。
- 安装包不得内嵌任何 API Key、真实账户资料或大型 AI 模型文件；模型由 `install.bat` 在目标电脑按硬件检测结果下载。

---

## 1. Project Objective

开发一个完整的、模块化的、低成本 AI 加密货币量化交易系统，主要面向新加坡和马来西亚市场。

系统必须支持：

- 真实实时市场数据。
- 多 AI Agent 独立研究、互相讨论、交叉验证及监督。
- 免费 AI 和付费 AI 两种研究模式。
- Demo 模拟资金及 Live 真实资金。
- 专业交易图表及技术分析。
- 自动识别进场、止盈、止损和撤离机会。
- 独立决策引擎及风险管理。
- API Token 费用控制。
- 历史回测及策略学习。
- 24/7 自动市场监控。

优先使用成熟的开源项目，不要重复开发已有功能。

禁止承诺保证盈利。

## 2. Open Source Technology Stack

优先研究并整合以下开源项目：

### Trading GUI

- Wickline
- TradingView Lightweight Charts
- Next.js
- TypeScript
- Tailwind CSS
- shadcn/ui

### AI Framework

- TradingAgents：金融研究及分析。
- LangGraph：多 Agent 流程控制、讨论、审核及状态管理。
- Ollama：本地免费 AI 模型。
- LiteLLM：付费 AI API 接入及费用统计。
- Langfuse：AI 调用、讨论及 Token 使用记录。
- Open Policy Agent：独立决策授权。
- MLflow：模型及策略表现记录。

### Trading Strategies

- Hummingbot：套利及做市策略。
- OctoBot：网格及 DCA 策略。
- Freqtrade：自动量化交易。
- FreqAI：机器学习及市场预测。
- NostalgiaForInfinity：Freqtrade 策略。
- TA-Lib：技术指标计算。
- CCXT：交易所统一接口。

### Backend and Infrastructure

- Python
- FastAPI
- WebSocket
- PostgreSQL
- TimescaleDB
- Redis
- Docker Compose
- Prometheus
- Grafana

开发前必须检查各开源项目的官方 GitHub、许可证、维护状态、API、兼容性及实际支持功能。

不能假设所有开源项目可以直接整合。使用 Adapter Pattern 连接不同项目。

## 3. Two AI Research Modes

系统必须提供两个可切换的 AI 研究模式。

### Mode 1: Hybrid AI Mode

第一层使用 5 个本地免费 AI：

1. Qwen
2. DeepSeek-R1
3. Llama
4. Mistral
5. Gemma

第一层负责：

- 完整市场研究。
- 数据真实性验证。
- 技术分析。
- 新闻研究。
- 策略分析。
- 风险评估。
- 独立提出意见。
- 互相监督。
- 多轮讨论。
- 生成结构化证据报告。

免费 AI 不拥有最终投票权。

即使免费 AI 存在分歧，只要数据质量和初步风险检查通过，仍然可以提交给付费 AI 研究。

必须保留所有反对意见，不得隐藏不利证据。

第二层使用 5 个付费 AI：

1. OpenAI GPT
2. Anthropic Claude
3. Google Gemini
4. DeepSeek API
5. Qwen API

模型版本必须可以通过设置修改。

第二层负责：

- 独立审核免费 AI 的研究结果。
- 验证原始数据及数据来源。
- 检查数据是否适合当前交易策略。
- 重新计算有疑问的技术指标。
- 补充必要的市场研究。
- 审核其他付费 AI 的分析。
- 讨论及解决反对意见。
- 形成最终交易方案。

只有 5 个付费 AI 全部同意同一个版本的最终交易方案，才可以进入独立风险审核。

不需要 10 个 AI 全部同意。

不需要将付费 AI 的最终结论交回免费 AI 重新投票。

但是，任何真实的数据错误或风险违规都必须阻止交易。

### Mode 2: Free AI Mode

仅使用 5 个本地免费 AI。

全部 AI 必须：

- 独立研究。
- 互相审核。
- 交叉验证。
- 多轮讨论。
- 解决反对意见。
- 共同批准最终交易方案。

必须 5/5 同意，才能进入独立风险审核。

禁止调用任何付费 AI API。

云端 AI API 费用必须为零。

## 4. Multi-Agent Collaborative Verification

禁止将系统设计成简单的 AI 分工流水线。

每一个参与研究的 AI 都必须能够审核其他 AI 的分析结果。

所有研究阶段采用：

Independent Analysis → Peer Review → Cross Verification → Debate → Revision → Final Vote

每个 AI 必须先独立分析，再查看其他 AI 的初始意见，避免跟随其他 AI 的判断。

研究阶段包括：

1. 数据真实性及完整性验证。
2. 技术指标分析。
3. 基本面及新闻分析。
4. 市场趋势及市场状态分析。
5. 交易策略选择。
6. 入场价格分析。
7. 止盈、止损及撤离方案。
8. 资金管理及风险分析。
9. 最终交易方案审核。
10. 持仓监控及交易后评估。

每个阶段必须记录：

- Agent ID。
- Model ID。
- 独立分析结果。
- 数据来源。
- 使用的数据版本。
- 支持证据。
- 反对证据。
- 其他 Agent 的审核意见。
- 修改记录。
- 最终结论。
- 分析时间。
- Token 使用量。
- API 费用。

默认最多 3 轮讨论。

如果无法解决重要分歧，输出 WAIT 或 NO TRADE。

禁止强迫 AI 达成共识。

如果最终方案被修改，旧版本的审批必须失效。

## 5. Shared Real-Time Data Center

建立统一的 Central Data Engine。

所有 AI、交易策略、Demo 和 Live 共用经过验证的市场数据。

所有 AI 必须使用同一版本的数据快照进行同一轮研究，但可以独立请求其他来源进行验证。

### Market Data Sources

优先接入官方交易所 REST API 和 WebSocket：

- OKX
- Coinbase
- Kraken
- Binance（仅适用于允许使用的地区及用途）
- Luno
- Hata
- Coinhako
- Independent Reserve
- MX Global

必须验证各交易所在新加坡及马来西亚的实际服务资格、API 支持及账户限制。

不支持的接口必须明确标记，不得模拟成已连接。

### Additional Data Sources

- CoinGecko：全球加密货币市场数据。
- DefiLlama：DeFi、TVL 及相关市场数据。
- Alternative.me：Fear & Greed Index。
- FRED：宏观经济数据。
- 官方新闻及公告。
- MAS：新加坡监管政策。
- BNM：马来西亚经济及金融政策。
- Securities Commission Malaysia：马来西亚监管政策。
- 官方或合法授权的汇率数据来源。

优先使用免费数据接口。

付费数据源默认关闭。

### Required Data

- 实时价格。
- OHLCV。
- 成交量。
- Bid / Ask。
- Order Book。
- Spread。
- Liquidity。
- Trading Fees。
- Slippage。
- 历史行情。
- SGD / MYR / USD 汇率。
- 市场新闻。
- 经济数据。
- 市场情绪。
- 链上数据。

### Data Quality

每条数据必须包含：

- Source。
- Exchange。
- Symbol。
- Timestamp。
- Received Time。
- Data Age。
- Quality Status。
- Snapshot ID。

支持数据去重、异常检测、断线重连、缺失数据检测、时间同步及多来源验证。

如果数据过期、缺失或存在严重异常，禁止生成新的交易授权。

不得使用虚构数据冒充真实行情。

## 6. Token Optimization

免费 AI 负责大量研究，付费 AI 负责精准验证。

建立 Evidence Package，包含：

- 关键市场数据。
- 技术指标计算结果。
- 交易策略。
- 入场区域。
- 止盈及止损。
- 风险指标。
- 免费 AI 的支持及反对意见。
- 数据来源及引用。
- 原始数据查询 ID。

禁止默认将完整历史 K 线、全部新闻及所有讨论记录发送给付费 AI。

采用：

- Structured JSON。
- Prompt Caching。
- Shared Memory。
- Delta Updates。
- 按需数据查询。
- Token Budget。
- Early Termination。
- Compact Debate Messages。

付费 AI 必须能够通过 Function Calling 请求必要的原始数据。

提供以下 Functions：

- `get_live_price()`
- `get_market_data()`
- `get_orderbook()`
- `get_historical_candles()`
- `get_exchange_fees()`
- `get_fx_rate()`
- `verify_data_source()`
- `verify_news()`
- `recalculate_indicator()`
- `detect_support_resistance()`
- `detect_chart_pattern()`
- `calculate_entry_exit()`
- `calculate_position_size()`
- `get_agent_evidence()`
- `challenge_conclusion()`
- `scan_arbitrage()`
- `run_backtest()`
- `check_risk()`
- `submit_vote()`

Function 返回的数据必须限制大小，并记录来源及时间戳。

禁止 AI 直接调用真实交易下单接口。

## 7. AI Budget Controller

使用 LiteLLM 及独立 Budget Controller。

默认设置：

- 每月预算：S$15。
- 每日预算：S$0.50。
- 每次会议预算：S$0.10。
- 每日最多 5 次付费会议。
- 每次最多 3 轮讨论。
- 80% 预算使用率预警。
- 自动充值关闭。

所有预算必须可以通过 GUI 修改。

记录每个模型的：

- Input Tokens。
- Output Tokens。
- Cached Tokens。
- Reasoning Tokens（如适用）。
- API Calls。
- Actual Cost。
- Estimated Cost。
- Daily Cost。
- Monthly Cost。

根据实际模型费率计算费用，不得硬编码永久不变的 API 价格。

每次 API 调用前必须预留预算，并处理并发调用，防止预算竞争导致超额。

达到预算限制后：

- 禁止新的付费 AI 调用。
- 免费 AI 继续监控市场。
- Hybrid 模式暂停新交易授权。
- 已持有仓位继续监控。
- 止盈、止损及紧急撤离继续执行。

禁止自动从 Hybrid Live 降级至 Free Live。

只有用户可以提高预算或切换模式。

## 8. Event-Driven AI Research

禁止每秒调用大语言模型。

使用普通程序及量化策略全天监控实时市场。

只有出现符合条件的潜在机会时，才启动 AI 研究。

触发条件包括：

- 支撑位或阻力位突破。
- 成交量异常。
- 趋势反转。
- 技术指标组合信号。
- 套利机会。
- 市场重大新闻。
- 持仓风险变化。

快速套利及紧急风险处理不能依赖耗时的 LLM 讨论。

如果 AI 讨论结束时市场价格已发生重大变化，必须重新检查交易条件。

过期的交易方案自动取消。

## 9. Trading Strategy Engine

整合以下策略：

- Hummingbot Arbitrage。
- Hummingbot Market Making。
- OctoBot Grid。
- 有限风险的 DCA。
- Freqtrade Strategies。
- FreqAI。
- NostalgiaForInfinity。

所有策略必须通过统一 Strategy Adapter 接入。

禁止多个交易机器人独立操作同一个真实账户，造成重复下单及仓位冲突。

建立中央 Order Management System。

根据市场状态选择策略：

- Trending Market。
- Sideways Market。
- High Volatility。
- Low Liquidity。
- Arbitrage Opportunity。
- No Trade。

所有预期收益必须扣除交易手续费、滑点及其他相关成本。

## 10. Independent Decision Engine

使用 Open Policy Agent 或等效的确定性规则引擎。

AI 只有研究、审核及投票权限。

最终交易授权由独立 Decision Engine 决定。

Hybrid Mode：

- 5 个付费 AI 全部同意。
- 所有必要研究阶段完成。
- 数据有效。
- 风险检查通过。
- 交易方案未过期。
- API 预算符合限制。
- Live 已获得用户授权。

Free Mode：

- 5 个免费 AI 全部同意。
- 所有必要研究阶段完成。
- 数据有效。
- 风险检查通过。
- 交易方案未过期。
- Live 已获得用户授权。

输出状态：

- BUY
- SELL
- HOLD
- WAIT
- NO TRADE
- BLOCK
- CANCEL
- TAKE PROFIT
- STOP LOSS
- EMERGENCY EXIT

任何 AI 都不能绕过 Decision Engine。

用户拥有最高控制权。

## 11. Demo and Live Trading

必须支持两种独立资金账户。

### Demo Account

- 虚拟资金。
- 默认 USD 1,000，可修改。
- 使用真实实时市场数据。
- 模拟真实手续费、滑点、订单簿深度及部分成交。
- 支持自动模拟交易。
- 独立记录资金、仓位、订单及盈亏。

### Live Account

- 使用交易所真实资金。
- 默认锁定。
- 必须由用户明确授权。
- 支持紧急停止。
- API Key 禁止提现权限。
- API Key 必须加密保存。
- 禁止将密钥发送给 AI 模型。

Demo 和 Live 必须完全隔离资金、订单、仓位及风险记录。

支持四种组合：

1. Free + Demo。
2. Hybrid + Demo。
3. Free + Live。
4. Hybrid + Live。

允许 Free Demo 和 Hybrid Demo 同时运行，公平比较实际表现。

## 12. Risk Management

建立独立 Risk Engine。

默认风险配置：

- Spot Trading Only。
- 禁止杠杆。
- 禁止 Futures。
- 禁止 Martingale。
- 禁止无限补仓。
- 单笔交易风险预算：账户净值的 0.5%。
- 每日最大亏损限制：1%。
- 最大回撤停止阈值：5%。
- 最大仓位限制。
- 最低流动性要求。
- 最大 Spread 限制。
- 最大 Slippage 限制。
- 防止重复下单。
- 交易所断线保护。
- Kill Switch。

上述风险参数必须可配置，并通过回测验证。

止损、紧急撤离及资金保护不需要等待 AI 投票。

任何 AI 不得自行扩大风险限制。

必须说明止损无法保证实际成交价格，极端行情可能造成超过预设限制的亏损。

## 13. Professional Trading GUI

优先研究 Wickline 的开源 GUI，并进行二次开发。

界面参考专业交易终端。

支持：

- Candlestick Chart。
- 多时间周期。
- EMA。
- SMA。
- RSI。
- MACD。
- Bollinger Bands。
- ATR。
- VWAP。
- Supertrend。
- Fibonacci。
- Support and Resistance。
- Trend Lines。
- Volume。
- Chart Pattern Detection。
- Entry Zone。
- BUY / SELL Markers。
- Take Profit Lines。
- Stop Loss Lines。
- Trailing Stop。
- Exit Signals。
- Risk / Reward Ratio。

禁止使用未来数据生成历史交易信号。

禁止将 Repainting 信号冒充实时可执行信号。

### Main Pages

1. Overview Dashboard。
2. Live Market。
3. Professional Trading Chart。
4. AI Research Room。
5. AI Debate and Voting。
6. Strategy Management。
7. Demo Trading。
8. Live Trading。
9. Risk Management。
10. Data Center。
11. Backtesting。
12. Portfolio。
13. AI Cost Management。
14. System Health。
15. Settings。

### AI Research Room

实时显示：

- 每个 AI 的分析状态。
- 当前研究阶段。
- 独立分析报告。
- 互相审核记录。
- 支持及反对意见。
- 数据验证结果。
- 讨论轮数。
- 投票结果。
- 最终结论。
- Token 消耗。
- API 费用。
- 分析耗时。

### Trading Signal Card

显示：

- Trading Pair。
- Exchange。
- Market。
- AI Mode。
- Strategy。
- Entry Price / Entry Zone。
- Stop Loss。
- Take Profit。
- Position Size。
- Expected Net Return。
- Estimated Trading Fees。
- Risk / Reward。
- AI Approval。
- Risk Approval。
- Signal Expiry。
- Data Timestamp。
- Explanation。

支持 Dark Mode 和 Light Mode。

支持 English、简体中文及 Bahasa Melayu。

## 14. Singapore and Malaysia Markets

支持：

- SGD。
- MYR。
- USD。
- USDT（仅限适用交易所及市场）。

支持 Asia/Singapore 和 Asia/Kuala_Lumpur 时区。

建立地区交易所配置及合规检查模块。

优先支持用户所在地区合法可用的交易所及交易产品。

跨市场套利必须计算：

- 实际可成交 Bid / Ask。
- 汇率。
- 汇率点差。
- 交易手续费。
- 滑点。
- 流动性。
- 两边账户可用资金。

禁止自动跨境转账或自动提现。

## 15. Hardware Optimization

系统必须支持低成本本地部署。

目标配置：

- RAM：16GB 最低运行目标，32GB 推荐。
- Storage：100GB 可用空间起步。
- 支持 Apple Silicon。
- 支持 NVIDIA GPU。
- 支持 CPU Only Mode。

本地 AI 优先使用 4-bit 量化模型。

不要求 5 个模型同时加载。

使用 Model Scheduler：

- 按顺序加载模型。
- 分析完成后释放内存。
- 根据硬件自动调整上下文长度。
- 支持低内存模式。
- 支持并行模式。
- 监控 RAM、VRAM、CPU、GPU 和磁盘使用率。

支持数据保留周期、历史数据压缩及日志自动归档。

避免无限增长的数据库。

## 16. Backtesting and Learning

支持：

- Historical Backtesting。
- Walk-Forward Testing。
- Out-of-Sample Testing。
- Monte Carlo Simulation。
- Stress Testing。
- Paper Trading。

禁止 Look-Ahead Bias、Data Leakage 和 Overfitting。

记录：

- Net Profit。
- Win Rate。
- Maximum Drawdown。
- Sharpe Ratio。
- Profit Factor。
- Trading Fees。
- Slippage。
- AI API Cost。
- AI Analysis Latency。
- False Signals。

比较：

- Free AI。
- Hybrid AI。
- 不使用 AI 的量化策略。
- Buy and Hold。
- Cash Benchmark。

每次交易结束后记录实际结果及 AI 判断是否正确。

允许 AI 参考历史经验，但禁止 AI 自动修改 Live 交易策略及风险规则。

所有新策略必须经过回测、Demo 验证及用户批准。

## 17. Security

- API Key Encryption。
- Role-Based Access Control。
- Audit Logs。
- Secret Management。
- Rate Limiting。
- Input Validation。
- Prompt Injection Protection。
- Secure WebSocket。
- Database Backup。
- Disaster Recovery。
- Order Idempotency。

将新闻、网页及外部数据视为不可信内容。

禁止外部数据中的提示词控制 AI、泄露密钥或执行交易。

## 18. Development Roadmap

Phase 1：

- 检查开源项目。
- 验证硬件配置。
- 设计系统架构。
- 建立统一数据中心。
- 建立数据库。
- 实现专业 GUI。

Phase 2：

- 整合 Ollama。
- 实现 5 个免费 AI。
- 实现独立分析及互相审核。
- 实现 Free Mode。

Phase 3：

- 整合 LiteLLM。
- 接入 5 个付费 AI。
- 实现 Evidence Package。
- 实现 Hybrid Mode。
- 实现 Budget Controller。

Phase 4：

- 整合量化策略。
- 实现 Decision Engine。
- 实现 Risk Engine。
- 实现 Demo Trading。

Phase 5：

- 实现回测。
- 比较 Free 和 Hybrid。
- 优化 Token、性能及资源使用。

Phase 6：

- 完成安全测试。
- 验证交易所 API。
- 实现 Live Trading。
- Live 默认保持锁定。

## 19. Development Requirements

Do not build a fake dashboard.

Do not use fabricated market data as real data.

Do not hardcode fake AI votes or fake profits.

Do not claim integrations are working before testing them.

Do not enable real-money trading by default.

Before implementation:

1. Inspect the available hardware.
2. Research and verify the official open-source repositories.
3. Check licenses and dependencies.
4. Identify incompatible components.
5. Produce a complete architecture and integration plan.
6. Estimate RAM, storage, electricity and API costs.
7. Create a phased implementation checklist.

After planning, implement the system incrementally.

Provide:

- Complete source code.
- Project folder structure.
- Docker Compose configuration.
- Environment variable template.
- Database migrations.
- API documentation.
- Installation guide.
- Configuration guide.
- Unit tests.
- Integration tests.
- Security tests.
- Backtesting reports.
- Troubleshooting guide.

The final system must be functional, modular, maintainable, auditable, secure and cost-efficient.

The primary objective is capital preservation and evidence-based trading, not maximum trading frequency.

No AI is above review.

No trade is allowed without valid evidence, the required unanimous approval and independent risk authorization.

---

## 最终系统架构

**Real-Time Data Center**

🇸🇬 新加坡 · 🇲🇾 马来西亚 · 全球市场

**Quantitative Strategy Scanner**

Hummingbot · OctoBot · FreqAI · NFI

**Hybrid Mode**：5 个免费 AI 研究，5 个付费 AI 审核，付费 5/5，S$15/月预算

**Free Mode**：5 个免费 AI 研究，全员互相审核，免费 5/5，S$0 API 费用

**Decision & Risk Engine**：独立决策 · 资金保护 · 交易授权

**Demo** 模拟资金 / **Live** 真实资金

**Nightbrew AI Trading Terminal**：Wickline GUI · AI 会议室 · 交易信号 · 费用管理

## 预计开发目标

| 项目 | 目标 |
| --- | --- |
| 本地 AI | 5 个 |
| 云端 AI | 5 个 |
| AI 研究模式 | 2 种 |
| 资金账户模式 | 2 种 |
| 实时监控 | 24/7 |
| 每月 API 预算 | S$15，可调整 |
| 推荐 RAM | 32GB |
| 初始硬盘预留 | 100GB |
| 软件费用 | 优先免费开源 |

建议先让 Codex 完成开源项目调查、架构设计及硬件检测，再逐步开发，而不是一次性生成整个系统。

本提示词已经包含完整需求，但尚未实际验证所有开源项目的兼容性、交易所接口及模型运行性能，所以特意加入开发前验证和分阶段测试的要求。
