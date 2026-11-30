# Nightbrew AI Trading Terminal — 指标字典（Metrics Dictionary）

> 版本：v1.0（Phase 1 设计稿） | 日期：2026-11-30 | 作者：data-analyst（范数）
> 依据：`MASTER_PROMPT.md` 第 7、15、16 节；`docs/DATABASE_SCHEMA.md`；`docs/DATA_CENTER.md`
> **状态声明：本文是指标口径定义，不含任何实测值或虚构收益。所有数值必须由系统实际运行后计算得出。**

---

## 0. 通用口径

| 项目 | 约定 |
| --- | --- |
| 记账本位币 | 默认 **SGD**；同时输出 USD 视图，按成交时点 `fx_rates.rate`（非当前价、非未来价）换算 |
| 金额精度 | `numeric(20,8)`；展示层四舍五入到 2 位，计算层不提前舍入 |
| 时间 | UTC 计算；日频指标以 UTC 日界切分，GUI 可切换本地日界但需标注 |
| 已实现 vs 浮动 | 绩效指标默认只用**已平仓**交易；浮动盈亏单独列示，不混入 Net Profit |
| AI 成本 | 提供两个版本：`net_pnl`（已扣手续费+滑点）与 `net_pnl_allin`（再扣 AI 成本），看板默认展示 all-in 并标注 |
| 样本不足 | 样本数 < 30 笔或运行 < 30 天时，Sharpe / Max DD 标记 `LOW_CONFIDENCE`，不得据此宣称策略有效 |
| Demo / Live | 严格分开计算，禁止合并；比较 Free vs Hybrid 时账户模式与资金规模必须一致 |
| 不可造假 | 无数据时指标显示 `N/A` 并显示缺失原因；禁止用 0、样例值或估算值冒充实际结果 |

---

## 1. 交易绩效指标

### 1.1 指标定义

| 指标 | 计算口径 | 数据来源 | 注意 |
| --- | --- | --- | --- |
| **Net Profit（交易口径）** | `Σ_i [ (exit_price_i - entry_price_i) × qty_i × direction_i - fee_i - slippage_i ]`，direction：LONG=+1 / SHORT=-1 | `orders`、`positions_*`、`backtest_trades.net_pnl` | 含部分成交时按 `avg_fill_price` 加权；不含 AI 成本 |
| **Net Profit（All-in）** | `Net Profit（交易口径） - Σ ai_cost_allocated_i` | 上式 + `api_usage.actual_cost` | 成本按 session 归属分摊到该 session 产生的交易 |
| **Return %** | `Net Profit / initial_capital × 100`；有出入金时用 TWR：`Π(1+r_t) - 1`，其中 `r_t = (E_t - C_t) / E_{t-1}`（`C_t`=当日净入金） | `account_balances`、`orders` | 出金不计为亏损 |
| **Win Rate** | `count(net_pnl > 0) / count(closed_trades) × 100` | `backtest_trades`、`positions_*` | 平仓口径；0 收益计为不赢；“平仓笔数 < 30”标记低置信度 |
| **Maximum Drawdown** | `min_t ( E_t / max_{s≤t} E_s - 1 ) × 100`，取绝对值展示；`E_t` = 已实现权益 + 浮动盈亏 | 日终权益曲线（由 `account_balances` + `positions_*` 生成） | 同时给出「按日终」与「按收盘 K 线」两版；日内极值需 tick 数据，标注 `intraday` |
| **Sharpe Ratio** | `(mean(r_d) - rf_d) / stdev(r_d) × √365`，`r_d` = 日收益率，`rf_d` = FRED 3M T-bill 日化并经 FX 转 SGD；无 rf 时取 0 并标记 `RF=0` | `account_balances`、`macro_indicators`、`fx_rates` | 使用样本标准差（n-1）；`stdev=0` 时返回 `N/A`；3M T-bill 若为年化则 `/365` |
| **Profit Factor** | `Σ max(net_pnl_i,0) / |Σ min(net_pnl_i,0)|` | `backtest_trades` | 无亏损交易时返回 `N/A`（不写 ∞）；All-in 版本用 `net_pnl_allin` |

### 1.2 辅助绩效指标

| 指标 | 公式 | 用途 |
| --- | --- | --- |
| Average Win / Loss | `mean(net_pnl | >0)` / `mean(net_pnl | <0)` | 判断盈亏比 |
| Expectancy（期望值） | `WinRate × AvgWin - (1-WinRate) × |AvgLoss|` | 每笔交易期望 |
| Payoff Ratio | `AvgWin / |AvgLoss|` | 与 R:R 区分（实际 vs 计划） |
| Realized R:R | `mean(实际盈利 / |初始风险金额|)`，初始风险 = `entry × qty - stop_loss × qty` | 检验止损有效性 |
| Exposure Time | `Σ 持仓时长 / 回测总时长 × 100` | 资金利用率 |
| Turnover | `Σ (qty × price) / 平均账户权益` | 手续费敏感度 |
| Fee Ratio | `Σ fee / Σ |gross_pnl|` | 成本占比 |
| Slippage (bps) | `mean(|avg_fill_price - expected_price| / expected_price × 10000)` | 执行质量 |
| False Signal Rate | `count(signal 被撤销或亏损且 AI 判定错误) / count(signals)` | 对应 §16 False Signals |
| AI Analysis Latency | `agent_analysis.latency_ms` 的 p50/p95 | 行情漂移风险（§8） |
| Net Profit per AI Dollar | `Net Profit（All-in） / Σ ai_cost` | AI 边际价值，成本为 0 时返回 `N/A` |

### 1.3 计算示例 SQL

```sql
-- 交易绩效总览（回测 run_id 或实盘 account_type 二选一）
WITH closed AS (
  SELECT net_pnl, net_pnl - ai_cost_allocated AS net_pnl_allin,
         exit_time - entry_time AS duration, false_signal
  FROM backtest_trades WHERE run_id = $1
)
SELECT
  count(*) AS trades,
  sum(net_pnl) AS net_profit_trading,
  sum(net_pnl_allin) AS net_profit_allin,
  100.0 * count(*) FILTER (WHERE net_pnl > 0) / nullif(count(*),0) AS win_rate_pct,
  sum(net_pnl) FILTER (WHERE net_pnl > 0) /
    nullif(abs(sum(net_pnl) FILTER (WHERE net_pnl < 0)),0) AS profit_factor,
  avg(net_pnl) AS expectancy,
  100.0 * count(*) FILTER (WHERE false_signal) / nullif(count(*),0) AS false_signal_pct
FROM closed;

-- Max DD 与 Sharpe（日频权益）
WITH eq AS (
  SELECT day, equity,
         max(equity) OVER (ORDER BY day ROWS UNBOUNDED PRECEDING) AS peak
  FROM v_equity_curve WHERE day BETWEEN $1 AND $2
), dd AS (
  SELECT min(equity / nullif(peak,0) - 1) AS max_dd FROM eq
), r AS (
  SELECT day, (equity - lag(equity) OVER (ORDER BY day))
              / nullif(lag(equity) OVER (ORDER BY day),0) AS ret
  FROM eq
)
SELECT dd.max_dd * 100 AS max_drawdown_pct,
       sqrt(365) * (avg(r.ret) - 0) / nullif(stddev_samp(r.ret),0) AS sharpe
FROM dd, r;   -- rf 接入后把 0 替换为日化无风险利率
```

---

## 2. AI 成本指标（AI Cost / Budget）

### 2.1 Token 与成本口径

| 字段 | 定义 | 计费处理 |
| --- | --- | --- |
| `input_tokens` | 非缓存的输入 token（规范化后） | 按 `input_per_1m_sgd` 计费 |
| `output_tokens` | 模型输出 token | 按 `output_per_1m_sgd` 计费 |
| `cached_tokens` | 命中 Prompt Cache 的输入 token | 按 `cached_input_per_1m_sgd` 计费；若供应商将其计入 input，需归一化避免重复计费 |
| `reasoning_tokens` | 推理模型额外 token（如适用） | 若 `reasoning_per_1m_sgd` 非空则单独计费；否则按 output 费率计费（在 rate card 注明） |
| `api_calls` | 实际调用次数（含重试成功/失败次数分别统计） | 失败调用若计费则计入 actual cost |

```text
actual_cost = input_tokens/1e6 × input_rate
            + output_tokens/1e6 × output_rate
            + cached_tokens/1e6 × cached_rate
            + reasoning_tokens/1e6 × coalesce(reasoning_rate, output_rate)

estimated_cost = 调用前的预算预留值（按 max_tokens 上界估算）
cost_variance  = actual_cost - estimated_cost
```

- 费率来自 `model_rate_cards`，按 `effective_from ≤ called_at` 取最新一条；**不得硬编码永久价格**。
- 非 SGD 费率按调用时点 `fx_rates` 换算，记录 `fx_rate_id`。
- 免费 AI（Ollama）`actual_cost = 0`，但仍记录 token 与耗时（电力/硬件成本不计入 API 预算）。

### 2.2 成本指标清单

| 指标 | 公式 | 用途 |
| --- | --- | --- |
| Daily Cost | `Σ actual_cost WHERE called_at ∈ 当日` | 对照 S$0.50/日上限 |
| Monthly Cost | `Σ actual_cost WHERE called_at ∈ 当月` | 对照 S$15/月上限 |
| Meeting Cost | `Σ actual_cost GROUP BY session_id` | 对照 S$0.10/会上限 |
| Budget Utilization | `consumed_sgd / limit_sgd × 100`（分 MONTH/DAY/MEETING） | ≥80% 触发预警 |
| Reserved vs Consumed | `reserved_sgd - consumed_sgd` | 并发预留未释放异常监控 |
| Cost per Signal | `Σ actual_cost / count(signals)` | 单信号成本 |
| Cost per Approved Signal | `Σ actual_cost / count(signals WHERE status='APPROVED')` | 有效决策成本 |
| Cost per Winning Trade | `Σ ai_cost_allocated / count(net_pnl>0)` | 盈利交易获客成本类比 |
| Token Mix | 各类 token / 总 token | 发现缓存与推理浪费 |
| Cache Hit Rate | `cached_tokens / (input_tokens + cached_tokens)` | Prompt Caching 效果 |
| Cost Variance % | `Σ cost_variance / Σ estimated_cost × 100` | 预算估算准确度 |
| Paid Meetings / Day | `count(sessions WHERE mode='HYBRID' AND started_at ∈ 当日)` | 对照每日最多 5 次 |
| Free-Mode API Cost | 恒为 0（若非 0 则为**违规事件**） | 硬校验，写入 `risk_events` |

### 2.3 预算门禁联动（MASTER_PROMPT §7）

| 条件 | 系统行为 |
| --- | --- |
| 任一 scope 使用率 ≥80% | GUI 预警 + `audit_logs` 记录 |
| 任一 scope 使用率 ≥100% 或预留失败 | 拒绝新付费调用；Hybrid 暂停新交易授权；Free 模式监控继续 |
| 预算耗尽 | 已持仓继续监控；止盈/止损/紧急撤离继续执行（不依赖 AI） |
| 自动充值 | 永远关闭，配置项只读 |
| 用户提高预算 / 切换模式 | 唯一恢复途径；记 `audit_logs.actor_type='USER'` |

> 并发安全：`budget_ledger` 使用 `SELECT ... FOR UPDATE` + `version` 乐观锁；预留超时（默认 5 分钟）未提交则自动释放。

---

## 3. 系统健康指标

| 指标 | 口径 | 告警阈值（建议） |
| --- | --- | --- |
| Feed Availability | `成功心跳数 / 期望心跳数 × 100`，按 source 与 overall 分别算 | <99% WARN；<95% CRITICAL |
| WS Reconnect Count | 单位时间重连次数（按源） | >3 次/小时 WARN |
| Ingest Lag p50/p95 | `received_time - timestamp`（ms，已做时钟校正） | p95 > 2000ms WARN |
| Data Age p95 | 查询时重算的 `data_age_ms` p95 | >10s CRITICAL（价格） |
| Snapshot Publish Latency | `frozen_at - as_of_ts`（ms） | >500ms WARN |
| Snapshot Valid Rate | `FROZEN 且未过期 / 总快照 × 100` | <95% WARN |
| Function Call Error Rate | `error calls / total calls × 100` | >2% WARN |
| Decision Latency | 从 snapshot frozen 到 signal 创建的 p95 | >300s（触发 §8 重检）WARN |
| Kill Switch Status | 布尔量（必须默认 armed） | disarmed 且 LIVE 模式 → CRITICAL |
| API Success Rate | `call_status='OK' / total` | <98% WARN |
| DB Growth / Day | `pg_database_size` 日增量 | >1GB/日 WARN |
| Disk Days Remaining | `可用空间 / DB 日增量` | <30 天 WARN；<7 天 CRITICAL |
| Backup Freshness | `now() - 最近成功备份时间` | >24h WARN |
| Budget Breach Count | 单位时间超预算拒绝次数 | >0 WARN（说明配置/预测不准） |

---

## 4. 数据质量指标

### 4.1 指标定义

| 指标 | 公式 | 口径说明 |
| --- | --- | --- |
| Completeness（完整率） | `(expected_records - missing_records) / expected_records × 100` | expected 按各源配置节奏与 K 线网格计算 |
| Freshness p95 | `percentile_cont(0.95) of data_age_ms` | 按 symbol × source 分组 |
| Duplicate Rate | `duplicates / received_total × 100` | >5% 说明源或适配器异常 |
| Anomaly Rate | `count(OUTLIER or SUSPECT) / received_total × 100` | 异常命中不等于数据错误，需复核 |
| Divergence Rate | `count(DIVERGENT) / count(cross_validation_checks) × 100` | 多源分歧比例 |
| Cross-Source Agreement | `1 - Divergence Rate` | 关键价一致性 |
| Time Skew | `abs(clock_offset_ms)` 的 p95 / max | 按 `data_snapshots.clock_offset_ms` |
| Gap Count | `data_quality_events.event_type='GAP'` 计数（窗口内） | 未补齐的 gap 必须阻止授权 |
| Backfill Rate | `BACKFILLED / MISSING × 100` | 缺失恢复能力 |
| Single-Source Ratio | `SINGLE_SOURCE 记录 / 总记录 × 100` | 影响 Live 授权可行性 |
| Data Gate Block Rate | `signals.data_gate='BLOCK' / 触发检查次数` | 数据门禁触发频率 |
| Quality Score | 每条记录 0–1，由校验项加权：新鲜度 0.3 + 一致性 0.3 + 完整性 0.2 + 时间同步 0.1 + 结构合法性 0.1 | 与 `quality_status` 双轨展示 |

**综合数据健康分（Data Health Score）**

```text
score = 100
      - 30 × (1 - completeness_pct/100)
      - 25 × min(freshness_p95_ms/10000, 1)
      - 20 × divergence_rate_pct/100
      - 15 × min(time_skew_p95_ms/1000, 1)
      - 10 × duplicate_rate_pct/100
下限 0，上限 100；任一项 CRITICAL 时强制显示「不可授权」而非仅看分数。
```

### 4.2 计算 SQL 示例

```sql
-- 最近 24h 数据质量概览
SELECT
  source_id,
  count(*) FILTER (WHERE event_type='DUPLICATE') AS duplicates,
  count(*) FILTER (WHERE event_type IN ('OUTLIER','ROC_SPIKE','TWAP_DEVIATION')) AS anomalies,
  count(*) FILTER (WHERE event_type='DIVERGENT') AS divergences,
  count(*) FILTER (WHERE event_type='GAP' AND resolved_at IS NULL) AS open_gaps,
  count(*) FILTER (WHERE event_type='TIME_SKEW') AS skew_events
FROM data_quality_events
WHERE detected_at > now() - interval '24 hours'
GROUP BY source_id;

-- 快照新鲜度与时钟偏差
SELECT status,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY clock_offset_ms) AS skew_p95_ms,
       count(*) FILTER (WHERE status='FROZEN' AND expires_at < now()) AS expired_count
FROM data_snapshots
WHERE created_at > now() - interval '24 hours'
GROUP BY status;

-- 单源依赖比例（影响 Live 授权）
SELECT 100.0 * count(*) FILTER (WHERE quality_status='SINGLE_SOURCE') / nullif(count(*),0) AS single_source_pct
FROM market_ticks WHERE time > now() - interval '1 hour';
```

---

## 5. 看板与图表建议（BI）

| 看板页 | 图表 | 维度 / 下钻路径 | 说明 |
| --- | --- | --- | --- |
| Overview Dashboard | KPI 卡片（All-in Net Profit、Win Rate、Max DD、Sharpe、Budget Utilization、Data Health Score） | 账户模式（Demo/Live）→ AI 模式（Free/Hybrid）→ 策略 | 只展示有真实数据的指标；N/A 显示原因 |
| Performance | 权益曲线（折线）+ 回撤面积图（水下曲线） | 日 → 交易 → 订单 | 叠加 BUY/SELL 标记、AI 模式切换点 |
| Performance | 柱状图：每笔 net_pnl_allin；直方图：收益率分布 | 策略 / 信号来源 session | 识别少数大亏或过度拟合 |
| Backtesting | 分组柱状：Free / Hybrid / No-AI / Buy&Hold / Cash 的 5 项核心指标 | run_id → trades → 参数 | 同数据集同种子对比；标注 OOS/Walk-Forward |
| AI Cost Management | 堆叠面积图：input/output/cached/reasoning tokens 按日；折线：daily/monthly cost vs 上限 | Agent → Model → Session | 80% 预算线用参考线 |
| AI Cost Management | 柱状：Cost per Approved Signal；表格：cost_variance | 模型 / 阶段 | 找最贵且无产出的环节 |
| Data Center | 热力图：source × 指标（availability、age p95、quality、time skew） | 点击源 → 质量事件明细 | 灰色 = UNVERIFIED，不用绿色冒充已连通 |
| Data Center | 快照时间轴：FROZEN/EXPIRED/INVALID 状态 + TTL 倒计时 | snapshot_id → session → agent | 直观看到研究是否用同一快照 |
| AI Research Room | 甘特图：各 Agent 各阶段耗时 + token | session → agent → stage | 发现慢模型与讨论轮数超限 |
| AI Debate & Voting | 表格：支持/反对意见、投票、proposal_digest | 轮次 → Agent | 反对意见默认展开，不得折叠隐藏 |
| System Health | 折线：ingest lag / reconnect / DB size / disk days | source / 表 | 与告警阈值参考线叠加 |
| Risk Management | 事件时间线 + 规则命中计数 | severity → rule_code | DATA_GATE BLOCK 单列 |

**看板硬规则**
1. 每个数字必须可点击下钻到支撑记录（query_id / snapshot_id / order_id）。
2. 不允许出现「演示收益」「示例持仓」切换开关；Fake data 模式不存在。
3. 图表默认显示 UTC，可切换新加坡/吉隆坡时区并标注。

---

## 6. 告警规则（建议初值，可在 GUI 调整）

| 级别 | 触发条件 | 自动动作 |
| --- | --- | --- |
| CRITICAL | 关键数据 age >10s / 时钟偏差 >5s / `DIVERGENT` / 断线 / 无有效快照 | Data Gate = BLOCK；通知 GUI；记 `risk_events` |
| CRITICAL | 免费模式出现 `actual_cost > 0` | 立即告警 + 记 `risk_events` + 暂停该 Agent |
| CRITICAL | Live 且 Kill Switch 解除且无用户授权记录 | 强制重新锁定 |
| WARN | 预算使用率 ≥80%；数据完整率 <99%；WARN 级系统健康阈值 | GUI 提醒 + 日报摘要 |
| INFO | 快照过期导致会话 WAIT；方案变更导致旧票失效 | 记 `audit_logs`，AI 会议室显示原因 |
| 严禁自动 | 提高预算、切换 Free Live、修改风险规则、修改 Live 策略 | 仅用户可操作（MASTER_PROMPT §7、§16） |

---

## 7. 验收测试

| # | 测试 | 期望 |
| --- | --- | --- |
| M01 | 构造 3 笔交易（+10、-5、+2，手续费已扣） | Win Rate=66.67%，Profit Factor=12/5=2.4，Net Profit(交易口径)=7 |
| M02 | 权益 100 → 120 → 90 → 110 | Max DD = 25%（90 相对峰值 120） |
| M03 | 成本为 0 的 Free 模式调用 | Daily Cost=0；若非 0 触发 CRITICAL |
| M04 | 缓存命中 500 token、输入 500 token | 按不同费率分别计费，不重复计费 |
| M05 | 修改 `model_rate_cards` 增加新生效价 | 新调用用新价，旧调用成本不变 |
| M06 | 无亏损交易时 Profit Factor | 返回 `N/A`，不返回 ∞ |
| M07 | 回测样本 5 笔 | Sharpe 标注 `LOW_CONFIDENCE` |
| M08 | 数据缺失时看板 | 指标显示 `N/A` + 原因，不显示 0 或样例值 |
| M09 | Demo 与 Live 同时运行 | 两套绩效指标独立，不合并 |
| M10 | 并发 10 次预算预留 | 总预留不超上限，无超额调用 |
