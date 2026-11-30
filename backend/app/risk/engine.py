"""独立风险管理引擎（Risk Engine）。

依据：MASTER_PROMPT §12、docs/ARCHITECTURE.md §6。
默认规则：Spot Only、禁杠杆/期货/Martingale/无限补仓，单笔风险 0.5%，日损 1%，
最大回撤 5%，并检查仓位、流动性、点差、滑点、重复下单与断线保护。

重要风险披露：止损单不保证实际成交价格。极端行情、流动性枯竭或交易所故障
可能导致实际亏损超过预设限制；本引擎只做确定性数值检查，绝不承诺资金安全。
止损 / 紧急撤离不等待 AI 投票，直接交 OMS 执行。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

D = Decimal
ZERO = D("0")


@dataclass(frozen=True)
class RiskLimits:
    """全部风险参数可配置；AI 没有修改权限。"""

    spot_only: bool = True
    allow_leverage: bool = False
    allow_futures: bool = False
    allow_martingale: bool = False
    allow_position_averaging: bool = False   # 禁止无限补仓 / 加仓摊平
    max_trade_risk_pct: D = D("0.005")       # 单笔风险预算：净值 0.5%
    max_daily_loss_pct: D = D("0.01")        # 每日最大亏损 1%
    max_drawdown_pct: D = D("0.05")          # 最大回撤停止阈值 5%
    max_position_pct: D = D("0.20")          # 单品种名义仓位上限（可配置）
    min_liquidity_usd: D = D("5000")
    max_spread_bps: D = D("25")
    max_slippage_bps: D = D("30")
    max_open_positions: int = 10


@dataclass
class RiskInput:
    """风控输入事实，来自 OMS / Data Engine，不接受 AI 直接写入。"""

    symbol: str
    account_equity: D
    day_start_equity: D
    peak_equity: D
    available_cash: D
    position_notional: D
    entry_price: D
    stop_loss: D
    spread_bps: D = ZERO
    liquidity_usd: D = ZERO
    estimated_slippage_bps: D = ZERO
    instrument_type: str = "SPOT"            # SPOT | FUTURES | MARGIN
    leverage: D = D("1")
    is_martingale: bool = False
    adding_to_position: bool = False
    duplicate_order: bool = False
    disconnected: bool = False
    kill_switch: bool = False
    stop_loss_triggered: bool = False
    take_profit_triggered: bool = False
    open_positions: int = 0
    snapshot_id: str = ""


@dataclass(frozen=True)
class RiskReport:
    """风控输出；protective_action 不经过 AI 投票直接生效。"""

    passed: bool
    violations: tuple[str, ...] = ()
    protective_action: str | None = None
    trade_risk_pct: D = ZERO
    daily_loss_pct: D = ZERO
    drawdown_pct: D = ZERO
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "violations": list(self.violations),
            "protective_action": self.protective_action,
            "trade_risk_pct": str(self.trade_risk_pct),
            "daily_loss_pct": str(self.daily_loss_pct),
            "drawdown_pct": str(self.drawdown_pct),
            "detail": self.detail,
        }


def _safe_ratio(numerator: D, denominator: D) -> D:
    """分母非正时返回 0，并由上层标记数据异常；绝不抛异常中断风控。"""
    if denominator <= ZERO:
        return ZERO
    return numerator / denominator


class RiskEngine:
    """确定性风险检查；不依赖网络、数据库或任何第三方库。"""

    def __init__(self, limits: RiskLimits | None = None) -> None:
        self.limits = limits or RiskLimits()

    def evaluate(self, data: RiskInput) -> RiskReport:
        """执行全部风险检查，返回报告；保护性动作优先级高于普通违规。"""
        limits = self.limits
        violations: list[str] = []

        # ---- 1. 产品与杠杆禁令 ----
        if limits.spot_only and data.instrument_type != "SPOT":
            violations.append("INSTRUMENT_NOT_SPOT")
        if data.instrument_type == "FUTURES" and not limits.allow_futures:
            violations.append("FUTURES_FORBIDDEN")
        if data.leverage > D("1") and not limits.allow_leverage:
            violations.append("LEVERAGE_FORBIDDEN")
        if data.is_martingale and not limits.allow_martingale:
            violations.append("MARTINGALE_FORBIDDEN")
        if data.adding_to_position and not limits.allow_position_averaging:
            violations.append("UNLIMITED_POSITION_ADDING_FORBIDDEN")

        # ---- 2. 资金与仓位 ----
        equity = data.account_equity
        if equity <= ZERO or data.day_start_equity <= ZERO or data.peak_equity <= ZERO:
            violations.append("INVALID_EQUITY_BASE")
        daily_loss = max(ZERO, -_safe_ratio(equity - data.day_start_equity, data.day_start_equity))
        drawdown = max(ZERO, _safe_ratio(data.peak_equity - equity, data.peak_equity))
        trade_risk = ZERO
        if equity > ZERO and data.entry_price > ZERO:
            risk_amount = (
                abs(data.entry_price - data.stop_loss) / data.entry_price * data.position_notional
            )
            trade_risk = _safe_ratio(risk_amount, equity)
        position_pct = _safe_ratio(data.position_notional, equity)

        if trade_risk > limits.max_trade_risk_pct:
            violations.append("TRADE_RISK_EXCEEDED")
        if daily_loss >= limits.max_daily_loss_pct:
            violations.append("DAILY_LOSS_LIMIT_EXCEEDED")
        if drawdown >= limits.max_drawdown_pct:
            violations.append("MAX_DRAWDOWN_EXCEEDED")
        if position_pct > limits.max_position_pct:
            violations.append("MAX_POSITION_EXCEEDED")
        if data.position_notional > data.available_cash and limits.spot_only:
            violations.append("INSUFFICIENT_CASH")
        if data.open_positions >= limits.max_open_positions:
            violations.append("TOO_MANY_OPEN_POSITIONS")

        # ---- 3. 市场微观结构与执行安全 ----
        if data.liquidity_usd < limits.min_liquidity_usd:
            violations.append("LIQUIDITY_BELOW_MINIMUM")
        if data.spread_bps > limits.max_spread_bps:
            violations.append("SPREAD_TOO_WIDE")
        if data.estimated_slippage_bps > limits.max_slippage_bps:
            violations.append("SLIPPAGE_TOO_HIGH")
        if data.duplicate_order:
            violations.append("DUPLICATE_ORDER")
        if data.disconnected:
            violations.append("EXCHANGE_DISCONNECTED")
        if not data.snapshot_id:
            violations.append("SNAPSHOT_NOT_BOUND")

        # ---- 4. 保护性动作：不等待 AI 投票 ----
        protective: str | None = None
        if data.kill_switch or drawdown >= limits.max_drawdown_pct:
            protective = "EMERGENCY EXIT"
        elif data.stop_loss_triggered:
            protective = "STOP LOSS"
        elif data.take_profit_triggered:
            protective = "TAKE PROFIT"

        if protective:
            violations = [v for v in violations if v != "SNAPSHOT_NOT_BOUND"]

        return RiskReport(
            passed=len(violations) == 0,
            violations=tuple(violations),
            protective_action=protective,
            trade_risk_pct=trade_risk.quantize(D("0.000001"), rounding=ROUND_HALF_UP),
            daily_loss_pct=daily_loss.quantize(D("0.000001"), rounding=ROUND_HALF_UP),
            drawdown_pct=drawdown.quantize(D("0.000001"), rounding=ROUND_HALF_UP),
            detail="保护性动作直接交 OMS；止损不保证成交价（见模块文档）" if protective else "",
        )


__all__ = ["RiskLimits", "RiskInput", "RiskReport", "RiskEngine"]
