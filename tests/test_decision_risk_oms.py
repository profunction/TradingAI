"""Phase 4 真实单元测试：策略 Adapter / 决策 / 风控 / OMS。

说明：测试中出现的报价与投票是**显式标注的测试夹具**，仅用于验证代码路径与
阈值逻辑，不是行情数据，也不会出现在 GUI 或任何对外输出中。系统运行时无
已验证快照即拒绝成交，不存在硬编码的假投票、假收益或假成交。

本文件用标准库 unittest 编写（当前环境未安装 pytest，且禁止安装依赖）；
pytest 同样可以收集 unittest.TestCase。
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from backend.app.decision.engine import (
    POLICY_VERSION,
    AccountType,
    DataGateResult,
    DecisionContext,
    DecisionEngine,
    DecisionResult,
    DecisionStatus,
    Mode,
    RiskVerdict,
    Vote,
)
from backend.app.execution.oms import OMS, MarketQuote, OrderStatus
from backend.app.risk.engine import RiskEngine, RiskInput, RiskLimits
from backend.app.strategies.adapter import (
    MarketFeatures,
    MarketState,
    Signal,
    SignalDirection,
    StrategyRegistry,
    classify_market_state,
)
from backend.app.strategies.bridges import BridgeConfig, FreqAIBridge, NFIBridge, OctoBotGridBridge

D = Decimal
# 2026-12-01 修复：原本写死 datetime(2026, 11, 30, 10, 0)，跨天后
# Signal.is_expired()（用真实 now）会让全部信号过期，8 个用例莫名失败。
# 测试基准时间必须跟当前时间一起走，不能是历史常量。
NOW = datetime.now(UTC)
SNAPSHOT = "SNP-20261130T100000000Z-FREE-0001"


def make_signal(direction: SignalDirection = SignalDirection.BUY) -> Signal:
    """测试夹具：一张绑定快照、尚未过期的信号。"""
    return Signal(
        snapshot_id=SNAPSHOT,
        symbol="BTC/USDT",
        exchange="OKX",
        direction=direction,
        entry_zone=(D("99000"), D("100000")),
        stop_loss=D("99000"),
        take_profit=D("103000"),
        expected_net_return=D("0.01"),
        data_timestamp=NOW,
        expires_at=NOW + timedelta(minutes=10),
        strategy_id="test.strategy",
    )


def make_votes(tier: str, count: int = 5, reject_index: int | None = None,
               version: str = "v1") -> list[Vote]:
    """测试夹具：指定层级的投票集合。"""
    votes = []
    for i in range(count):
        decision = "REJECT" if reject_index == i else "APPROVE"
        votes.append(Vote(
            agent_id=f"agent-{tier}-{i}",
            tier=tier,
            decision=decision,
            approval_version=version,
            proposal_digest="digest-v1",
            model_id="test-model",
        ))
    return votes


def make_risk(passed: bool = True, protective: str | None = None,
              violations: tuple[str, ...] = ()) -> RiskVerdict:
    return RiskVerdict(passed=passed, violations=violations, protective_action=protective)


def make_context(**overrides: object) -> DecisionContext:
    """测试夹具：默认可授权的 FREE+DEMO 上下文，按用例覆盖字段。"""
    ctx = DecisionContext(
        votes=make_votes("free"),
        approval_version="v1",
        snapshot_valid=True,
        data_gate=DataGateResult.ALLOW,
        risk_report=make_risk(),
        budget_ok=True,
        live_authorized=False,
        signal_not_expired=True,
        mode=Mode.FREE,
        signal=make_signal(),
        account_type=AccountType.DEMO,
        now=NOW,
    )
    for key, value in overrides.items():
        setattr(ctx, key, value)
    return ctx


def make_decision(status: DecisionStatus = DecisionStatus.BUY,
                  data_gate: DataGateResult = DataGateResult.ALLOW) -> DecisionResult:
    return DecisionResult(
        status=status,
        reason="test-fixture",
        policy_version=POLICY_VERSION,
        approval_version="v1",
        evaluated_at=NOW,
        data_gate=data_gate,
    )


def make_quote(**overrides: object) -> MarketQuote:
    """测试夹具：显式给定的报价字段；is_valid 默认 False，必须显式打开。"""
    quote = MarketQuote(
        snapshot_id=SNAPSHOT,
        symbol="BTC/USDT",
        price=D("100"),
        best_bid=D("99.99"),
        best_ask=D("100.01"),
        depth_qty=D("10"),
        fee_bps=D("10"),
        slippage_bps=D("5"),
        is_valid=True,
    )
    for key, value in overrides.items():
        setattr(quote, key, value)
    return quote


def base_risk_input(**overrides: object) -> RiskInput:
    data = RiskInput(
        symbol="BTC/USDT",
        account_equity=D("1000"),
        day_start_equity=D("1000"),
        peak_equity=D("1000"),
        available_cash=D("1000"),
        position_notional=D("100"),
        entry_price=D("100"),
        stop_loss=D("99"),
        spread_bps=D("5"),
        liquidity_usd=D("10000"),
        estimated_slippage_bps=D("5"),
        snapshot_id=SNAPSHOT,
    )
    for key, value in overrides.items():
        setattr(data, key, value)
    return data


class DecisionEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = DecisionEngine()

    def test_five_of_five_free_votes_authorize_buy(self) -> None:
        result = self.engine.decide(make_context())
        self.assertIs(result.status, DecisionStatus.BUY)
        self.assertEqual(result.reason, "ALL_CONDITIONS_MET")
        self.assertEqual(result.policy_version, POLICY_VERSION)

    def test_four_of_five_votes_wait_not_authorize(self) -> None:
        ctx = make_context(votes=make_votes("free", count=4))
        self.assertIs(self.engine.decide(ctx).status, DecisionStatus.WAIT)

    def test_single_reject_produces_no_trade(self) -> None:
        ctx = make_context(votes=make_votes("free", reject_index=2))
        result = self.engine.decide(ctx)
        self.assertIs(result.status, DecisionStatus.NO_TRADE)
        self.assertEqual(result.reason, "NOT_UNANIMOUS")

    def test_hybrid_requires_paid_tier_not_free_tier(self) -> None:
        ctx = make_context(mode=Mode.HYBRID, votes=make_votes("free"))
        result = self.engine.decide(ctx)
        self.assertIs(result.status, DecisionStatus.WAIT)
        ctx.votes = make_votes("paid")
        self.assertIs(self.engine.decide(ctx).status, DecisionStatus.BUY)

    def test_data_gate_block_overrides_unanimous_votes(self) -> None:
        """数据门是硬前置检查，5/5 投票也不能覆盖。"""
        ctx = make_context(data_gate=DataGateResult.BLOCK)
        result = self.engine.decide(ctx)
        self.assertIs(result.status, DecisionStatus.BLOCK)
        self.assertEqual(result.reason, "DATA_GATE_BLOCK")

    def test_stale_approval_version_invalidates_all_votes(self) -> None:
        ctx = make_context(votes=make_votes("free", version="v0"))
        result = self.engine.decide(ctx)
        self.assertIs(result.status, DecisionStatus.BLOCK)
        self.assertEqual(result.reason, "STALE_APPROVAL")

    def test_live_requires_explicit_authorization(self) -> None:
        ctx = make_context(account_type=AccountType.LIVE)
        self.assertIs(self.engine.decide(ctx).status, DecisionStatus.BLOCK)
        ctx.live_authorized = True
        self.assertIs(self.engine.decide(ctx).status, DecisionStatus.BUY)

    def test_budget_exhaustion_blocks_new_authorization(self) -> None:
        ctx = make_context(budget_ok=False)
        self.assertIs(self.engine.decide(ctx).status, DecisionStatus.BLOCK)

    def test_protective_action_does_not_wait_for_votes(self) -> None:
        ctx = make_context(votes=[], risk_report=make_risk(passed=False, protective="STOP LOSS"))
        result = self.engine.decide(ctx)
        self.assertIs(result.status, DecisionStatus.STOP_LOSS)
        self.assertEqual(result.reason, "RISK_PROTECTIVE_ACTION")

    def test_expired_signal_is_cancelled(self) -> None:
        signal = make_signal()
        ctx = make_context(signal_not_expired=False, signal=signal)
        self.assertIs(self.engine.decide(ctx).status, DecisionStatus.CANCEL)


class RiskEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RiskEngine()

    def test_clean_input_passes(self) -> None:
        report = self.engine.evaluate(base_risk_input())
        self.assertTrue(report.passed)
        self.assertEqual(report.violations, ())

    def test_trade_risk_above_half_percent_is_blocked(self) -> None:
        # 止损距离 2%，仓位 300 → 风险额 6，占净值 0.6% > 0.5%
        data = base_risk_input(position_notional=D("300"), stop_loss=D("98"))
        report = self.engine.evaluate(data)
        self.assertFalse(report.passed)
        self.assertIn("TRADE_RISK_EXCEEDED", report.violations)

    def test_daily_loss_limit_one_percent(self) -> None:
        report = self.engine.evaluate(base_risk_input(account_equity=D("985")))
        self.assertIn("DAILY_LOSS_LIMIT_EXCEEDED", report.violations)

    def test_drawdown_five_percent_triggers_emergency_exit(self) -> None:
        data = base_risk_input(account_equity=D("995"), peak_equity=D("1050"))
        report = self.engine.evaluate(data)
        self.assertIn("MAX_DRAWDOWN_EXCEEDED", report.violations)
        self.assertEqual(report.protective_action, "EMERGENCY EXIT")

    def test_spot_leverage_martingale_and_duplicate_are_blocked(self) -> None:
        data = base_risk_input(
            instrument_type="FUTURES", leverage=D("2"), is_martingale=True,
            adding_to_position=True, duplicate_order=True, disconnected=True,
        )
        report = self.engine.evaluate(data)
        for violation in (
            "INSTRUMENT_NOT_SPOT", "FUTURES_FORBIDDEN", "LEVERAGE_FORBIDDEN",
            "MARTINGALE_FORBIDDEN", "UNLIMITED_POSITION_ADDING_FORBIDDEN",
            "DUPLICATE_ORDER", "EXCHANGE_DISCONNECTED",
        ):
            self.assertIn(violation, report.violations)

    def test_liquidity_spread_slippage_limits(self) -> None:
        report = self.engine.evaluate(base_risk_input(
            liquidity_usd=D("100"), spread_bps=D("50"), estimated_slippage_bps=D("40")
        ))
        self.assertIn("LIQUIDITY_BELOW_MINIMUM", report.violations)
        self.assertIn("SPREAD_TOO_WIDE", report.violations)
        self.assertIn("SLIPPAGE_TOO_HIGH", report.violations)

    def test_limits_are_configurable_not_hardcoded(self) -> None:
        custom = RiskEngine(RiskLimits(max_trade_risk_pct=D("0.02"), max_position_pct=D("0.50")))
        data = base_risk_input(position_notional=D("300"), stop_loss=D("98"))
        self.assertTrue(custom.evaluate(data).passed)


class OMSAndAdapterTests(unittest.TestCase):
    def test_live_is_locked_by_default_and_rejects_orders(self) -> None:
        oms = OMS()
        self.assertFalse(oms.live.enabled)
        order = oms.submit(make_decision(), make_signal(), AccountType.LIVE, make_quote(), D("1"))
        self.assertIs(order.status, OrderStatus.REJECTED)
        self.assertEqual(order.reason, "LIVE_LOCKED")

        with self.assertRaises(PermissionError):
            oms.live.enable(user_confirmed=True, live_trading_enabled=False)

    def test_demo_and_live_are_isolated(self) -> None:
        oms = OMS()
        self.assertIsNot(oms.demo, oms.live)
        self.assertEqual(oms.demo.cash, D("1000"))
        self.assertEqual(oms.live.cash, D("0"))
        order = oms.submit(make_decision(), make_signal(), AccountType.DEMO, make_quote(), D("1"))
        self.assertIs(order.account_type, AccountType.DEMO)
        self.assertEqual(oms.live.cash, D("0"))  # Demo 成交不影响 Live
        self.assertEqual(oms.live.positions, {})

    def test_idempotency_key_prevents_duplicate_order(self) -> None:
        oms = OMS()
        first = oms.submit(make_decision(), make_signal(), AccountType.DEMO, make_quote(), D("1"))
        replay = oms.submit(
            make_decision(), make_signal(), AccountType.DEMO, make_quote(), D("1"),
            client_order_id=first.client_order_id,
        )
        self.assertIs(replay, first)
        self.assertEqual(len(oms.orders), 1)
        effective_price = D("100") * D("1.0005")
        fee = effective_price * D("10") / D("10000")
        self.assertEqual(oms.demo.cash, D("1000") - effective_price - fee)

    def test_non_executable_decision_never_places_order(self) -> None:
        oms = OMS()
        order = oms.submit(make_decision(DecisionStatus.WAIT), make_signal(),
                           AccountType.DEMO, make_quote(), D("1"))
        self.assertIs(order.status, OrderStatus.REJECTED)
        self.assertEqual(order.reason, "DECISION_NOT_EXECUTABLE")
        self.assertEqual(oms.demo.cash, D("1000"))

    def test_no_valid_snapshot_means_no_fill(self) -> None:
        oms = OMS()
        invalid_quote = make_quote(is_valid=False)
        order = oms.submit(make_decision(), make_signal(), AccountType.DEMO, invalid_quote, D("1"))
        self.assertIs(order.status, OrderStatus.REJECTED)
        self.assertEqual(order.reason, "NO_VALID_SNAPSHOT")

    def test_duplicate_order_same_account_symbol_is_rejected(self) -> None:
        oms = OMS()
        shallow_quote = make_quote(depth_qty=D("0.5"))
        first = oms.submit(make_decision(), make_signal(), AccountType.DEMO, shallow_quote, D("1"))
        self.assertIs(first.status, OrderStatus.PARTIAL)
        second = oms.submit(make_decision(), make_signal(), AccountType.DEMO, shallow_quote, D("1"))
        self.assertIs(second.status, OrderStatus.REJECTED)
        self.assertEqual(second.reason, "DUPLICATE_ORDER_SAME_ACCOUNT")

    def test_protective_exit_executes_without_votes(self) -> None:
        oms = OMS()
        buy = oms.submit(make_decision(), make_signal(), AccountType.DEMO, make_quote(), D("1"))
        self.assertIs(buy.status, OrderStatus.FILLED)
        protective = make_decision(DecisionStatus.STOP_LOSS)
        exit_order = oms.submit(protective, make_signal(), AccountType.DEMO, make_quote(), D("1"))
        self.assertIs(exit_order.status, OrderStatus.FILLED)
        self.assertEqual(exit_order.side, "SELL")
        self.assertEqual(oms.demo.positions["BTC/USDT"], D("0"))

    def test_kill_switch_cancels_open_orders_and_locks_live(self) -> None:
        oms = OMS()
        order = oms.submit(make_decision(), make_signal(), AccountType.DEMO, make_quote(), D("1"))
        # 用未成交订单验证撤单路径（成交单已是终态，不可撤）。
        oms.orders[order.client_order_id].status = OrderStatus.NEW
        counts = oms.kill_switch()
        self.assertEqual(counts["demo"], 1)
        self.assertFalse(oms.live.enabled)
        self.assertIs(oms.orders[order.client_order_id].status, OrderStatus.CANCELLED)

    def test_market_state_classification_is_deterministic(self) -> None:
        features = MarketFeatures(
            snapshot_id=SNAPSHOT, atr_pct=D("1"), trend_score=D("80"),
            spread_bps=D("5"), depth_usd=D("20000"), arbi_net_bps=D("0"),
        )
        self.assertIs(classify_market_state(features), MarketState.TRENDING)
        no_data = MarketFeatures(snapshot_id=SNAPSHOT)
        self.assertIs(classify_market_state(no_data), MarketState.NO_TRADE)

    def test_strategy_adapters_disable_own_order_execution(self) -> None:
        bridge = OctoBotGridBridge(BridgeConfig())
        self.assertTrue(bridge.order_execution_disabled)
        self.assertIs(bridge.generate_signal(SNAPSHOT).direction, SignalDirection.HOLD)

    def test_bridge_signal_deducts_fees_and_slippage(self) -> None:
        payload = {
            "snapshot_id": SNAPSHOT, "symbol": "BTC/USDT", "direction": "BUY",
            "entry_low": "99000", "entry_high": "100000", "stop_loss": "98000",
            "take_profit": "103000", "gross_return_bps": "25",
            "data_timestamp": NOW.isoformat(),
            "expires_at": (NOW + timedelta(minutes=5)).isoformat(),
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "signal.json"
            path.write_text(__import__("json").dumps(payload), encoding="utf-8")
            bridge = OctoBotGridBridge(BridgeConfig(
                enabled=True, signal_file=str(path), symbol="BTC/USDT", exchange="OKX"
            ))
            signal = bridge.generate_signal(SNAPSHOT)
        # 25bps 毛收益 - 10bps 手续费 - 5bps 滑点 = 10bps = 0.001
        self.assertEqual(signal.expected_net_return, D("0.001"))

    def test_nfi_is_backtest_only_and_freqai_rejects_live_retrain(self) -> None:
        nfi = NFIBridge()
        with self.assertRaises(PermissionError):
            nfi.assert_live_allowed()
        registry = StrategyRegistry()
        registry.register(nfi)
        with self.assertRaises(PermissionError):
            registry.get("nostalgiaforInfinity.backtest_only", live_context=True)
        with self.assertRaises(ValueError):
            FreqAIBridge(live_auto_retrain=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
