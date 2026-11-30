"""策略统一接入契约（Strategy Adapter）。

设计依据：docs/ARCHITECTURE.md §8.2。
安全约定：
- 所有策略实例初始化后必须处于「下单已禁用」状态；下单权只在中央 OMS。
- 输入是 Central Data Engine 的不可变 snapshot_id，不读取任何本地样例行情。
- 本模块只依赖标准库，云端无第三方依赖也能做接口测试。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any


class MarketState(str, Enum):
    """市场状态分类（MASTER_PROMPT §9）。"""

    TRENDING = "Trending"
    SIDEWAYS = "Sideways"
    HIGH_VOLATILITY = "High Volatility"
    LOW_LIQUIDITY = "Low Liquidity"
    ARBITRAGE = "Arbitrage Opportunity"
    NO_TRADE = "No Trade"


class SignalDirection(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


@dataclass(frozen=True)
class MarketFeatures:
    """市场状态分类的量化输入。

    所有字段必须由已验证的快照计算得出；没有数据时调用方应直接返回 NO_TRADE，
    禁止用默认值伪造行情。
    """

    snapshot_id: str
    atr_pct: Decimal = Decimal("0")          # ATR / price，百分比
    trend_score: Decimal = Decimal("0")      # 趋势强度，0-100
    spread_bps: Decimal = Decimal("0")       # 买卖价差，基点
    depth_usd: Decimal = Decimal("0")        # 订单簿可见深度
    arbi_net_bps: Decimal = Decimal("0")     # 扣除费用/滑点后的套利净收益，基点


@dataclass(frozen=True)
class MarketStateThresholds:
    """状态分类阈值，配置化，不硬编码在业务判断里。"""

    high_volatility_atr_pct: Decimal = Decimal("3.0")
    strong_trend_score: Decimal = Decimal("60")
    sideways_trend_score: Decimal = Decimal("25")
    low_liquidity_depth_usd: Decimal = Decimal("5000")
    max_spread_bps: Decimal = Decimal("25")
    arbi_min_net_bps: Decimal = Decimal("5")


def classify_market_state(
    features: MarketFeatures,
    thresholds: MarketStateThresholds | None = None,
) -> MarketState:
    """按确定性规则分类市场状态。

    优先级：套利 > 低流动性/高波动 > 趋势 > 震荡 > No Trade。
    价格数据缺失（depth=0 且 spread=0）时返回 NO_TRADE，绝不猜测。
    """
    cfg = thresholds or MarketStateThresholds()
    if not features.snapshot_id:
        return MarketState.NO_TRADE
    if features.depth_usd <= Decimal("0") and features.spread_bps <= Decimal("0"):
        return MarketState.NO_TRADE
    if features.arbi_net_bps >= cfg.arbi_min_net_bps:
        return MarketState.ARBITRAGE
    if features.depth_usd < cfg.low_liquidity_depth_usd or features.spread_bps > cfg.max_spread_bps:
        return MarketState.LOW_LIQUIDITY
    if features.atr_pct >= cfg.high_volatility_atr_pct:
        return MarketState.HIGH_VOLATILITY
    if features.trend_score >= cfg.strong_trend_score:
        return MarketState.TRENDING
    if features.trend_score <= cfg.sideways_trend_score:
        return MarketState.SIDEWAYS
    return MarketState.NO_TRADE


@dataclass(frozen=True)
class Signal:
    """策略输出的交易信号。

    expected_net_return 必须已经扣除手续费、滑点及其他成本；
    expires_at 过期后任何交易方案自动失效，审批版本随之作废。
    """

    snapshot_id: str
    symbol: str
    exchange: str
    direction: SignalDirection
    entry_zone: tuple[Decimal, Decimal]
    stop_loss: Decimal
    take_profit: Decimal
    expected_net_return: Decimal
    data_timestamp: datetime
    expires_at: datetime
    strategy_id: str
    market_state: MarketState = MarketState.NO_TRADE
    reason: str = ""

    def is_expired(self, now: datetime | None = None) -> bool:
        """判断方案是否过期；无过期时间的信号一律视为不可执行。"""
        if self.expires_at.tzinfo is None:
            return True
        current = now or datetime.now(timezone.utc)
        return current >= self.expires_at

    @staticmethod
    def hold(
        snapshot_id: str, symbol: str, exchange: str, strategy_id: str, reason: str
    ) -> "Signal":
        """无信号时的空操作结果，不携带任何虚构收益。"""
        now = datetime.now(timezone.utc)
        return Signal(
            snapshot_id=snapshot_id,
            symbol=symbol,
            exchange=exchange,
            direction=SignalDirection.HOLD,
            entry_zone=(Decimal("0"), Decimal("0")),
            stop_loss=Decimal("0"),
            take_profit=Decimal("0"),
            expected_net_return=Decimal("0"),
            data_timestamp=now,
            expires_at=now,
            strategy_id=strategy_id,
            market_state=MarketState.NO_TRADE,
            reason=reason,
        )


@dataclass
class CostModel:
    """净收益计算模型：所有成本以基点(bps)表示，统一用 Decimal 避免浮点误差。"""

    fee_bps: Decimal = Decimal("10")
    slippage_bps: Decimal = Decimal("5")

    def net_return(self, gross_return_bps: Decimal) -> Decimal:
        """返回净收益率（小数，不是百分比），已扣手续费与滑点。"""
        if gross_return_bps <= Decimal("0"):
            return Decimal("0")
        return (gross_return_bps - self.fee_bps - self.slippage_bps) / Decimal("10000")


class StrategyAdapter(ABC):
    """所有策略（自研或外部桥接）必须实现的统一接口。"""

    def __init__(self, strategy_id: str, live_allowed: bool = True) -> None:
        self.strategy_id = strategy_id
        self.live_allowed = live_allowed
        self._order_execution_disabled = False
        # 初始化即禁用自带下单；这是所有 Adapter 的硬约束。
        self.disable_order_execution()

    def disable_order_execution(self) -> None:
        """关闭策略自带下单通道；OMS 之外不得存在下单路径。"""
        self._order_execution_disabled = True

    @property
    def order_execution_disabled(self) -> bool:
        return self._order_execution_disabled

    def assert_live_allowed(self) -> None:
        """禁止进入 Live 的策略（如 NFI）调用时主动抛错。"""
        if not self.live_allowed:
            raise PermissionError(
                f"策略 {self.strategy_id} 仅限回测对照，禁止进入 Live 交易"
            )

    @abstractmethod
    def generate_signal(self, snapshot_id: str) -> Signal:
        """基于指定快照生成信号；实现方不得读取快照之外的行情。"""

    @abstractmethod
    def expected_net_return(self, sig: Signal) -> Decimal:
        """返回扣除手续费、滑点等成本后的预期净收益（小数）。"""

    def describe(self) -> dict[str, Any]:
        """供策略管理页显示，不包含密钥或敏感配置。"""
        return {
            "strategy_id": self.strategy_id,
            "live_allowed": self.live_allowed,
            "order_execution_disabled": self.order_execution_disabled,
        }


@dataclass
class StrategyRegistry:
    """策略注册表：只允许已注册且通过校验的 Adapter 参与决策。"""

    adapters: dict[str, StrategyAdapter] = field(default_factory=dict)

    def register(self, adapter: StrategyAdapter) -> None:
        if not adapter.order_execution_disabled:
            raise PermissionError("策略未禁用自带下单，禁止注册")
        self.adapters[adapter.strategy_id] = adapter

    def get(self, strategy_id: str, live_context: bool = False) -> StrategyAdapter:
        adapter = self.adapters.get(strategy_id)
        if adapter is None:
            raise KeyError(f"未注册的策略: {strategy_id}")
        if live_context:
            adapter.assert_live_allowed()
        return adapter

    def list(self) -> list[dict[str, Any]]:
        return [adapter.describe() for adapter in self.adapters.values()]
