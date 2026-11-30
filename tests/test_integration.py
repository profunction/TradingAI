"""第 19 节交付：跨模块集成测试（unittest，纯标准库）。

链路：数据源探针 → Data Gate → Risk Engine → Decision Engine → OMS → 追加式审计，
并按 MASTER_PROMPT §7 验证预算门禁与「禁止自动降级」。

诚实性约定（必须保留）：
- 本文件中所有价格、权益、投票、快照 ID、方案指纹、审批版本、审计事件都是
  **显式标注的 synthetic / test-only 夹具**，仅用于验证代码路径与阈值逻辑。
  它们不是行情、不是 AI 结论、不是收益，不会进入 GUI 或任何对外输出。
- 本机（云端开发环境）无 pydantic / pydantic-settings / fastapi / httpx 且禁止安装依赖。
  因此本文件只对**纯标准库模块**做真实执行集成；依赖 pydantic 的
  Function Calling 注册表与 Free Mode 编排以 ``skip`` 明确标注，绝不伪装为通过。
- 真实 ``backend.app.data.gate.DataGate`` 已由 tech-engineer 任务 #15 落地，
  ``backend/app/data/__init__.py`` 也已提供包级导出（``QueryAPI`` / ``SourceRegistry``）。
  本文件的 ``_gate_from_probe`` 只是把「数据源探针判定」映射为 Decision Engine 的输入，
  是轻量集成适配层。完整 Data Gate 判定矩阵与跨层桥接见
  ``tests/test_data_engine_integration.py`` 的 ``RealDataEngineIntegrationTests``。
- HTTP 端点集成由 tests/test_api_endpoints.py 覆盖（缺 fastapi 时同样 skip），此处不重复。
"""

from __future__ import annotations

import unittest
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from backend.app.api import authorize_kill_switch
from backend.app.budget.controller import (
    BudgetController,
    BudgetLimits,
    InMemoryBudgetLedger,
)
from backend.app.decision.engine import (
    AccountType,
    DataGateResult,
    DecisionContext,
    DecisionEngine,
    DecisionResult,
    DecisionStatus,
    Mode,
    Vote,
)
from backend.app.execution.oms import MarketQuote, OMS, Order, OrderStatus
from backend.app.risk.engine import RiskEngine, RiskInput, RiskReport
from backend.app.security.audit import AuditEvent, InMemoryAuditStore, verify_chain
from backend.app.security.rbac import PermissionDenied
from backend.app.strategies.adapter import MarketState, Signal, SignalDirection
from scripts import probe_sources

try:  # 仅用于标注依赖门槛；不安装、不联网
    import pydantic  # noqa: F401

    PYDANTIC_AVAILABLE = True
except ImportError:  # pragma: no cover - 本机环境
    PYDANTIC_AVAILABLE = False

D = Decimal

# 结构示例，test-only；不是真实快照、不是真实价格、不是真实方案。
SNAPSHOT = "SNP-20261130T100000000Z-FREE-0001"
VERSION = "v1"
PROPOSAL_DIGEST = "sha256:testonly0000001"
SYMBOL = "BTC/USDT"


# ---------------------------------------------------------------------------
# 显式测试夹具（synthetic / test-only）
# ---------------------------------------------------------------------------
def _now() -> datetime:
    """用真实当前时间，避免信号在测试运行期间被判过期。"""
    return datetime.now(timezone.utc)


def _signal(now: datetime) -> Signal:
    return Signal(
        snapshot_id=SNAPSHOT,
        symbol=SYMBOL,
        exchange="OKX",
        direction=SignalDirection.BUY,
        entry_zone=(D("99"), D("101")),
        stop_loss=D("99.5"),
        take_profit=D("103"),
        expected_net_return=D("0"),  # 0 = 夹具不携带任何收益假设，不是预测
        data_timestamp=now,
        expires_at=now + timedelta(hours=1),
        strategy_id="test-only.strategy",
        market_state=MarketState.NO_TRADE,
        reason="synthetic test-only signal",
    )


def _votes(count: int = 5, *, reject_index: int | None = None) -> list[Vote]:
    votes = [
        Vote(
            agent_id=f"test-only-free-{i}",
            tier="free",
            decision="APPROVE",
            approval_version=VERSION,
            proposal_digest=PROPOSAL_DIGEST,
            model_id="test-only-model",
        )
        for i in range(count)
    ]
    if reject_index is not None:
        votes[reject_index] = replace(votes[reject_index], decision="REJECT")
    return votes


def _quote(*, is_valid: bool = True, depth_qty: str = "10") -> MarketQuote:
    """100 / 99.99 / 100.01 等数值均为 test-only 夹具，不是行情。"""
    return MarketQuote(
        snapshot_id=SNAPSHOT,
        symbol=SYMBOL,
        price=D("100"),
        best_bid=D("99.99"),
        best_ask=D("100.01"),
        depth_qty=D(depth_qty),
        fee_bps=D("10"),
        slippage_bps=D("5"),
        is_valid=is_valid,
    )


def _risk_input(**overrides: object) -> RiskInput:
    data = RiskInput(
        symbol=SYMBOL,
        account_equity=D("1000"),
        day_start_equity=D("1000"),
        peak_equity=D("1000"),
        available_cash=D("1000"),
        position_notional=D("100"),
        entry_price=D("100"),
        stop_loss=D("99.5"),
        spread_bps=D("5"),
        liquidity_usd=D("10000"),
        estimated_slippage_bps=D("5"),
        snapshot_id=SNAPSHOT,
    )
    for key, value in overrides.items():
        setattr(data, key, value)
    return data


def _verified_observation() -> probe_sources.ProbeObservation:
    """凑齐 VERIFIED 六项条件的 test-only 观测值；不代表任何真实实测结果。"""
    return probe_sources.ProbeObservation(
        source_id="OKX",
        reachable=True,
        region_permitted=True,
        offset_ok=True,
        heartbeat_24h_rate=0.995,
        ws_connected=True,
        rate_limit_observed=True,
        verified_by="test-only-operator",
        checked_at=_now().isoformat(),
    )


def _gate_from_probe(
    item: probe_sources.ProbeItem,
    observation: probe_sources.ProbeObservation | None,
) -> DataGateResult:
    """集成适配层：真实探针判定 → Decision Engine 的 Data Gate 输入。

    只有 VERIFIED 映射为 ALLOW，其余状态一律 BLOCK（保守）。#15 的真实
    ``DataGate`` 还会检查 age / 时钟偏移 / 交叉验证 / 缺口等，见
    tests/test_data_engine_integration.py 与 docs/DATA_CENTER.md §6。
    """
    status = probe_sources.judge(item, observation)
    return (
        DataGateResult.ALLOW
        if status is probe_sources.ProbeStatus.VERIFIED
        else DataGateResult.BLOCK
    )


@dataclass(frozen=True)
class _ChainResult:
    order: Order
    decision: DecisionResult
    risk: RiskReport
    oms: OMS
    audit_events: tuple[AuditEvent, ...]


def _event(action: str, resource: str, resource_id: str = "") -> AuditEvent:
    """test-only 审计事件；不含密钥、账户资料或真实成交。"""
    return AuditEvent(
        actor_type="system",
        actor_id="test-only-integration",
        action=action,
        resource=resource,
        resource_id=resource_id,
        after={"test_only": True, "reason": "synthetic integration fixture"},
    )


def _run_chain(
    *,
    gate: DataGateResult = DataGateResult.ALLOW,
    votes: list[Vote] | None = None,
    risk_data: RiskInput | None = None,
    signal: Signal | None = None,
    quote: MarketQuote | None = None,
    account_type: AccountType = AccountType.DEMO,
    budget_ok: bool = True,
    live_authorized: bool = False,
    snapshot_valid: bool = True,
    signal_not_expired: bool = True,
    now: datetime | None = None,
    oms: OMS | None = None,
) -> _ChainResult:
    """执行一次完整链路，返回每一层的真实输出对象（不是伪造结果）。"""
    now = now or _now()
    signal = signal or _signal(now)
    quote = quote if quote is not None else _quote()
    oms = oms or OMS()
    store = InMemoryAuditStore()

    store.append(_event("DATA_GATE_EVALUATED", "data_gate", SNAPSHOT))
    risk = RiskEngine().evaluate(risk_data or _risk_input())
    store.append(_event("RISK_EVALUATED", "risk_report", SNAPSHOT))

    ctx = DecisionContext(
        votes=votes if votes is not None else _votes(),
        approval_version=VERSION,
        snapshot_valid=snapshot_valid,
        data_gate=gate,
        risk_report=risk,
        budget_ok=budget_ok,
        live_authorized=live_authorized,
        signal_not_expired=signal_not_expired,
        mode=Mode.FREE,
        signal=signal,
        account_type=account_type,
        now=now,
    )
    decision = DecisionEngine().decide(ctx)
    store.append(_event("DECISION_EVALUATED", "decision", SNAPSHOT))

    order = oms.submit(decision, signal, account_type, quote, D("1"))
    store.append(_event("ORDER_SUBMITTED", "order", order.client_order_id))
    return _ChainResult(order, decision, risk, oms, store.replay())


# ---------------------------------------------------------------------------
# 真实跨模块集成（本机可执行，无需第三方依赖）
# ---------------------------------------------------------------------------
class EndToEndIntegrationTests(unittest.TestCase):
    def test_verified_source_allows_full_chain_to_demo_fill(self) -> None:
        """探针 VERIFIED → Data Gate ALLOW → 5/5 → 风控通过 → BUY → Demo 成交。"""
        item = probe_sources.EXCHANGES[0]  # OKX，含 REST 与 WS 候选
        gate = _gate_from_probe(item, _verified_observation())
        self.assertIs(gate, DataGateResult.ALLOW)

        result = _run_chain(gate=gate)
        self.assertIs(result.decision.status, DecisionStatus.BUY)
        self.assertEqual(result.decision.reason, "ALL_CONDITIONS_MET")
        self.assertTrue(result.risk.passed)
        self.assertIs(result.order.status, OrderStatus.FILLED)
        self.assertIs(result.order.account_type, AccountType.DEMO)
        # Demo 成交不影响 Live（物理隔离）
        self.assertEqual(result.oms.live.cash, D("0"))
        self.assertEqual(result.oms.live.positions, {})
        self.assertFalse(result.oms.live.enabled)
        # 四层事件都进了追加式审计，且哈希链完整
        self.assertEqual(len(result.audit_events), 4)
        self.assertTrue(verify_chain(result.audit_events))
        self.assertEqual(
            [event.action for event in result.audit_events],
            ["DATA_GATE_EVALUATED", "RISK_EVALUATED", "DECISION_EVALUATED",
             "ORDER_SUBMITTED"],
        )

    def test_unverified_source_blocks_chain_even_with_five_of_five(self) -> None:
        """Data Gate 是硬前置门：5/5 一致也不能覆盖 BLOCK。"""
        item = probe_sources.EXCHANGES[0]
        gate = _gate_from_probe(item, None)
        self.assertIs(gate, DataGateResult.BLOCK)

        result = _run_chain(gate=gate)
        self.assertIs(result.decision.status, DecisionStatus.BLOCK)
        self.assertEqual(result.decision.reason, "DATA_GATE_BLOCK")
        self.assertIs(result.order.status, OrderStatus.REJECTED)
        self.assertEqual(result.order.reason, "DECISION_NOT_EXECUTABLE")
        self.assertEqual(result.oms.demo.cash, D("1000"))  # 资金未被改动
        self.assertTrue(verify_chain(result.audit_events))

    def test_four_of_five_votes_wait_and_no_order(self) -> None:
        result = _run_chain(votes=_votes(4))
        self.assertIs(result.decision.status, DecisionStatus.WAIT)
        self.assertEqual(result.decision.reason, "VOTES_INCOMPLETE")
        self.assertIs(result.order.status, OrderStatus.REJECTED)

    def test_single_reject_produces_no_trade(self) -> None:
        result = _run_chain(votes=_votes(reject_index=2))
        self.assertIs(result.decision.status, DecisionStatus.NO_TRADE)
        self.assertEqual(result.decision.reason, "NOT_UNANIMOUS")
        self.assertIs(result.order.status, OrderStatus.REJECTED)

    def test_stale_approval_version_blocks_and_invalidates_votes(self) -> None:
        votes = [replace(vote, approval_version="v0") for vote in _votes()]
        result = _run_chain(votes=votes)
        self.assertIs(result.decision.status, DecisionStatus.BLOCK)
        self.assertEqual(result.decision.reason, "STALE_APPROVAL")
        self.assertIs(result.order.status, OrderStatus.REJECTED)

    def test_proposal_digest_divergence_blocks(self) -> None:
        votes = _votes()
        votes[3] = replace(votes[3], proposal_digest="sha256:divergent00001")
        result = _run_chain(votes=votes)
        self.assertIs(result.decision.status, DecisionStatus.BLOCK)
        self.assertEqual(result.decision.reason, "PROPOSAL_VERSION_DIVERGENCE")

    def test_expired_signal_is_cancelled_and_no_order(self) -> None:
        now = _now()
        stale = replace(_signal(now), expires_at=now - timedelta(seconds=1))
        result = _run_chain(signal=stale, now=now)
        self.assertIs(result.decision.status, DecisionStatus.CANCEL)
        self.assertIs(result.order.status, OrderStatus.REJECTED)

    def test_risk_violation_blocks_chain(self) -> None:
        """单笔风险 0.6% > 0.5% 上限 → 风控不通过 → 不授权。"""
        data = _risk_input(position_notional=D("300"), stop_loss=D("98"))
        result = _run_chain(risk_data=data)
        self.assertFalse(result.risk.passed)
        self.assertIn("TRADE_RISK_EXCEEDED", result.risk.violations)
        self.assertIs(result.decision.status, DecisionStatus.BLOCK)
        self.assertEqual(result.decision.reason, "RISK_CHECK_FAILED")
        self.assertIs(result.order.status, OrderStatus.REJECTED)

    def test_invalid_quote_rejects_even_with_approved_decision(self) -> None:
        result = _run_chain(quote=_quote(is_valid=False))
        self.assertIs(result.decision.status, DecisionStatus.BUY)
        self.assertIs(result.order.status, OrderStatus.REJECTED)
        self.assertEqual(result.order.reason, "NO_VALID_SNAPSHOT")

    def test_budget_exhaustion_pauses_new_authorization(self) -> None:
        """真实 BudgetController：耗尽 → new_authorizations_paused → 决策 BLOCK。"""
        limits = BudgetLimits(
            monthly_sgd=D("0.02"), daily_sgd=D("0.02"), per_meeting_sgd=D("0.02")
        )
        controller = BudgetController(InMemoryBudgetLedger(), limits)
        now = _now()
        self.assertTrue(controller.start_meeting("test-session", "HYBRID", now).allowed)
        reservation = controller.reserve_call(
            D("0.02"), "test-session", "test-only-agent", "HYBRID", now
        )
        self.assertTrue(reservation.allowed)
        self.assertIsNotNone(reservation.reservation_id)
        assert reservation.reservation_id is not None
        self.assertTrue(controller.commit(reservation.reservation_id, D("0.02"), now).ok)

        effect = controller.authorization_effect("HYBRID")
        self.assertTrue(effect.new_authorizations_paused)
        self.assertFalse(effect.paid_calls_allowed)
        self.assertTrue(effect.free_monitoring_allowed)
        self.assertTrue(effect.risk_exits_allowed)
        self.assertFalse(effect.auto_downgrade_allowed)

        result = _run_chain(budget_ok=effect.paid_calls_allowed)
        self.assertIs(result.decision.status, DecisionStatus.BLOCK)
        self.assertEqual(result.decision.reason, "BUDGET_EXHAUSTED")
        self.assertIs(result.order.status, OrderStatus.REJECTED)

    def test_free_mode_paid_cost_is_zero_and_no_auto_downgrade(self) -> None:
        controller = BudgetController(InMemoryBudgetLedger())
        now = _now()
        self.assertTrue(controller.start_meeting("free-session", "FREE", now).allowed)
        # Free 模式任何正金额付费调用必须被拒
        paid = controller.reserve_call(D("0.01"), "free-session", "a", "FREE", now)
        self.assertFalse(paid.allowed)
        # 零成本调用允许但不产生任何预留 / 消费
        free = controller.reserve_call(D("0"), "free-session", "a", "FREE", now)
        self.assertTrue(free.allowed)
        self.assertIsNone(free.reservation_id)
        usage = controller.snapshot_usage("HYBRID", now)
        self.assertTrue(all(snapshot.total == D("0") for snapshot in usage.values()))

        effect = controller.authorization_effect("FREE")
        self.assertFalse(effect.new_authorizations_paused)
        self.assertFalse(effect.auto_downgrade_allowed)
        self.assertIsNone(effect.allowed_mode_switch)
        ok, reason = controller.request_mode_change(
            "HYBRID_LIVE", "FREE_LIVE", user_authorized=False
        )
        self.assertFalse(ok)
        self.assertIn("用户明确授权", reason)

    def test_protective_stop_loss_executes_without_votes(self) -> None:
        """止盈/止损不等 AI 投票：先建仓，再保护性平仓，仓位归零。"""
        oms = OMS()
        first = _run_chain(oms=oms)
        self.assertIs(first.order.status, OrderStatus.FILLED)

        protective_risk = RiskEngine().evaluate(
            _risk_input(stop_loss_triggered=True)
        )
        self.assertEqual(protective_risk.protective_action, "STOP LOSS")
        now = _now()
        ctx = DecisionContext(
            votes=[],  # 无任何投票
            approval_version=VERSION,
            snapshot_valid=True,
            data_gate=DataGateResult.ALLOW,
            risk_report=protective_risk,
            budget_ok=False,  # 预算耗尽也不阻断保护性动作
            live_authorized=False,
            signal_not_expired=True,
            mode=Mode.FREE,
            signal=_signal(now),
            account_type=AccountType.DEMO,
            now=now,
        )
        decision = DecisionEngine().decide(ctx)
        self.assertIs(decision.status, DecisionStatus.STOP_LOSS)
        exit_order = oms.submit(decision, _signal(now), AccountType.DEMO, _quote(), D("1"))
        self.assertIs(exit_order.status, OrderStatus.FILLED)
        self.assertEqual(exit_order.side, "SELL")
        self.assertEqual(oms.demo.positions[SYMBOL], D("0"))

    def test_live_remains_locked_through_full_chain(self) -> None:
        """即使决策层显式授权 Live，OMS 仍因 Live 默认锁定而拒单。"""
        result = _run_chain(account_type=AccountType.LIVE, live_authorized=True)
        self.assertIs(result.decision.status, DecisionStatus.BUY)
        self.assertIs(result.order.status, OrderStatus.REJECTED)
        self.assertEqual(result.order.reason, "LIVE_LOCKED")
        self.assertFalse(result.oms.live.enabled)
        self.assertEqual(result.oms.live.cash, D("0"))

    def test_kill_switch_permission_and_real_cancel_counts(self) -> None:
        with self.assertRaises(PermissionDenied):
            authorize_kill_switch("viewer")
        with self.assertRaises(PermissionDenied):
            authorize_kill_switch("ai_agent")
        self.assertEqual(authorize_kill_switch("operator"), "kill_switch")
        self.assertEqual(authorize_kill_switch("admin"), "kill_switch")

        oms = OMS()
        partial = _run_chain(oms=oms, quote=_quote(depth_qty="0.5"))
        self.assertIs(partial.order.status, OrderStatus.PARTIAL)
        counts = oms.kill_switch()
        self.assertEqual(counts["demo"], 1)
        self.assertEqual(counts["live"], 0)
        self.assertIs(oms.orders[partial.order.client_order_id].status,
                      OrderStatus.CANCELLED)
        self.assertFalse(oms.live.enabled)


# ---------------------------------------------------------------------------
# 依赖门槛测试：本机缺 pydantic 时明确 skip，不伪装为通过
# ---------------------------------------------------------------------------
@unittest.skipUnless(
    PYDANTIC_AVAILABLE,
    "本机无 pydantic：Function Calling 注册表 / Free Mode 编排的集成未验证",
)
class DependencyGatedIntegrationTests(unittest.TestCase):
    def test_function_registry_matches_19_readonly_contract(self) -> None:
        from backend.app.agents.functions import (
            FORBIDDEN_FUNCTIONS,
            FUNCTION_SPECS,
            GLOBAL_MAX_BYTES,
            to_openai_tools,
        )
        from backend.app.security.input_guard import READ_ONLY_FUNCTIONS

        self.assertEqual(len(FUNCTION_SPECS), 19)
        self.assertEqual(set(FUNCTION_SPECS), set(READ_ONLY_FUNCTIONS))
        self.assertEqual(GLOBAL_MAX_BYTES, 32 * 1024)
        self.assertFalse(FORBIDDEN_FUNCTIONS & set(FUNCTION_SPECS))
        self.assertEqual(FUNCTION_SPECS["get_historical_candles"].limit.hard_items, 200)
        for tool in to_openai_tools():
            self.assertFalse(tool["function"]["parameters"]["additionalProperties"])

    def test_phase2_proposal_hash_maps_into_decision_context(self) -> None:
        """Phase 2 的 int 版本 + proposal_hash 如何桥接到 Phase 4 的 str 字段。

        这里只验证「内容哈希可以承载一致性判定」这一契约，不改动任何一方类型。
        """
        from backend.app.agents.free_mode import compute_proposal_hash

        digest = compute_proposal_hash("test-only proposal text")
        self.assertTrue(digest.startswith("sha256:"))
        self.assertEqual(len(digest), len("sha256:") + 16)
        votes = [
            Vote(
                agent_id=f"bridge-free-{i}",
                tier="free",
                decision="APPROVE",
                approval_version="1",  # int 版本的字符串映射
                proposal_digest=digest,
                model_id="test-only",
            )
            for i in range(5)
        ]
        now = _now()
        ctx = DecisionContext(
            votes=votes,
            approval_version="1",
            snapshot_valid=True,
            data_gate=DataGateResult.ALLOW,
            risk_report=RiskEngine().evaluate(_risk_input()),
            budget_ok=True,
            live_authorized=False,
            signal_not_expired=True,
            mode=Mode.FREE,
            signal=_signal(now),
            account_type=AccountType.DEMO,
            now=now,
        )
        self.assertIs(DecisionEngine().decide(ctx).status, DecisionStatus.BUY)


if __name__ == "__main__":
    unittest.main(verbosity=2)
