"""事件驱动回测引擎。

铁律：
- 信号在 t 时刻只能看到 t 及之前的数据；成交发生在 t+1 的开盘价。
- 不使用未来函数、不重绘信号；手续费与滑点在成交时显式扣除。
- 本模块不含任何真实行情；所有 Bar 由调用方提供，测试用 fixture 必须标注 synthetic/test-only。
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable

from backend.app.backtest.validators import StressScenario

Direction = Literal["LONG", "SHORT", "FLAT"]


@dataclass(frozen=True)
class Bar:
    """单根 K 线；ts_ms 必须严格递增。"""

    ts_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True)
class Signal:
    """t 时刻产生的信号；expected_price 是当时的可见价格，用于滑点基准。"""

    ts_ms: int
    symbol: str
    direction: Direction
    expected_price: Decimal | None = None
    stop_loss: Decimal | None = None
    ai_cost: Decimal = Decimal("0")
    analysis_latency_ms: float = 0.0
    false_signal: bool = False
    signal_id: str = ""


@dataclass(frozen=True)
class Trade:
    """已平仓交易。

    entry_price / exit_price 是【未加滑点的原始市场价格】，fee 与 slippage 单独列示；
    这样 net_pnl = gross_pnl - fee - slippage 与 METRICS.md 公式一致，
    不会因成交价已含滑点而重复扣减。
    """

    symbol: str
    direction: Literal["LONG", "SHORT"]
    entry_ts_ms: int
    exit_ts_ms: int
    entry_price: Decimal
    exit_price: Decimal
    qty: Decimal
    fee: Decimal
    slippage: Decimal
    ai_cost_allocated: Decimal
    false_signal: bool = False
    initial_risk: Decimal = Decimal("0")

    @property
    def gross_pnl(self) -> Decimal:
        sign = Decimal(1) if self.direction == "LONG" else Decimal(-1)
        return (self.exit_price - self.entry_price) * self.qty * sign

    @property
    def net_pnl(self) -> Decimal:
        return self.gross_pnl - self.fee - self.slippage

    @property
    def net_pnl_allin(self) -> Decimal:
        return self.net_pnl - self.ai_cost_allocated


@dataclass(frozen=True)
class BacktestConfig:
    initial_capital: Decimal
    fee_bps: Decimal = Decimal("0")
    slippage_bps: Decimal = Decimal("0")
    position_fraction: Decimal = Decimal("0.10")
    risk_free_daily: Decimal = Decimal("0")


@dataclass
class BacktestResult:
    run_id: str
    dataset_id: str
    symbol: str
    config: BacktestConfig
    trades: tuple[Trade, ...] = ()
    equity_curve: tuple[Decimal, ...] = ()
    ai_cost_total: Decimal = Decimal("0")
    analysis_latencies_ms: tuple[float, ...] = ()
    false_signals: tuple[Signal, ...] = ()


@runtime_checkable
class SignalGenerator(Protocol):
    """策略接口：只接收截至当前 bar 的可见历史。"""

    def on_bar(self, index: int, visible_bars: Sequence[Bar]) -> Signal | None: ...


@dataclass
class _Position:
    symbol: str
    direction: Literal["LONG", "SHORT"]
    entry_ts_ms: int
    entry_price: Decimal  # 含滑点的实际成本价，用于盯市
    entry_raw: Decimal  # 未加滑点的原始价格，用于 Trade 口径
    qty: Decimal
    fee: Decimal
    slippage: Decimal
    ai_cost: Decimal
    false_signal: bool
    stop_loss: Decimal | None


def _fill_price(raw: Decimal, is_buy: bool, slippage_bps: Decimal) -> Decimal:
    shift = raw * slippage_bps / Decimal(10000)
    return raw + shift if is_buy else raw - shift


def _open_position(
    signal: Signal,
    bar: Bar,
    config: BacktestConfig,
) -> _Position:
    direction: Literal["LONG", "SHORT"] = "LONG" if signal.direction == "LONG" else "SHORT"
    is_buy = direction == "LONG"
    raw = bar.open
    fill = _fill_price(raw, is_buy, config.slippage_bps)
    qty = config.initial_capital * config.position_fraction / fill
    fee = qty * fill * config.fee_bps / Decimal(10000)
    slip_cost = abs(fill - raw) * qty
    return _Position(
        symbol=signal.symbol,
        direction=direction,
        entry_ts_ms=bar.ts_ms,
        entry_price=fill,
        entry_raw=raw,
        qty=qty,
        fee=fee,
        slippage=slip_cost,
        ai_cost=signal.ai_cost,
        false_signal=signal.false_signal,
        stop_loss=signal.stop_loss,
    )


def _close_position(
    position: _Position,
    bar: Bar,
    config: BacktestConfig,
    *,
    exit_price: Decimal | None = None,
) -> Trade:
    raw = exit_price if exit_price is not None else bar.open
    is_buy = position.direction == "SHORT"
    fill = _fill_price(raw, is_buy, config.slippage_bps)
    exit_fee = position.qty * fill * config.fee_bps / Decimal(10000)
    exit_slip = abs(fill - raw) * position.qty
    return Trade(
        symbol=position.symbol,
        direction=position.direction,
        entry_ts_ms=position.entry_ts_ms,
        exit_ts_ms=bar.ts_ms,
        entry_price=position.entry_raw,
        exit_price=raw,
        qty=position.qty,
        fee=position.fee + exit_fee,
        slippage=position.slippage + exit_slip,
        ai_cost_allocated=position.ai_cost,
        false_signal=position.false_signal,
        initial_risk=abs(position.entry_raw - position.stop_loss) * position.qty
        if position.stop_loss is not None
        else Decimal("0"),
    )


def run_historical(
    bars: Sequence[Bar],
    generator: SignalGenerator,
    config: BacktestConfig,
    *,
    run_id: str = "backtest",
    dataset_id: str = "synthetic-test-only",
    symbol: str = "SYNTHETIC/TEST",
) -> BacktestResult:
    """逐 bar 推进：先执行上一 bar 的信号，再基于当前可见数据产生新信号。"""
    if not bars:
        raise ValueError("bars 不能为空")
    timestamps = [bar.ts_ms for bar in bars]
    if any(later <= earlier for earlier, later in zip(timestamps, timestamps[1:], strict=False)):
        raise ValueError("Bar 时间戳必须严格递增")

    trades: list[Trade] = []
    equity_curve: list[Decimal] = []
    latencies: list[float] = []
    false_signals: list[Signal] = []
    ai_cost_total = Decimal("0")
    cash = config.initial_capital
    position: _Position | None = None
    pending: Signal | None = None

    for index, bar in enumerate(bars):
        # 1) t-1 的信号只能在 t 的开盘价成交
        if pending is not None:
            if position is not None:
                closed = _close_position(position, bar, config)
                trades.append(closed)
                exit_fill = _fill_price(
                    bar.open, position.direction == "SHORT", config.slippage_bps
                )
                cash += position.qty * exit_fill - (closed.fee - position.fee)
                position = None
            if pending.direction in ("LONG", "SHORT"):
                position = _open_position(pending, bar, config)
                cash -= position.qty * position.entry_price + position.fee
            pending = None

        # 2) 当前 bar 只看得到 <= t 的数据
        visible = tuple(bars[: index + 1])
        signal = generator.on_bar(index, visible)
        if signal is not None:
            if signal.ts_ms != bar.ts_ms:
                raise ValueError("Signal.ts_ms 必须等于产生它的 Bar.ts_ms")
            if signal.analysis_latency_ms:
                latencies.append(signal.analysis_latency_ms)
            ai_cost_total += signal.ai_cost
            if signal.false_signal:
                false_signals.append(signal)
            pending = signal

        unrealized = Decimal("0")
        if position is not None:
            sign = Decimal(1) if position.direction == "LONG" else Decimal(-1)
            unrealized = (bar.close - position.entry_price) * position.qty * sign
        equity_curve.append(cash + unrealized)

    # 收盘后强制平掉最后持仓，成交价用最后一根 close（非未来数据）
    if position is not None:
        final_bar = bars[-1]
        trade = _close_position(position, final_bar, config, exit_price=final_bar.close)
        trades.append(trade)
        exit_fill = _fill_price(
            final_bar.close, position.direction == "SHORT", config.slippage_bps
        )
        cash += position.qty * exit_fill - (trade.fee - position.fee)
        equity_curve[-1] = cash

    return BacktestResult(
        run_id=run_id,
        dataset_id=dataset_id,
        symbol=symbol,
        config=config,
        trades=tuple(trades),
        equity_curve=tuple(equity_curve),
        ai_cost_total=ai_cost_total,
        analysis_latencies_ms=tuple(latencies),
        false_signals=tuple(false_signals),
    )


def run_walk_forward(
    bars: Sequence[Bar],
    generator_factory: Callable[[Sequence[int]], SignalGenerator],
    config: BacktestConfig,
    splits: Sequence[Any],
    *,
    dataset_id: str = "synthetic-test-only",
) -> tuple[BacktestResult, ...]:
    """每个 fold 用训练段构造策略，只在测试段上评估。"""
    results: list[BacktestResult] = []
    for fold, split in enumerate(splits):
        generator = generator_factory(split.train_indices)
        segment = [bars[index] for index in split.test_indices]
        results.append(
            run_historical(
                segment,
                generator,
                config,
                run_id=f"walk-forward-{fold}",
                dataset_id=f"{dataset_id}-fold-{fold}",
                symbol="SYNTHETIC/TEST",
            )
        )
    return tuple(results)


def run_oos(
    bars: Sequence[Bar],
    generator: SignalGenerator,
    config: BacktestConfig,
    oos_indices: Sequence[int],
    *,
    dataset_id: str = "synthetic-test-only",
) -> BacktestResult:
    """只在样本外区间运行；调用方须先用 validators.check_oos_isolation 校验。"""
    segment = [bars[index] for index in oos_indices]
    return run_historical(
        segment, generator, config, run_id="oos", dataset_id=dataset_id, symbol="SYNTHETIC/TEST"
    )


def run_monte_carlo(
    bars: Sequence[Bar],
    generator_factory: Callable[[int], SignalGenerator],
    config: BacktestConfig,
    seeds: Sequence[int],
    *,
    dataset_id: str = "synthetic-test-only",
) -> tuple[BacktestResult, ...]:
    """相同 seed 必得相同结果；随机性只来自调用方给的种子。"""
    return tuple(
        run_historical(
            bars,
            generator_factory(seed),
            config,
            run_id=f"mc-{seed}",
            dataset_id=dataset_id,
            symbol="SYNTHETIC/TEST",
        )
        for seed in seeds
    )


def apply_stress(bars: Sequence[Bar], scenario: StressScenario) -> tuple[Bar, ...]:
    """施加价格冲击与波动放大，生成新的合成序列；不修改原始数据。"""
    shocked: list[Bar] = []
    for index, bar in enumerate(bars):
        wave = Decimal(1) + scenario.volatility_multiplier * (
            Decimal(index % 7 - 3) / Decimal(100)
        )
        factor = wave + scenario.price_shock_pct
        shocked.append(
            replace(
                bar,
                open=bar.open * factor,
                high=bar.high * factor,
                low=bar.low * factor,
                close=bar.close * factor,
            )
        )
    return tuple(shocked)


def run_stress(
    bars: Sequence[Bar],
    generator: SignalGenerator,
    config: BacktestConfig,
    scenario: StressScenario,
    *,
    dataset_id: str = "synthetic-test-only",
) -> BacktestResult:
    stressed_config = replace(
        config,
        fee_bps=config.fee_bps * scenario.fee_multiplier,
        slippage_bps=config.slippage_bps * scenario.slippage_multiplier,
    )
    return run_historical(
        apply_stress(bars, scenario),
        generator,
        stressed_config,
        run_id=f"stress-{scenario.name}",
        dataset_id=f"{dataset_id}-stress-{scenario.name}",
        symbol="SYNTHETIC/TEST",
    )
