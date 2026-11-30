"""中央订单管理系统（OMS）。

依据：MASTER_PROMPT §11、docs/ARCHITECTURE.md §7。
硬约束：
- 只有 DecisionEngine 输出可交易状态时才能执行；AI 不能下单。
- Demo / Live 账户、现金、持仓、订单记录物理隔离；client_order_id 全局唯一幂等。
- Live 默认锁定，必须显式用户授权；API Key 不进入本模块，不落日志，不下发 AI。
- Demo 使用真实快照报价，无有效快照时拒绝，绝不用样例价格成交。

重要风险披露：止损/市价单不保证成交价格，极端行情实际亏损可能超过预设限制。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any

from backend.app.decision.engine import AccountType, DecisionResult, DecisionStatus
from backend.app.strategies.adapter import Signal

ZERO = Decimal("0")


class OrderStatus(str, Enum):
    NEW = "NEW"
    FILLED = "FILLED"
    PARTIAL = "PARTIAL"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


EXECUTABLE_STATUSES = frozenset({
    DecisionStatus.BUY,
    DecisionStatus.SELL,
    DecisionStatus.TAKE_PROFIT,
    DecisionStatus.STOP_LOSS,
    DecisionStatus.EMERGENCY_EXIT,
})


@dataclass
class Order:
    client_order_id: str
    account_type: AccountType
    symbol: str
    side: str
    quantity: Decimal
    status: OrderStatus = OrderStatus.NEW
    price: Decimal = ZERO
    filled_qty: Decimal = ZERO
    filled_price: Decimal = ZERO
    fee_usd: Decimal = ZERO
    decision_status: DecisionStatus = DecisionStatus.BLOCK
    snapshot_id: str = ""
    reason: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class MarketQuote:
    """来自 Central Data Engine 的真实快照报价；is_valid=False 时禁止成交。"""

    snapshot_id: str
    symbol: str
    price: Decimal
    best_bid: Decimal
    best_ask: Decimal
    depth_qty: Decimal
    fee_bps: Decimal
    slippage_bps: Decimal
    is_valid: bool = False


class _Account:
    """账户基类；只保存资金与持仓，不保存任何密钥。"""

    def __init__(self, account_type: AccountType, starting_cash: Decimal) -> None:
        self.account_type = account_type
        self.cash = starting_cash
        self.starting_cash = starting_cash
        self.positions: dict[str, Decimal] = {}
        self.average_cost: dict[str, Decimal] = {}
        self.realized_pnl = ZERO
        self.day_start_equity = starting_cash
        self.peak_equity = starting_cash

    @property
    def equity(self) -> Decimal:
        market_value = ZERO
        for symbol, qty in self.positions.items():
            # 持仓估值使用平均成本；实时盈亏由 Data Engine 的行情在外部计算，
            # 本模块不猜测价格。
            market_value += qty * self.average_cost.get(symbol, ZERO)
        return self.cash + self.realized_pnl + market_value

    def _apply_fill(self, order: Order, quote: MarketQuote) -> Order:
        """按报价模拟/真实成交：手续费与滑点都来自已验证快照，不硬编码。"""
        if (
            not quote.is_valid
            or quote.snapshot_id != order.snapshot_id
            or quote.symbol != order.symbol
        ):
            order.status = OrderStatus.REJECTED
            order.reason = "NO_VALID_SNAPSHOT"
            return order
        if quote.price <= ZERO or quote.depth_qty <= ZERO:
            order.status = OrderStatus.REJECTED
            order.reason = "INVALID_QUOTE"
            return order

        slippage = quote.slippage_bps / Decimal("10000")
        effective_price = quote.price * (Decimal("1") + slippage if order.side == "BUY"
                                         else Decimal("1") - slippage)
        fill_qty = min(order.quantity, quote.depth_qty)  # 订单簿深度限制 → 可能部分成交
        if fill_qty <= ZERO:
            order.status = OrderStatus.REJECTED
            order.reason = "ZERO_FILL"
            return order
        notional = fill_qty * effective_price
        fee = notional * quote.fee_bps / Decimal("10000")

        if order.side == "BUY":
            if notional + fee > self.cash:
                order.status = OrderStatus.REJECTED
                order.reason = "INSUFFICIENT_CASH"
                return order
            self.cash -= notional + fee
            old_qty = self.positions.get(order.symbol, ZERO)
            old_cost = self.average_cost.get(order.symbol, ZERO)
            new_qty = old_qty + fill_qty
            self.average_cost[order.symbol] = (
                (old_qty * old_cost + notional) / new_qty if new_qty > ZERO else ZERO
            )
            self.positions[order.symbol] = new_qty
        else:
            held = self.positions.get(order.symbol, ZERO)
            if held <= ZERO:
                order.status = OrderStatus.REJECTED
                order.reason = "NO_POSITION_TO_SELL"
                return order
            sell_qty = min(fill_qty, held)
            notional = sell_qty * effective_price
            fee = notional * quote.fee_bps / Decimal("10000")
            cost_basis = self.average_cost.get(order.symbol, ZERO) * sell_qty
            self.realized_pnl += notional - fee - cost_basis
            self.cash += notional - fee
            self.positions[order.symbol] = held - sell_qty
            fill_qty = sell_qty

        order.price = quote.price
        order.filled_price = effective_price
        order.filled_qty = fill_qty
        order.fee_usd = fee
        order.status = OrderStatus.FILLED if fill_qty == order.quantity else OrderStatus.PARTIAL
        order.reason = (
            "FILLED" if order.status is OrderStatus.FILLED else "PARTIAL_FILL_DEPTH_LIMIT"
        )
        return order


class DemoAccount(_Account):
    """Demo：默认 USD 1,000 虚拟资金，但报价必须来自真实已验证快照。"""

    def __init__(self, starting_cash: Decimal = Decimal("1000")) -> None:
        super().__init__(AccountType.DEMO, starting_cash)


class LiveAccount(_Account):
    """Live：默认锁定。不保存 API Key；成交接口由外部注入，日志不记录密钥。"""

    def __init__(self, exchange_client: Any | None = None) -> None:
        super().__init__(AccountType.LIVE, ZERO)
        self.enabled = False
        self._exchange_client = exchange_client

    def enable(self, *, user_confirmed: bool, live_trading_enabled: bool) -> None:
        """必须两项同时为真才解锁；生产环境还需 GUI 二次确认（Phase 6）。"""
        if not user_confirmed or not live_trading_enabled:
            raise PermissionError("Live 交易默认锁定：需用户显式授权且 live_trading_enabled=true")
        self.enabled = True

    def disable(self) -> None:
        """紧急停止一键锁定，保留持仓快照供风控处理。"""
        self.enabled = False

    def _apply_fill(self, order: Order, quote: MarketQuote) -> Order:
        if not self.enabled:
            order.status = OrderStatus.REJECTED
            order.reason = "LIVE_LOCKED"
            return order
        if self._exchange_client is None:
            # 未接入真实交易所时绝不模拟成交，也不返回「已成交」。
            order.status = OrderStatus.REJECTED
            order.reason = "EXCHANGE_CLIENT_UNAVAILABLE"
            return order
        # Phase 6 才接入真实下单；此处只保留调用位置，不伪造回包。
        raise NotImplementedError("Live 下单须在 Phase 6 完成交易所 API 实测后接入")

    def cancel_all(self) -> int:
        """Kill Switch：撤销全部挂单；无客户端时返回 0，不假装成功。"""
        if self._exchange_client is None:
            return 0
        return int(self._exchange_client.cancel_all())


class OMS:
    """中央订单管理：唯一可执行下单路径。"""

    def __init__(
        self, demo_cash: Decimal = Decimal("1000"), live_client: Any | None = None
    ) -> None:
        self.demo = DemoAccount(demo_cash)
        self.live = LiveAccount(live_client)
        self.orders: dict[str, Order] = {}          # client_order_id 全局唯一

    def _account(self, account_type: AccountType) -> _Account:
        return self.demo if account_type is AccountType.DEMO else self.live

    def submit(
        self,
        decision: DecisionResult,
        signal: Signal,
        account_type: AccountType,
        quote: MarketQuote | None,
        quantity: Decimal,
        client_order_id: str | None = None,
    ) -> Order:
        """只有可交易决策才执行；幂等键由 OMS 生成，AI 无权提供。"""
        # 幂等重放：调用方传入上次响应的 client_order_id 时返回原订单，
        # 不产生第二笔成交；未知 ID 一律忽略并重新生成，防止 AI 指定键。
        if isinstance(client_order_id, str) and client_order_id in self.orders:
            return self.orders[client_order_id]

        client_id = f"{account_type.value}-{uuid.uuid4().hex}"
        order = Order(
            client_order_id=client_id,
            account_type=account_type,
            symbol=signal.symbol,
            side="BUY" if decision.status is DecisionStatus.BUY else "SELL",
            quantity=quantity,
            decision_status=decision.status,
            snapshot_id=signal.snapshot_id,
        )

        if decision.status not in EXECUTABLE_STATUSES:
            order.status = OrderStatus.REJECTED
            order.reason = "DECISION_NOT_EXECUTABLE"
            return order

        # 禁止多个交易机器人对同一账户/标的重复下单；保护性减仓除外。
        protective = decision.status in {
            DecisionStatus.TAKE_PROFIT, DecisionStatus.STOP_LOSS, DecisionStatus.EMERGENCY_EXIT
        }
        active = [
            existing for existing in self.orders.values()
            if existing.account_type is account_type
            and existing.symbol == signal.symbol
            and existing.status in {OrderStatus.NEW, OrderStatus.PARTIAL}
        ]
        if active and not protective:
            order.status = OrderStatus.REJECTED
            order.reason = "DUPLICATE_ORDER_SAME_ACCOUNT"
            return order

        if decision.data_gate.value != "ALLOW" and decision.status not in {
            DecisionStatus.STOP_LOSS, DecisionStatus.EMERGENCY_EXIT, DecisionStatus.TAKE_PROFIT
        }:
            order.status = OrderStatus.REJECTED
            order.reason = "DATA_GATE_NOT_ALLOW"
            return order
        if signal.is_expired():
            order.status = OrderStatus.REJECTED
            order.reason = "SIGNAL_EXPIRED"
            return order
        if quote is None:
            order.status = OrderStatus.REJECTED
            order.reason = "NO_VALID_SNAPSHOT"
            return order

        if decision.status in {
            DecisionStatus.TAKE_PROFIT, DecisionStatus.STOP_LOSS, DecisionStatus.EMERGENCY_EXIT
        }:
            order.side = "SELL"  # Spot Only：保护性动作均为减仓/离场

        account = self._account(account_type)
        account._apply_fill(order, quote)
        self.orders[client_id] = order
        return order

    def cancel(self, client_order_id: str) -> bool:
        """撤单；只允许对未终态订单执行。"""
        order = self.orders.get(client_order_id)
        if order is None or order.status in {
            OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED
        }:
            return False
        order.status = OrderStatus.CANCELLED
        order.reason = "CANCELLED"
        return True

    def kill_switch(self) -> dict[str, int]:
        """紧急停止：撤销所有未终态订单；Live 侧同时请求交易所撤单。"""
        cancelled = {"demo": 0, "live": 0}
        for order in self.orders.values():
            if self.cancel(order.client_order_id):
                key = "demo" if order.account_type is AccountType.DEMO else "live"
                cancelled[key] += 1
        cancelled["live"] += self.live.cancel_all()
        self.live.disable()
        return cancelled


__all__ = [
    "OrderStatus", "Order", "MarketQuote", "DemoAccount", "LiveAccount", "OMS",
    "EXECUTABLE_STATUSES",
]
