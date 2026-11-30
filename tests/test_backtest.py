"""回测框架真实单测。

【重要】本文件所有价格序列都是 synthetic / test-only 合成数据，
仅用于验证时间边界与公式，绝不是真实行情，也不代表任何策略表现。
"""

from collections.abc import Sequence
from decimal import Decimal

import pytest

from backend.app.backtest.comparison import (
    BENCHMARK_NAMES,
    buy_and_hold,
    cash_benchmark,
    compare,
)
from backend.app.backtest.engine import (
    BacktestConfig,
    Bar,
    Signal,
    Trade,
    run_historical,
    run_monte_carlo,
    run_stress,
)
from backend.app.backtest.metrics import (
    compute_metrics,
    max_drawdown_pct,
    net_profit_trading,
    profit_factor,
    win_rate_pct,
)
from backend.app.backtest.validators import (
    LookAheadError,
    StressScenario,
    assert_no_lookahead,
    check_oos_isolation,
    monte_carlo_seeds,
    split_walk_forward,
)

SYMBOL = "SYNTHETIC/TEST"
DATASET = "SYNTHETIC-TEST-ONLY/dataset-1"


def _bars(count: int = 40) -> tuple[Bar, ...]:
    """合成时间序列（test-only）：每日一根，收盘价线性递增。"""
    return tuple(
        Bar(
            ts_ms=index * 86_400_000,
            open=Decimal(100 + index),
            high=Decimal(101 + index),
            low=Decimal(99 + index),
            close=Decimal(100 + index),
            volume=Decimal(1000),
        )
        for index in range(count)
    )


class _EnterOnce:
    """只在第一根发 LONG，其他 bar 不发信号。"""

    def on_bar(self, index: int, visible_bars: Sequence[Bar]) -> Signal | None:
        if index != 0:
            return None
        return Signal(ts_ms=visible_bars[-1].ts_ms, symbol=SYMBOL, direction="LONG")


class _Seeded:
    """按种子决定入场位置，保证 Monte Carlo 可复现。"""

    def __init__(self, entry_index: int) -> None:
        self.entry_index = entry_index

    def on_bar(self, index: int, visible_bars: Sequence[Bar]) -> Signal | None:
        if index != self.entry_index:
            return None
        return Signal(ts_ms=visible_bars[-1].ts_ms, symbol=SYMBOL, direction="LONG")


class _FuturePeeking:
    """故意违规：读取 visible_bars[index+1]，用于验证前视检测。"""

    def on_bar(self, index: int, visible_bars: Sequence[Bar]) -> Signal | None:
        future = visible_bars[index + 1]
        return Signal(
            ts_ms=visible_bars[index].ts_ms,
            symbol=SYMBOL,
            direction="LONG",
            expected_price=future.close,
        )


def _config() -> BacktestConfig:
    return BacktestConfig(initial_capital=Decimal("10000"), position_fraction=Decimal("0.5"))


def test_signal_executes_at_next_bar_open_not_same_bar() -> None:
    bars = _bars()
    result = run_historical(bars, _EnterOnce(), _config(), dataset_id=DATASET, symbol=SYMBOL)

    assert len(result.trades) == 1
    assert result.trades[0].entry_ts_ms == bars[1].ts_ms
    assert result.trades[0].entry_ts_ms != bars[0].ts_ms


def test_lookahead_generator_is_rejected() -> None:
    bars = _bars()
    with pytest.raises(LookAheadError):
        assert_no_lookahead(bars, _FuturePeeking())

    assert_no_lookahead(bars, _EnterOnce())


def test_walk_forward_and_oos_do_not_overlap() -> None:
    splits = split_walk_forward(
        40, n_splits=3, train_ratio=Decimal("0.5"), purge_bars=1, embargo_bars=1
    )

    assert len(splits) == 3
    for split in splits:
        check_oos_isolation(split.train_indices, split.test_indices)
        assert min(split.test_indices) - max(split.train_indices) > 1

    with pytest.raises(LookAheadError):
        check_oos_isolation([1, 2, 3], [3, 4])


def test_fees_and_slippage_are_deducted() -> None:
    bars = _bars()
    config = BacktestConfig(
        initial_capital=Decimal("10000"),
        fee_bps=Decimal(10),
        slippage_bps=Decimal(5),
        position_fraction=Decimal("0.5"),
    )
    result = run_historical(bars, _EnterOnce(), config, dataset_id=DATASET, symbol=SYMBOL)
    trade = result.trades[0]

    assert trade.fee > 0
    assert trade.slippage > 0
    assert trade.net_pnl == trade.gross_pnl - trade.fee - trade.slippage
    assert trade.net_pnl_allin == trade.net_pnl - trade.ai_cost_allocated
    # 现金记账与交易口径必须一致：滑点/手续费不得重复扣减
    # 按 METRICS.md 的 numeric(20,8) 精度比较，避免 Decimal 运算末位舍入差异
    delta = (result.equity_curve[-1] - config.initial_capital) - trade.net_pnl_allin
    assert abs(delta) < Decimal("0.00000001")


def _mnf_trades() -> tuple[Trade, ...]:
    """M01 fixture：三笔已扣费交易 +10 / -5 / +2（test-only）。"""
    outcomes = (Decimal(10), Decimal(-5), Decimal(2))
    return tuple(
        Trade(
            symbol=SYMBOL,
            direction="LONG",
            entry_ts_ms=index,
            exit_ts_ms=index + 1,
            entry_price=Decimal(100),
            exit_price=Decimal(100) + outcome,
            qty=Decimal(1),
            fee=Decimal(0),
            slippage=Decimal(0),
            ai_cost_allocated=Decimal(0),
        )
        for index, outcome in enumerate(outcomes)
    )


def test_metric_formulas_match_metrics_dictionary() -> None:
    trades = _mnf_trades()

    assert net_profit_trading(trades) == Decimal(7)
    assert win_rate_pct(trades).quantize(Decimal("0.01")) == Decimal("66.67")
    assert profit_factor(trades) == Decimal(12) / Decimal(5)
    assert max_drawdown_pct([Decimal(100), Decimal(120), Decimal(90), Decimal(110)]) == Decimal(25)


def test_no_loss_trades_profit_factor_is_na() -> None:
    one_win = _mnf_trades()[:1]
    assert profit_factor(one_win) is None


def test_missing_data_reports_na_not_zero() -> None:
    report = compute_metrics([], [], Decimal("10000"), total_days=0)

    assert report.net_profit_allin is None
    assert report.sharpe is None
    assert report.win_rate_pct is None
    assert "trades" in report.notes
    assert report.low_confidence is True


def test_low_confidence_when_sample_below_threshold() -> None:
    report = compute_metrics(_mnf_trades(), [Decimal(100)] * 5, Decimal("10000"), total_days=5)
    assert report.low_confidence is True
    assert "LOW_CONFIDENCE" in report.notes


def test_monte_carlo_seeds_are_reproducible() -> None:
    first = monte_carlo_seeds(42, 5)
    assert first == monte_carlo_seeds(42, 5)
    assert len(set(first)) == 5
    assert monte_carlo_seeds(43, 5) != first

    bars = _bars()

    def factory(seed: int) -> _Seeded:
        return _Seeded(seed % len(bars))

    run_a = run_monte_carlo(bars, factory, _config(), first)
    run_b = run_monte_carlo(bars, factory, _config(), first)
    assert [result.trades for result in run_a] == [result.trades for result in run_b]


def test_five_benchmarks_are_calculated_not_hardcoded() -> None:
    bars = _bars()
    config = _config()
    results = {
        "FREE_AI": run_historical(bars, _EnterOnce(), config, dataset_id=DATASET, symbol=SYMBOL),
        "HYBRID_AI": run_historical(bars, _EnterOnce(), config, dataset_id=DATASET, symbol=SYMBOL),
        "NO_AI": run_historical(bars, _EnterOnce(), config, dataset_id=DATASET, symbol=SYMBOL),
        "BUY_AND_HOLD": buy_and_hold(bars, config, dataset_id=DATASET, symbol=SYMBOL),
        "CASH": cash_benchmark(bars, config, dataset_id=DATASET, symbol=SYMBOL),
    }

    table = compare(results, require_all_five=True)

    assert [row.name for row in table.rows] == list(BENCHMARK_NAMES)
    assert table.dataset_id == DATASET
    assert all(row.metrics.net_profit_trading is not None for row in table.rows[:4])
    # Cash 全程无已平仓交易，按指标字典口径返回 N/A 而不是伪造的 0
    assert table.rows[-1].metrics.net_profit_trading is None

    mixed = dict(results)
    mixed["CASH"] = cash_benchmark(bars, config, dataset_id="OTHER-DATASET", symbol=SYMBOL)
    with pytest.raises(ValueError, match="同一数据集"):
        compare(mixed)


def test_stress_scenario_validates_and_changes_costs() -> None:
    bars = _bars()
    base_config = BacktestConfig(
        initial_capital=Decimal("10000"),
        fee_bps=Decimal(5),
        slippage_bps=Decimal(5),
        position_fraction=Decimal("0.5"),
    )
    scenario = StressScenario(
        name="fee-doubled",
        fee_multiplier=Decimal(2),
        slippage_multiplier=Decimal(2),
        price_shock_pct=Decimal("-0.1"),
        volatility_multiplier=Decimal("1.5"),
    )
    base = run_historical(bars, _EnterOnce(), base_config, dataset_id=DATASET, symbol=SYMBOL)
    stressed = run_stress(bars, _EnterOnce(), base_config, scenario, dataset_id=DATASET)

    assert stressed.trades[0].fee > base.trades[0].fee
    with pytest.raises(ValueError):
        StressScenario("bad", fee_multiplier=Decimal(0))
    with pytest.raises(ValueError):
        StressScenario("bad", price_shock_pct=Decimal("1.5"))
