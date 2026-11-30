# Nightbrew AI Trading Terminal — 回测报告模板

> 版本：v1.0（**空白模板**） | 日期：2026-11-30 | 作者：data-analyst（范数）
>
> **状态声明（最重要）**：本文件是 MASTER_PROMPT §19 交付清单中
> 「Backtesting reports」的**可填写模板**，**不是回测结果报告**。
> 当前仓库**没有任何真实回测运行结果**：未加载已验证历史行情、未产生任何交易、
> 未计算任何收益或指标。表中所有数值栏均为 `—（待实测填写）`。
>
> **硬约束**：
> - 禁止填入虚构行情、虚构收益、虚构 AI 投票或「示例数字」冒充结果；
> - 禁止把测试夹具（`tests/*.py` 中标注 `synthetic/test-only` 的输入）当作回测数据；
> - 禁止 Look-Ahead / 使用未来数据 / 用未完成 K 线作为信号依据；
> - 禁止在未标注 `LOW_CONFIDENCE` 的情况下用小样本下结论；
> - 系统**不承诺盈利**；资本保全与证据化决策优先于交易频率。

---

## 0. 使用规则

1. 复制本模板为 `docs/reports/BACKTEST_<run_id>.md`，一个 `run_id` 一份报告。
2. 只填写**由 `backend/app/backtest/` 实际运行产出**的数值，并附上可复现命令、
   数据版本与代码版本。
3. 任何一栏无法从运行结果取得，保留 `—（待实测填写）` 并在 §7「限制」中说明原因，
   **不要估算、不要插值、不要写 0 冒充「没有」**。
4. 指标口径以 `docs/METRICS.md` 为准；字段以
   `backend/app/backtest/metrics.py::MetricsReport` 为准。
5. 报告必须经防 Look-Ahead 检查（§5）全部勾选后才能对外引用结论。

---

## 1. 报告元数据（待填）

| 字段 | 值 | 来源 / 说明 |
| --- | --- | --- |
| `run_id` | —（待实测填写） | `BacktestResult.run_id` |
| `dataset_id` | —（待实测填写） | `BacktestResult.dataset_id`；必须指向固定版本的历史快照/Parquet 归档 |
| 回测标的 `symbol` | —（待实测填写） | `BacktestResult.symbol` |
| 时间窗口（起 / 止） | —（待实测填写） / —（待实测填写） | 数据实际覆盖范围，含时区 |
| `timeframe` | —（待实测填写） | 与 `get_historical_candles(timeframe=...)` 一致 |
| 数据版本 / `snapshot_id` | —（待实测填写） | 与实盘同源；历史快照版本固定，禁止中途换版 |
| 数据归档路径 + SHA256 | —（待实测填写） | Parquet / 归档文件校验值，保证可复现 |
| 数据源验证状态 | —（待实测填写） | 必须是 `VERIFIED` 且 `enabled=true` 的源；写清 `verified_by` 与验证日期 |
| 代码版本（git commit） | —（待实测填写） | 便于复现；不得用「最新版」代替 |
| `BacktestConfig.initial_capital` | —（待实测填写） | 初始资金 |
| `BacktestConfig.fee_bps` | —（待实测填写） | 手续费（基点），必须来自 `get_exchange_fees` 生效版本 |
| `BacktestConfig.slippage_bps` | —（待实测填写） | 滑点模型输入，须说明依据 |
| `BacktestConfig.position_fraction` | —（待实测填写） | 单笔仓位比例 |
| `BacktestConfig.risk_free_daily` | —（待实测填写） | Sharpe 的无风险日收益；为 0 时须标注 `RF=0` |
| 执行环境 | —（待实测填写） | 目标电脑硬件档位 / Python 版本 / 依赖版本 |
| 执行人 / 复核人 | —（待实测填写） / —（待实测填写） | 结果需人工复核 |
| 报告日期 | —（待实测填写） | |

---

## 2. 数据与方法（待填）

### 2.1 可用方法（来自 `backend/app/backtest/`）

| 方法 | 入口 | 用途 | 本次是否执行 |
| --- | --- | --- | --- |
| 历史回测 | `engine.run_historical` | 基准单次回放 | —（待实测填写） |
| Walk-Forward | `engine.run_walk_forward` + `validators.split_walk_forward` | 滚动训练/验证切分 | —（待实测填写） |
| Out-of-Sample | `engine.run_oos` + `validators.check_oos_isolation` | 样本外隔离验证 | —（待实测填写） |
| Monte Carlo | `engine.run_monte_carlo` + `validators.monte_carlo_seeds` | 随机化稳健性 | —（待实测填写） |
| Stress / 情景 | `engine.run_stress` / `apply_stress` + `validators.validate_stress_scenario` | 极端行情与成本冲击 | —（待实测填写） |
| 基准对比 | `comparison.compare` / `buy_and_hold` / `cash_benchmark` | 五模式横向对比 | —（待实测填写） |

### 2.2 数据口径声明

- [ ] 所有 K 线来自 `get_historical_candles(only_closed=true)`，**无未完成 K 线**
- [ ] 指标重算使用同一 `snapshot_id` 与 `candle_range`，**无 repaint**
- [ ] 手续费与滑点已计入净收益（Net Profit 交易口径与 All-in 口径分别给出）
- [ ] 跨币种收益的 FX 汇率有 `rate_type` 与 `as_of`
- [ ] 无未来数据泄漏（§5 全部勾选）
- [ ] 数据缺失/过期处如实标注，未用样例数据填补

### 2.3 样本量与置信度

| 字段 | 值 |
| --- | --- |
| 平仓交易笔数 | —（待实测填写） |
| 回测覆盖天数 | —（待实测填写） |
| 是否标记 `LOW_CONFIDENCE` | —（待实测填写） |

> 规则（`docs/METRICS.md` §1 / `MetricsReport.low_confidence`）：
> **平仓笔数 < 30 或覆盖天数 < 30 天**必须标记 `LOW_CONFIDENCE`，
> 并且不得据此下「策略有效」的结论。

---

## 3. 绩效指标（`MetricsReport` 字段，全部待填）

| # | 字段 | 值 | 计算口径（`docs/METRICS.md`） |
| --- | --- | --- | --- |
| 1 | `net_profit_trading` | —（待实测填写） | Σ[(exit−entry)×qty×direction − fee − slippage]；不含 AI 成本 |
| 2 | `net_profit_allin` | —（待实测填写） | 上式 − Σ `ai_cost_allocated` |
| 3 | `return_pct` | —（待实测填写） | Net Profit / initial_capital；有出入金用 TWR |
| 4 | `win_rate_pct` | —（待实测填写） | `count(net_pnl>0)/count(closed_trades)×100`；0 收益不算赢 |
| 5 | `max_drawdown_pct` | —（待实测填写） | `min(E_t / max_{s≤t}E_s − 1)` 绝对值；同时给「日终」与「收盘 K 线」两版 |
| 6 | `sharpe` | —（待实测填写） | `(mean(r_d)−rf_d)/stdev(r_d)×√365`；样本标准差 n−1；`stdev=0` 返回 `N/A` |
| 7 | `profit_factor` | —（待实测填写） | `Σ max(net_pnl,0) / \|Σ min(net_pnl,0)\|`；无亏损交易返回 `N/A`，**不写 ∞** |
| 8 | `profit_factor_allin` | —（待实测填写） | 同上，用 `net_pnl_allin` |
| 9 | `fees` | —（待实测填写） | Σ 手续费 |
| 10 | `slippage` | —（待实测填写） | Σ 滑点成本 |
| 11 | `ai_api_cost` | —（待实测填写） | Σ AI 调用实际成本；**Free Mode 恒为 0** |
| 12 | `analysis_latency_p50_ms` | —（待实测填写） | AI 分析延迟 p50 |
| 13 | `analysis_latency_p95_ms` | —（待实测填写） | AI 分析延迟 p95（行情漂移风险） |
| 14 | `false_signal_rate_pct` | —（待实测填写） | 被撤销/判定错误的信号 / 全部信号 ×100 |
| 15 | `expectancy` | —（待实测填写） | `WinRate×AvgWin − (1−WinRate)×\|AvgLoss\|` |
| 16 | `realized_rr` | —（待实测填写） | 平均「实际盈利 / 初始风险金额」 |
| 17 | `net_profit_per_ai_dollar` | —（待实测填写） | All-in 净利 / Σ AI 成本；成本为 0 时返回 `N/A` |
| 18 | `low_confidence` | —（待实测填写） | `true` / `false`（见 §2.3） |
| 19 | `notes` | —（待实测填写） | 数据异常、口径调整、剔除样本等说明 |

补充观察字段（若可获得）：`average_win` / `average_loss` / `payoff_ratio` /
`exposure_time` / `turnover` / `fee_ratio` / 按日终与按收盘 K 线两版 Max DD。

> **不要**把 `N/A` 写成 0，也不要把「无亏损交易」写成 ∞。

---

## 4. 模式对比（`comparison.ComparisonRow`，全部待填）

| 模式 / 基准 | `run_id` | Net Profit（All-in） | Win Rate | Max DD | Sharpe | Profit Factor | AI 成本 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Free Mode（5 个本地免费 AI） | — | — | — | — | — | — | — |
| Hybrid Mode（+5 个付费 AI 审核） | — | — | — | — | — | — | — |
| Buy & Hold | — | — | — | — | — | — | — |
| Cash（持币） | — | — | — | — | — | — | — |
| 第五基准（待定义） | — | — | — | — | — | — | — |

对比口径要求：

- 所有行使用**同一 `dataset_id` / 同一时间窗口 / 同一 `BacktestConfig`**；
- Hybrid 行必须给出付费 AI 的 `ai_api_cost` 与预算口径（S$15/月、S$0.50/日、S$0.10/会议）；
- Free 行付费 API 成本必须为 0；
- 若某基准无法运行，写「未执行 + 原因」，**不要估算**。

---

## 5. 防 Look-Ahead 检查清单（逐项勾选后才能引用结论）

| # | 检查项 | 工具 / 依据 | 结果 |
| --- | --- | --- | --- |
| 1 | 训练/验证切分无重叠、无未来数据 | `validators.split_walk_forward` / `Split` | [ ] |
| 2 | 样本外隔离通过 | `validators.check_oos_isolation` | [ ] |
| 3 | 严格视图下无未来 Bar 访问 | `validators.assert_no_lookahead`（`LookAheadError`） | [ ] |
| 4 | 信号时间戳不早于所用数据时间 | `validators.validate_signal_timestamp` | [ ] |
| 5 | 只使用已收盘 K 线 | `only_closed=true` | [ ] |
| 6 | 指标重算绑定同一快照与区间 | `recalculate_indicator` 契约 | [ ] |
| 7 | `run_backtest` 只回摘要，未把未来数据回传 AI | `DATA_CENTER.md` §7.3 | [ ] |
| 8 | Monte Carlo 使用固定可复现 seeds | `validators.monte_carlo_seeds` | [ ] |
| 9 | 压力情景参数合法 | `validators.validate_stress_scenario` | [ ] |
| 10 | 回测数据版本固定且与实盘同源 | `dataset_id` + SHA256 | [ ] |

任一项未通过 → **报告不得对外引用结论**，先修复并重跑。

---

## 6. 三层结论（实测后填写，禁止预填）

> 按「现状 → 原因 → 建议」逐层收敛；每条结论都要附数字与口径说明。

| 层次 | 内容 | 状态 |
| --- | --- | --- |
| **现状：发生了什么** | —（待实测填写） | [ ] |
| **原因：为什么** | —（待实测填写） | [ ] |
| **建议：该怎么做** | —（待实测填写） | [ ] |

结论书写要求：

- 引用 §3 的具体字段值，并注明口径（交易口径 / All-in、日终 / 收盘 K 线）；
- 若为 `LOW_CONFIDENCE`，结论必须以「样本不足，不足以支持…」开头；
- 若 Free 与 Hybrid 差异不显著，如实写「未观察到显著差异」，不得夸大为「更优」；
- 明确列出本次未覆盖的市场状态（如极端行情、低流动性、跨币种）作为限制。

---

## 7. 限制与披露（模板）

| 项 | 是否适用 | 说明 |
| --- | --- | --- |
| 样本不足（<30 笔 / <30 天） | [ ] | —（待实测填写） |
| 数据版本未固定 / 未验证 | [ ] | —（待实测填写） |
| 未覆盖极端行情 / 流动性枯竭 | [ ] | —（待实测填写） |
| 止损/市价单不保证实际成交价格 | [x] | **固定披露，任何报告都要保留** |
| Demo 盯市估值使用平均成本 | [ ] | 生产需接 Data Engine 实时价格计算 equity / drawdown |
| 未接入真实交易所 / Live 未实测 | [ ] | `LiveAccount._apply_fill` 明确拒绝 / `NotImplementedError` |
| AI 结论未经独立风控授权 | [ ] | 回测结论不等于交易授权 |
| 系统不承诺盈利 | [x] | **固定披露，任何报告都要保留** |

---

## 8. 复现与附件（待填）

```bash
# 仅示意命令骨架；具体 run_id / dataset_id / 参数必须由实际运行记录填写
python -m unittest tests.test_backtest -v          # 本机无 pytest，需目标电脑执行
# 实际回测运行命令：—（待实测填写）
# 数据归档路径与 SHA256：—（待实测填写）
```

| 附件 | 路径 / 校验值 | 状态 |
| --- | --- | --- |
| 回测原始结果（JSON/CSV） | —（待实测填写） | [ ] |
| 权益曲线 | —（待实测填写） | [ ] |
| 交易明细（含 fee / slippage） | —（待实测填写） | [ ] |
| 数据归档与 SHA256 | —（待实测填写） | [ ] |
| 运行日志与审计事件 | —（待实测填写） | [ ] |
| 参数快照（`BacktestConfig`） | —（待实测填写） | [ ] |

---

## 9. 禁止事项（复核清单）

- [ ] 未填入任何虚构行情、虚构收益、虚构 AI 投票或「示例数字」
- [ ] 未把 `synthetic/test-only` 测试夹具当作回测数据
- [ ] 未使用未来数据 / 未完成 K 线 / repaint 指标
- [ ] 未把 `N/A` 写成 0 或 ∞，未把 `LOW_CONFIDENCE` 结果写成确定性结论
- [ ] 未因「结果好看」而放宽风控阈值、预算或关闭 Data Gate
- [ ] 未宣称系统可盈利、可稳定跑赢基准或已具备 Live 交易能力
- [ ] 所有数值都能由 §8 的复现命令与附件重新得到

---

## 10. 相关文档

| 文档 | 用途 |
| --- | --- |
| `docs/METRICS.md` | Net Profit / Win Rate / Max DD / Sharpe / Profit Factor 等完整口径 |
| `docs/DATA_CENTER.md` | 历史快照、Parquet 归档、`only_closed` 与 19 Function 契约 |
| `docs/ARCHITECTURE.md` | 回测与实盘同源、防 Look-Ahead 架构边界 |
| `docs/CONFIGURATION.md` | 风险阈值、预算阈值、模型配置 |
| `backend/app/backtest/metrics.py` | `MetricsReport` 字段与 `compute_metrics()` |
| `backend/app/backtest/validators.py` | `assert_no_lookahead` / `split_walk_forward` / `check_oos_isolation` |
| `backend/app/backtest/comparison.py` | `ComparisonRow` / `compare` / 基准 |
