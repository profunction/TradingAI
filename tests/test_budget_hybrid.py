"""Phase 3 单测：预算并发 / 预警 / 上限、Hybrid 5/5 门槛、数据错误覆盖投票、
Free 模式成本恒为 0、无自动降级。

全部使用 fake 账本与 fake 模型，不调用真实付费 API、不下载模型、不安装依赖。
Phase 2 接口尚未落盘，本测试只按约定接口（EvidencePackage / AgentProfile）做契约假设。
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from backend.app.budget.controller import (
    BudgetController,
    BudgetLimits,
    BudgetScope,
    InMemoryBudgetLedger,
)
from backend.app.budget.rate_cards import (
    InMemoryRateCardRepository,
    RateCard,
    TokenUsage,
    UsageRecord,
    aggregate_costs,
    calculate_cost,
    free_cost,
)
from backend.app.llm.cloud_adapter import Completion
from backend.app.llm.evidence_pack import (
    EvidencePackage,
    EvidencePackBuilder,
    PackLimits,
    PackedEvidence,
)
from backend.app.llm.hybrid_review import (
    EXPECTED_PAID_AGENTS,
    HybridReviewOrchestrator,
    Proposal,
    VerdictStatus,
)

NOW = datetime(2026, 11, 30, 9, 45, tzinfo=timezone.utc)
FINAL_PAYLOAD = {
    "symbol": "BTC/USDT",
    "side": "BUY",
    "entry": "50000",
    "stop_loss": "49500",
    "take_profit": "51000",
    "position_size": "0.01",
}


def make_controller(
    *, daily: str = "0.50", monthly: str = "15.00", per_meeting: str = "1.00",
    alerts: list | None = None,
) -> tuple[BudgetController, InMemoryBudgetLedger]:
    limits = BudgetLimits(
        monthly_sgd=Decimal(monthly),
        daily_sgd=Decimal(daily),
        per_meeting_sgd=Decimal(per_meeting),
        alert_threshold=Decimal("0.80"),
    )
    ledger = InMemoryBudgetLedger()
    def record_alert(scope: str, msg: str) -> None:
        if alerts is not None:
            alerts.append((scope, msg))

    controller = BudgetController(ledger, limits, on_alert=record_alert)
    return controller, ledger


def day_start(now: datetime = NOW) -> datetime:
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def make_rate_card(
    effective_from: datetime,
    input_rate: str = "1.00000000",
    output_rate: str = "2.00000000",
    reasoning_rate: str | None = None,
) -> RateCard:
    return RateCard(
        provider="openai",
        model_id="openai/gpt-4o-mini",
        effective_from=effective_from,
        input_per_1m_sgd=Decimal(input_rate),
        output_per_1m_sgd=Decimal(output_rate),
        cached_input_per_1m_sgd=Decimal("0.10000000"),
        reasoning_per_1m_sgd=Decimal(reasoning_rate) if reasoning_rate else None,
        source_url="https://example.invalid/rates",  # 测试占位，非真实来源
        verified_by="test",
        verified_at=effective_from + timedelta(minutes=1),
    )


class FakeReviewer:
    """可控的付费 AI 替身；不发起任何网络请求。"""

    def __init__(
        self,
        model_id: str,
        decision: str = "AGREE",
        approval_version: int | None = None,
        proposal_hash: str | None = None,
        data_ok: bool = True,
        risk_ok: bool = True,
        dissent: str = "",
    ) -> None:
        self.model_id = model_id
        self.decision = decision
        self.approval_version = approval_version
        self.proposal_hash = proposal_hash
        self.data_ok = data_ok
        self.risk_ok = risk_ok
        self.dissent = dissent
        self.calls = 0

    @property
    def provider(self) -> str:
        return "fake"

    def complete(
        self,
        prompt: str,
        *,
        session_id: str,
        agent_id: str,
        mode: str,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        cached_tokens_hint: int = 0,
    ) -> Completion:
        self.calls += 1
        assert mode == "HYBRID"
        payload = {
            "decision": self.decision,
            "approval_version": self.approval_version or 0,
            "proposal_hash": self.proposal_hash or "",
            "data_integrity_ok": self.data_ok,
            "risk_ok": self.risk_ok,
            "rationale": "fake reviewer output",
            "dissent": self.dissent,
        }
        return Completion(
            text="```json\n" + json.dumps(payload) + "\n```",
            usage=TokenUsage(input_tokens=100, output_tokens=50, api_calls=1),
            model_id=self.model_id,
            provider="fake",
            latency_ms=1,
        )


def make_packed() -> PackedEvidence:
    package = EvidencePackage(
        snapshot_id="SNP-20261130T094500000Z-HYB-0001",
        as_of_ts=NOW,
        symbol="BTC/USDT",
        exchange="OKX",
        market_summary={"price": "50000", "bid": "49999", "ask": "50001", "data_age_ms": 42},
        indicators={"rsi14": 55.2},
        strategy={"name": "trend"},
        risk_metrics={"max_dd_limit": 0.05},
        supporting_evidence=[{"text": "support"}],
        dissent=[{"text": "bearish divergence"}],
        candles=[{"time": NOW.isoformat(), "open": "1", "high": "2", "low": "0.5",
                 "close": "1.5", "volume": "10", "is_closed": True} for _ in range(20)],
        news=[{"source": "official", "headline": "news", "published_at": NOW.isoformat()}
              for _ in range(12)],
        debate_messages=[{"round": 1, "from_agent": "a", "content": "text", "is_dissent": i == 0,
                          "citations": []} for i in range(10)],
        quality_flags=["OK"],
        data_gate="ALLOW",
    )
    return EvidencePackBuilder().build(package)


def test_concurrent_reserve_never_overspends() -> None:
    """12 个并发请求各预留 S$0.15，日预算 S$0.50：最多只能成功 3 次。"""
    controller, ledger = make_controller()
    assert controller.start_meeting("session-concurrent", "HYBRID").allowed

    def attempt(index: int):
        return controller.reserve_call(
            Decimal("0.15"), "session-concurrent", f"agent-{index}", "HYBRID", NOW
        )

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(attempt, range(12)))

    approved = [r for r in results if r.allowed]
    assert len(approved) <= 3
    snapshot = ledger.snapshot(BudgetScope.DAY, day_start(), "HYBRID")
    assert snapshot.reserved <= Decimal("0.50000000")
    assert snapshot.remaining >= Decimal("0")


def test_alert_at_80_percent_utilization() -> None:
    """预留 S$0.41 / S$0.50 = 82%，必须触发预警。"""
    alerts: list[tuple[str, str]] = []
    controller, _ = make_controller(alerts=alerts)
    controller.start_meeting("session-alert", "HYBRID", NOW)
    result = controller.reserve_call(Decimal("0.41"), "session-alert", "a1", "HYBRID", NOW)

    assert result.allowed
    assert any("使用率" in message for _, message in alerts)


def test_budget_limit_rejects_new_call() -> None:
    controller, _ = make_controller(daily="0.50")
    controller.start_meeting("session-limit", "HYBRID", NOW)
    first = controller.reserve_call(Decimal("0.30"), "session-limit", "a1", "HYBRID", NOW)
    second = controller.reserve_call(Decimal("0.30"), "session-limit", "a2", "HYBRID", NOW)

    assert first.allowed
    assert not second.allowed
    assert "上限" in second.reason


def test_hybrid_requires_five_unanimous_same_version() -> None:
    """5/5 必须同时匹配 int approval_version 与 str proposal_hash。"""
    proposal = Proposal(FINAL_PAYLOAD, approval_version=1)
    packed = make_packed()
    controller, _ = make_controller()

    unanimous = [
        FakeReviewer(f"model-{i}", approval_version=proposal.approval_version,
                     proposal_hash=proposal.proposal_hash)
        for i in range(5)
    ]
    verdict = HybridReviewOrchestrator(unanimous, "s-ok", controller, max_rounds=3).review(
        packed, {"free_layer": "draft"}, data_gate="ALLOW", risk_passed=True,
        snapshot_valid=True, final_payload=FINAL_PAYLOAD, approval_version=1,
    )
    assert verdict.status == VerdictStatus.APPROVED
    assert verdict.agree_count == EXPECTED_PAID_AGENTS
    assert verdict.approval_version == 1
    assert verdict.proposal_hash == proposal.proposal_hash
    assert verdict.proposal_hash.startswith("sha256:")

    split = [
        FakeReviewer(f"model-{i}", approval_version=proposal.approval_version,
                     proposal_hash=proposal.proposal_hash)
        for i in range(4)
    ]
    split.append(FakeReviewer(
        "model-4", decision="DISAGREE", approval_version=proposal.approval_version,
        proposal_hash=proposal.proposal_hash, dissent="反对：流深度不足",
    ))
    verdict2 = HybridReviewOrchestrator(split, "s-split", controller, max_rounds=3).review(
        packed, {"free_layer": "draft"}, data_gate="ALLOW", risk_passed=True,
        snapshot_valid=True, final_payload=FINAL_PAYLOAD, approval_version=1,
    )
    assert verdict2.status in {VerdictStatus.WAIT, VerdictStatus.NO_TRADE}
    assert verdict2.agree_count == 4
    assert any("流深度不足" in d for d in verdict2.dissents)


def test_hybrid_rejects_matching_hash_but_wrong_version() -> None:
    """哈希一致但 int 版本号不同也必须拒绝，防止旧版本审批被复用。"""
    proposal = Proposal(FINAL_PAYLOAD, approval_version=2)
    packed = make_packed()
    controller, _ = make_controller()
    reviewers = [
        FakeReviewer(f"model-{i}", approval_version=1, proposal_hash=proposal.proposal_hash)
        for i in range(5)
    ]
    verdict = HybridReviewOrchestrator(reviewers, "s-old", controller).review(
        packed, {}, data_gate="ALLOW", risk_passed=True, snapshot_valid=True,
        final_payload=FINAL_PAYLOAD, approval_version=2,
    )
    assert verdict.status != VerdictStatus.APPROVED
    assert verdict.agree_count == 0


def test_hybrid_rejects_matching_version_but_wrong_hash() -> None:
    """版本号一致但内容哈希不同也必须拒绝，防止同一版本下批准不同方案。"""
    proposal = Proposal(FINAL_PAYLOAD, approval_version=1)
    packed = make_packed()
    controller, _ = make_controller()
    reviewers = [
        FakeReviewer(f"model-{i}", approval_version=1, proposal_hash="sha256:0000000000000000")
        for i in range(5)
    ]
    verdict = HybridReviewOrchestrator(reviewers, "s-hash", controller).review(
        packed, {}, data_gate="ALLOW", risk_passed=True, snapshot_valid=True,
        final_payload=FINAL_PAYLOAD, approval_version=1,
    )
    assert verdict.status != VerdictStatus.APPROVED
    assert verdict.agree_count == 0


def test_data_error_or_risk_violation_overrides_votes() -> None:
    proposal = Proposal(FINAL_PAYLOAD, approval_version=1)
    packed = make_packed()
    controller, _ = make_controller()
    reviewers = [
        FakeReviewer(f"model-{i}", approval_version=proposal.approval_version,
                     proposal_hash=proposal.proposal_hash)
        for i in range(5)
    ]

    verdict = HybridReviewOrchestrator(reviewers, "s-block", controller).review(
        packed, {"free_layer": "draft"}, data_gate="BLOCK", risk_passed=True,
        snapshot_valid=True, final_payload=FINAL_PAYLOAD, approval_version=1,
    )
    assert verdict.status == VerdictStatus.BLOCK
    assert all(reviewer.calls == 0 for reviewer in reviewers), "数据错误时不应消耗付费预算"

    risk_reviewers = [
        FakeReviewer(f"risk-{i}", approval_version=proposal.approval_version,
                     proposal_hash=proposal.proposal_hash)
        for i in range(5)
    ]
    verdict2 = HybridReviewOrchestrator(risk_reviewers, "s-risk", controller).review(
        packed, {"free_layer": "draft"}, data_gate="ALLOW", risk_passed=False,
        snapshot_valid=True, final_payload=FINAL_PAYLOAD, approval_version=1,
    )
    assert verdict2.status == VerdictStatus.BLOCK


def test_reviewer_data_integrity_failure_blocks_despite_agreement() -> None:
    proposal = Proposal(FINAL_PAYLOAD, approval_version=1)
    packed = make_packed()
    controller, _ = make_controller()
    reviewers = [
        FakeReviewer(f"model-{i}", approval_version=proposal.approval_version,
                     proposal_hash=proposal.proposal_hash, data_ok=(i != 2))
        for i in range(5)
    ]
    verdict = HybridReviewOrchestrator(reviewers, "s-integrity", controller).review(
        packed, {"free_layer": "draft"}, data_gate="ALLOW", risk_passed=True,
        snapshot_valid=True, final_payload=FINAL_PAYLOAD, approval_version=1,
    )
    assert verdict.status == VerdictStatus.BLOCK


def test_free_mode_has_zero_api_cost() -> None:
    controller, _ = make_controller()
    denied = controller.reserve_call(Decimal("0.10"), "free-session", "free-qwen", "FREE", NOW)
    assert not denied.allowed
    assert "FREE" in denied.reason
    assert free_cost().total == Decimal("0")

    records = [
        UsageRecord(
            called_at=NOW, session_id="free-session", agent_id="free-qwen",
            provider="ollama", model_id="qwen", usage=TokenUsage(input_tokens=500, api_calls=1),
            actual_cost=Decimal("0"), estimated_cost=Decimal("0"), mode="FREE",
        )
    ]
    summary = aggregate_costs(records, controller.limits, now=NOW)
    assert summary.daily_cost == Decimal("0")
    assert summary.free_mode_violations == 0

    bad = [
        UsageRecord(
            called_at=NOW, session_id="free-session", agent_id="free-qwen",
            provider="openai", model_id="gpt", usage=TokenUsage(input_tokens=10, api_calls=1),
            actual_cost=Decimal("0.01"), estimated_cost=Decimal("0.01"), mode="FREE",
        )
    ]
    assert aggregate_costs(bad, controller.limits, now=NOW).free_mode_violations == 1


def test_no_auto_downgrade_when_budget_exhausted() -> None:
    controller, _ = make_controller(daily="0.50")
    controller.start_meeting("s-exhaust", "HYBRID", NOW)
    reservation = controller.reserve_call(Decimal("0.50"), "s-exhaust", "a", "HYBRID", NOW)
    assert reservation.allowed and reservation.reservation_id
    controller.commit(reservation.reservation_id, Decimal("0.50"), NOW)

    effect = controller.authorization_effect("HYBRID", "LIVE")
    assert effect.paid_calls_allowed is False
    assert effect.new_authorizations_paused is True
    assert effect.free_monitoring_allowed is True
    assert effect.risk_exits_allowed is True
    assert effect.auto_downgrade_allowed is False

    ok, _reason = controller.request_mode_change("HYBRID_LIVE", "FREE_LIVE", False, "LIVE")
    assert ok is False


def test_rate_card_effective_time_and_reasoning_fallback() -> None:
    repo = InMemoryRateCardRepository()
    repo.add(make_rate_card(NOW - timedelta(days=1), input_rate="1.00000000"))
    repo.add(make_rate_card(NOW - timedelta(hours=1), input_rate="4.00000000"))
    card = repo.get_effective("openai", "openai/gpt-4o-mini", NOW)
    assert card.input_per_1m_sgd == Decimal("4.00000000")

    usage = TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000,
                       cached_tokens=1_000_000, reasoning_tokens=1_000_000, api_calls=1)
    cost = calculate_cost(usage, card)
    # reasoning 未单独定价时按 output 费率：4(input) + 2(output) + 0.1(cached) + 2(reasoning) = 8.1
    assert cost.total == Decimal("8.10000000")


def test_evidence_pack_limits_and_dissent_preserved() -> None:
    packed = make_packed()
    assert len(packed.payload["candles"]) <= 12
    assert len(packed.payload["news"]) <= 5
    assert len(packed.payload["debate"]) <= 6
    assert packed.payload["data_gate"] == "ALLOW"
    assert any("bearish" in str(item) for item in packed.payload["dissent"])
    assert packed.token_estimate < 10000

    delta = EvidencePackBuilder(PackLimits(token_budget=80)).build(
        EvidencePackage(
            snapshot_id=packed.payload["snapshot_id"],
            as_of_ts=NOW, symbol="BTC/USDT", exchange="OKX",
            market_summary={"price": "1"}, indicators={}, strategy={}, risk_metrics={},
            dissent=[{"text": "反对"}], quality_flags=["OK"], data_gate="ALLOW",
        ),
        previous_digest=packed.digest,
        previous_payload=packed.payload,
    )
    assert delta.is_delta
    assert delta.payload["_delta_from"] == packed.digest
    assert delta.payload["dissent"]
