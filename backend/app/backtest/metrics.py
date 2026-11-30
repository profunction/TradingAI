"""绩效指标计算，严格按 docs/METRICS.md 口径。

- 全部由传入的交易与权益曲线计算，不硬编码任何结果。
- 不可计算时返回 None（上层显示 N/A + 原因），禁止用 0 冒充实际结果。
- 样本 < 30 笔或运行 < 30 天时标记 LOW_CONFIDENCE。
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from backend.app.backtest.engine import Trade

MIN_SAMPLE = 30
PERIODS_PER_YEAR = Decimal(365)


def net_profit_trading(trades: Sequence[Trade]) -> Decimal:
    """交易口径：已扣手续费与滑点，未扣 AI 成本。"""
    return sum((trade.net_pnl for trade in trades), Decimal("0"))


def net_profit_allin(trades: Sequence[Trade]) -> Decimal:
    """All-in：再扣 AI 成本。"""
    return sum((trade.net_pnl_allin for trade in trades), Decimal("0"))


def win_rate_pct(trades: Sequence[Trade]) -> Decimal | None:
    if not trades:
        return None
    wins = sum(1 for trade in trades if trade.net_pnl > 0)
    return Decimal(wins) / Decimal(len(trades)) * Decimal(100)


def max_drawdown_pct(equity_curve: Sequence[Decimal]) -> Decimal | None:
    """min_t(E_t / max_{s<=t} E_s - 1) 的绝对值，百分数。"""
    if not equity_curve:
        return None
    peak = equity_curve[0]
    worst = Decimal("0")
    for equity in equity_curve:
        if equity > peak:
            peak = equity
        if peak <= 0:
            return None
        drawdown = equity / peak - Decimal(1)
        if drawdown < worst:
            worst = drawdown
    return abs(worst) * Decimal(100)


def sharpe_ratio(
    equity_curve: Sequence[Decimal],
    risk_free_daily: Decimal = Decimal("0"),
) -> Decimal | None:
    """(mean(r_d) - rf_d) / stdev_sample(r_d) * sqrt(365)；stdev=0 返回 None。"""
    if len(equity_curve) < 3:
        return None
    returns: list[Decimal] = []
    for previous, current in zip(equity_curve, equity_curve[1:], strict=False):
        if previous == 0:
            return None
        returns.append((current - previous) / previous)
    count = len(returns)
    mean = sum(returns, Decimal("0")) / Decimal(count)
    variance = sum((item - mean) ** 2 for item in returns) / Decimal(count - 1)
    if variance <= 0:
        return None
    standard_deviation = variance.sqrt()
    if standard_deviation == 0:
        return None
    return (mean - risk_free_daily) / standard_deviation * PERIODS_PER_YEAR.sqrt()


def profit_factor(trades: Sequence[Trade], *, allin: bool = False) -> Decimal | None:
    """Σ gains / |Σ losses|；无亏损或空样本返回 None（N/A，不是无穷大）。"""
    values = [trade.net_pnl_allin if allin else trade.net_pnl for trade in trades]
    gains = sum((value for value in values if value > 0), Decimal("0"))
    losses = sum((value for value in values if value < 0), Decimal("0"))
    if losses == 0:
        return None
    return gains / abs(losses)


def total_fees(trades: Sequence[Trade]) -> Decimal:
    return sum((trade.fee for trade in trades), Decimal("0"))


def total_slippage(trades: Sequence[Trade]) -> Decimal:
    return sum((trade.slippage for trade in trades), Decimal("0"))


def ai_api_cost(trades: Sequence[Trade]) -> Decimal:
    return sum((trade.ai_cost_allocated for trade in trades), Decimal("0"))


def false_signal_rate(trades: Sequence[Trade]) -> Decimal | None:
    if not trades:
        return None
    count = sum(1 for trade in trades if trade.false_signal)
    return Decimal(count) / Decimal(len(trades)) * Decimal(100)


def _percentile(values: Sequence[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def latency_percentiles(latencies: Sequence[float]) -> tuple[float | None, float | None]:
    return _percentile(latencies, 0.50), _percentile(latencies, 0.95)


def average_win(trades: Sequence[Trade]) -> Decimal | None:
    wins = [trade.net_pnl for trade in trades if trade.net_pnl > 0]
    if not wins:
        return None
    return sum(wins, Decimal("0")) / Decimal(len(wins))


def average_loss(trades: Sequence[Trade]) -> Decimal | None:
    losses = [trade.net_pnl for trade in trades if trade.net_pnl < 0]
    if not losses:
        return None
    return sum(losses, Decimal("0")) / Decimal(len(losses))


def expectancy(trades: Sequence[Trade]) -> Decimal | None:
    rate = win_rate_pct(trades)
    win = average_win(trades)
    loss = average_loss(trades)
    if rate is None or win is None or loss is None:
        return None
    fraction = rate / Decimal(100)
    return fraction * win - (Decimal(1) - fraction) * abs(loss)


def realized_rr(trades: Sequence[Trade]) -> Decimal | None:
    """mean(实际盈利 / 初始风险金额)；无风险金额记录的样本不参与。"""
    samples = [
        trade.net_pnl / trade.initial_risk
        for trade in trades
        if trade.initial_risk > 0 and trade.net_pnl > 0
    ]
    if not samples:
        return None
    return sum(samples, Decimal("0")) / Decimal(len(samples))


def net_profit_per_ai_dollar(trades: Sequence[Trade]) -> Decimal | None:
    cost = ai_api_cost(trades)
    if cost == 0:
        return None
    return net_profit_allin(trades) / cost


@dataclass(frozen=True)
class MetricsReport:
    """全部指标 + 缺失原因 + 低置信度标记。None 表示 N/A。"""

    net_profit_trading: Decimal | None
    net_profit_allin: Decimal | None
    return_pct: Decimal | None
    win_rate_pct: Decimal | None
    max_drawdown_pct: Decimal | None
    sharpe: Decimal | None
    profit_factor: Decimal | None
    profit_factor_allin: Decimal | None
    fees: Decimal
    slippage: Decimal
    ai_api_cost: Decimal
    analysis_latency_p50_ms: float | None
    analysis_latency_p95_ms: float | None
    false_signal_rate_pct: Decimal | None
    expectancy: Decimal | None
    realized_rr: Decimal | None
    net_profit_per_ai_dollar: Decimal | None
    low_confidence: bool
    notes: dict[str, str] = field(default_factory=dict)


def compute_metrics(
    trades: Sequence[Trade],
    equity_curve: Sequence[Decimal],
    initial_capital: Decimal,
    *,
    latencies: Sequence[float] = (),
    total_days: int = 0,
    risk_free_daily: Decimal = Decimal("0"),
) -> MetricsReport:
    """汇总所有指标；无样本时给出 N/A 与原因，不返回伪造的 0。"""
    notes: dict[str, str] = {}
    if not trades:
        notes["trades"] = "无已平仓交易，收益类指标为 N/A"
    if not equity_curve:
        notes["equity"] = "无权益曲线，回撤与 Sharpe 为 N/A"

    p50, p95 = latency_percentiles(latencies)
    low_confidence = len(trades) < MIN_SAMPLE or total_days < MIN_SAMPLE
    if low_confidence:
        notes["LOW_CONFIDENCE"] = (
            f"样本 {len(trades)} 笔 / {total_days} 天，低于 {MIN_SAMPLE} 门槛"
        )

    return_pct: Decimal | None = None
    if equity_curve and initial_capital != 0:
        return_pct = (equity_curve[-1] - initial_capital) / initial_capital * Decimal(100)

    pf = profit_factor(trades)
    if pf is None:
        notes["profit_factor"] = "无亏损交易或空样本，按口径返回 N/A"
    sharpe = sharpe_ratio(equity_curve, risk_free_daily)
    if sharpe is None:
        notes["sharpe"] = "样本不足或标准差为 0，按口径返回 N/A"

    return MetricsReport(
        net_profit_trading=net_profit_trading(trades) if trades else None,
        net_profit_allin=net_profit_allin(trades) if trades else None,
        return_pct=return_pct,
        win_rate_pct=win_rate_pct(trades),
        max_drawdown_pct=max_drawdown_pct(equity_curve),
        sharpe=sharpe,
        profit_factor=pf,
        profit_factor_allin=profit_factor(trades, allin=True),
        fees=total_fees(trades),
        slippage=total_slippage(trades),
        ai_api_cost=ai_api_cost(trades),
        analysis_latency_p50_ms=p50,
        analysis_latency_p95_ms=p95,
        false_signal_rate_pct=false_signal_rate(trades),
        expectancy=expectancy(trades),
        realized_rr=realized_rr(trades),
        net_profit_per_ai_dollar=net_profit_per_ai_dollar(trades),
        low_confidence=low_confidence,
        notes=notes,
    )
