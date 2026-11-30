"""回测有效性校验：切分、隔离、随机种子与压力场景参数。

检测到前视偏差直接抛错，不返回带偏差的结果。
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from backend.app.backtest.engine import Bar, SignalGenerator


class LookAheadError(ValueError):
    """信号依赖了 t 时刻之后的数据。"""


@dataclass(frozen=True)
class Split:
    fold: int
    train_indices: tuple[int, ...]
    test_indices: tuple[int, ...]


def split_walk_forward(
    n_bars: int,
    n_splits: int = 5,
    train_ratio: Decimal = Decimal("0.6"),
    purge_bars: int = 1,
    embargo_bars: int = 1,
) -> tuple[Split, ...]:
    """滚动切分：训练段与测试段之间强制留出 purge + embargo 间隔。"""
    if n_bars <= 0 or n_splits < 1:
        raise ValueError("n_bars 与 n_splits 必须为正整数")
    if not Decimal("0") < train_ratio < Decimal("1"):
        raise ValueError("train_ratio 必须在 (0,1) 之间")
    if purge_bars < 0 or embargo_bars < 0:
        raise ValueError("purge_bars / embargo_bars 不能为负")

    start = int(n_bars * train_ratio)
    test_size = (n_bars - start) // n_splits
    if test_size < 1:
        raise ValueError("样本太少，无法切分出非空的测试段")

    splits: list[Split] = []
    for fold in range(n_splits):
        test_start = start + fold * test_size
        test_end = n_bars if fold == n_splits - 1 else test_start + test_size
        train_end = max(0, test_start - purge_bars - embargo_bars)
        if train_end == 0:
            raise ValueError("purge + embargo 过大，训练段为空")
        splits.append(
            Split(
                fold=fold,
                train_indices=tuple(range(0, train_end)),
                test_indices=tuple(range(test_start, test_end)),
            )
        )
    for split in splits:
        check_oos_isolation(split.train_indices, split.test_indices)
    return tuple(splits)


def check_oos_isolation(train_indices: Sequence[int], test_indices: Sequence[int]) -> None:
    """训练段与样本外段不允许重叠，否则视为 Data Leakage。"""
    overlap = set(train_indices) & set(test_indices)
    if overlap:
        raise LookAheadError(f"训练段与样本外段重叠：{sorted(overlap)[:10]}")


class _StrictView(Sequence):
    """只允许访问 [0, index] 的视图；任何越过当前 bar 的读取立即抛错。"""

    def __init__(self, bars: Sequence["Bar"], index: int) -> None:
        self._bars = bars
        self._index = index

    def __len__(self) -> int:
        return self._index + 1

    def __getitem__(self, key: object) -> object:
        if isinstance(key, slice):
            return tuple(self._bars[: self._index + 1])[key]
        if not isinstance(key, int):
            raise TypeError("Bar 索引必须是整数")
        resolved = key if key >= 0 else self._index + 1 + key
        if resolved < 0 or resolved > self._index:
            raise LookAheadError(f"index={self._index} 的信号试图读取未来 bar")
        return self._bars[resolved]


def assert_no_lookahead(
    bars: Sequence["Bar"],
    generator: "SignalGenerator",
) -> None:
    """在每个 t 用受保护视图调用策略；读到 t 之后的数据即判前视偏差。

    这样不会误伤 `visible_bars[-1]` 这类合法用法（负索引按当前长度解析）。
    """
    for index, bar in enumerate(bars):
        generator.on_bar(index, _StrictView(bars, index))


def monte_carlo_seeds(base_seed: int, n_runs: int) -> tuple[int, ...]:
    """从 base_seed 派生可复现且互不相同的种子。"""
    if n_runs < 1:
        raise ValueError("n_runs 必须为正整数")
    rng = random.Random(base_seed)
    seeds: set[int] = set()
    while len(seeds) < n_runs:
        seeds.add(rng.randrange(1, 2**31))
    return tuple(sorted(seeds))


@dataclass(frozen=True)
class StressScenario:
    """压力测试场景参数；所有倍率必须为正，价格冲击在 (-1,1)。"""

    name: str
    fee_multiplier: Decimal = Decimal("1")
    slippage_multiplier: Decimal = Decimal("1")
    price_shock_pct: Decimal = Decimal("0")
    volatility_multiplier: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        validate_stress_scenario(self)


def validate_stress_scenario(scenario: StressScenario) -> None:
    if not scenario.name.strip():
        raise ValueError("压力场景名称不能为空")
    for field_name in ("fee_multiplier", "slippage_multiplier", "volatility_multiplier"):
        value = getattr(scenario, field_name)
        if value <= 0:
            raise ValueError(f"{field_name} 必须大于 0")
    if not Decimal("-1") < scenario.price_shock_pct < Decimal("1"):
        raise ValueError("price_shock_pct 必须落在 (-1, 1) 区间")


def validate_signal_timestamp(signal: Any, bar_ts_ms: int) -> None:
    """信号时间必须与其可见的最后一根 bar 对齐。"""
    if signal is not None and signal.ts_ms != bar_ts_ms:
        raise LookAheadError("信号时间戳与当前 bar 不一致")
