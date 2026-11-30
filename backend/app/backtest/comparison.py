"""Free AI / Hybrid AI / 无 AI 量化 / Buy & Hold / Cash 五基准对比。

本模块不产生任何结果数值：只把调用方提供的回测结果按同一口径计算并排成表。
Buy & Hold 与 Cash 也是由输入 K 线计算得出，不是硬编码样例收益。
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from backend.app.backtest.engine import (
    BacktestConfig,
    BacktestResult,
    Bar,
    Signal,
    run_historical,
)
from backend.app.backtest.metrics import MetricsReport, compute_metrics

BENCHMARK_NAMES = ("FREE_AI", "HYBRID_AI", "NO_AI", "BUY_AND_HOLD", "CASH")


@dataclass(frozen=True)
class ComparisonRow:
    name: str
    run_id: str
    metrics: MetricsReport

    @property
    def allin_net_profit(self) -> float | None:
        """展示层辅助：Decimal 不提前舍入，这里只在取值时转 float。"""
        value = self.metrics.net_profit_allin
        return None if value is None else float(value)


@dataclass(frozen=True)
class ComparisonTable:
    dataset_id: str
    rows: tuple[ComparisonRow, ...]
    notes: tuple[str, ...] = ()


class _BuyAndHold:
    def __init__(self, symbol: str) -> None:
        self.symbol = symbol

    def on_bar(self, index: int, visible_bars: Sequence[Bar]) -> Signal | None:
        if index != 0:
            return None
        return Signal(ts_ms=visible_bars[-1].ts_ms, symbol=self.symbol, direction="LONG")


class _Cash:
    def __init__(self, symbol: str) -> None:
        self.symbol = symbol

    def on_bar(self, index: int, visible_bars: Sequence[Bar]) -> Signal | None:
        return None


def buy_and_hold(
    bars: Sequence[Bar],
    config: BacktestConfig,
    *,
    dataset_id: str,
    symbol: str = "SYNTHETIC/TEST",
) -> BacktestResult:
    """第一根开盘买入，最后一根收盘平仓；由引擎按同样成本口径计算。"""
    return run_historical(
        bars,
        _BuyAndHold(symbol),
        config,
        run_id="buy-and-hold",
        dataset_id=dataset_id,
        symbol=symbol,
    )


def cash_benchmark(
    bars: Sequence[Bar],
    config: BacktestConfig,
    *,
    dataset_id: str,
    symbol: str = "SYNTHETIC/TEST",
) -> BacktestResult:
    """全程空仓：净收益恒为 0，但这是计算结果而非样例数据。"""
    return run_historical(
        bars,
        _Cash(symbol),
        config,
        run_id="cash",
        dataset_id=dataset_id,
        symbol=symbol,
    )


def compare(
    results: Mapping[str, BacktestResult],
    *,
    require_all_five: bool = False,
) -> ComparisonTable:
    """按同一数据集与同一成本配置汇总对比；不一致直接拒绝，避免假公平比较。"""
    if not results:
        raise ValueError("至少需要一个基准结果")

    unknown = set(results) - set(BENCHMARK_NAMES)
    if unknown:
        raise ValueError(f"未知基准名称：{sorted(unknown)}")
    if require_all_five and set(results) != set(BENCHMARK_NAMES):
        raise ValueError("require_all_five=true 时必须提供全部五种基准")

    dataset_ids = {result.dataset_id for result in results.values()}
    if len(dataset_ids) != 1:
        raise ValueError(f"基准必须使用同一数据集，实际得到：{sorted(dataset_ids)}")
    configs = {
        (result.config.initial_capital, result.config.fee_bps, result.config.slippage_bps)
        for result in results.values()
    }
    if len(configs) != 1:
        raise ValueError("基准必须使用相同初始资金与手续费/滑点配置")
    dataset_id = next(iter(dataset_ids))

    rows: list[ComparisonRow] = []
    for name in BENCHMARK_NAMES:
        result = results.get(name)
        if result is None:
            continue
        rows.append(
            ComparisonRow(
                name=name,
                run_id=result.run_id,
                metrics=compute_metrics(
                    result.trades,
                    result.equity_curve,
                    result.config.initial_capital,
                    latencies=result.analysis_latencies_ms,
                    total_days=len(result.equity_curve),
                    risk_free_daily=result.config.risk_free_daily,
                ),
            )
        )

    return ComparisonTable(
        dataset_id=dataset_id,
        rows=tuple(rows),
        notes=(
            "同数据集、同资金、同成本配置；Free/Hybrid 须使用相同策略与种子",
            "样本不足 30 笔或 30 天时 Sharpe / Max DD 标记 LOW_CONFIDENCE",
        ),
    )
