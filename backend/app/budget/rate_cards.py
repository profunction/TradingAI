"""模型费率与实际成本计算（Phase 3）。

依据 docs/METRICS.md §2：
  actual_cost = input/1e6*input_rate + output/1e6*output_rate
              + cached/1e6*cached_rate + reasoning/1e6*coalesce(reasoning_rate, output_rate)

硬约束：
- 禁止硬编码永久 API 价格；费率只能来自 model_rate_cards 且带生效时间与核验信息。
- 缺少有效费率卡时抛 RateCardMissing，不得回退到默认值或估算价。
- 本模块不读取密钥、不调用任何外部 API。
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from backend.app.budget.controller import ZERO, money, utcnow

ONE_MILLION = Decimal("1000000")


class RateCardMissing(RuntimeError):
    """调用时点找不到生效费率卡：必须停止调用，不得猜价格。"""


@dataclass(frozen=True)
class TokenUsage:
    """四类 token 计数；cached_tokens 与 input_tokens 分开计费，避免重复计费。"""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    api_calls: int = 1
    data_query_count: int = 0

    def validated(self) -> TokenUsage:
        for name in (
            "input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens",
            "api_calls", "data_query_count",
        ):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} 不能为负数")
        return self


@dataclass(frozen=True)
class RateCard:
    """对应 model_rate_cards 表的一行有效费率。"""

    provider: str
    model_id: str
    effective_from: datetime
    input_per_1m_sgd: Decimal
    output_per_1m_sgd: Decimal
    cached_input_per_1m_sgd: Decimal
    reasoning_per_1m_sgd: Decimal | None  # None 表示按 output 费率计费
    source_url: str
    verified_by: str
    verified_at: datetime
    currency: str = "SGD"
    fx_rate_to_sgd: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        if not self.source_url or not self.verified_by:
            raise ValueError("费率卡必须记录 source_url 与 verified_by")
        if not self.verified_at or self.effective_from > self.verified_at:
            raise ValueError("费率卡核验时间与生效时间异常")


@dataclass(frozen=True)
class CostBreakdown:
    """一次调用的成本拆分（单位 SGD，8 位小数）。"""

    input_cost: Decimal
    output_cost: Decimal
    cached_cost: Decimal
    reasoning_cost: Decimal
    total: Decimal
    currency: str = "SGD"
    rate_card_verified_at: datetime | None = None


@dataclass(frozen=True)
class UsageRecord:
    """已完成的 API 调用记录，用于日/月/会议成本汇总。"""

    called_at: datetime
    session_id: str
    agent_id: str
    provider: str
    model_id: str
    usage: TokenUsage
    actual_cost: Decimal
    estimated_cost: Decimal
    mode: str
    call_status: str = "OK"


class RateCardRepository(Protocol):
    def get_effective(
        self, provider: str, model_id: str, called_at: datetime
    ) -> RateCard: ...


class InMemoryRateCardRepository:
    """单测用费率仓库；无内置价格表。"""

    def __init__(self) -> None:
        self._cards: list[RateCard] = []
        self._lock = threading.RLock()

    def add(self, card: RateCard) -> None:
        with self._lock:
            self._cards.append(card)

    def get_effective(
        self, provider: str, model_id: str, called_at: datetime
    ) -> RateCard:
        with self._lock:
            candidates = [
                card for card in self._cards
                if card.provider == provider
                and card.model_id == model_id
                and card.effective_from <= called_at
            ]
        if not candidates:
            raise RateCardMissing(f"{provider}/{model_id} 在 {called_at.isoformat()} 无生效费率卡")
        return max(candidates, key=lambda card: card.effective_from)


class DatabaseRateCardRepository:
    """生产费率仓库：按 effective_from 取调用时点之前最新一条。"""

    def __init__(self, connection_factory) -> None:  # type: ignore[no-untyped-def]
        self._connection_factory = connection_factory

    def get_effective(
        self, provider: str, model_id: str, called_at: datetime
    ) -> RateCard:
        conn = self._connection_factory()
        try:
            with conn.cursor() as cur:  # type: ignore[attr-defined]
                cur.execute(
                    """SELECT provider, model_id, effective_from, input_per_1m_sgd,
                              output_per_1m_sgd, cached_input_per_1m_sgd,
                              reasoning_per_1m_sgd, source_url, verified_by, verified_at
                       FROM model_rate_cards
                       WHERE provider=%s AND model_id=%s AND effective_from <= %s
                       ORDER BY effective_from DESC LIMIT 1""",
                    (provider, model_id, called_at),
                )
                row = cur.fetchone()
        finally:
            conn.close()  # type: ignore[attr-defined]
        if row is None:
            raise RateCardMissing(f"{provider}/{model_id} 在 {called_at.isoformat()} 无生效费率卡")
        return RateCard(
            provider=row[0],
            model_id=row[1],
            effective_from=row[2],
            input_per_1m_sgd=money(row[3]),
            output_per_1m_sgd=money(row[4]),
            cached_input_per_1m_sgd=money(row[5]),
            reasoning_per_1m_sgd=money(row[6]) if row[6] is not None else None,
            source_url=row[7],
            verified_by=row[8],
            verified_at=row[9],
        )


def calculate_cost(usage: TokenUsage, card: RateCard) -> CostBreakdown:
    """按 METRICS.md §2 公式计算实际成本；reasoning 未单列时按 output 计费。"""
    usage = usage.validated()
    reasoning_rate = (
        card.reasoning_per_1m_sgd
        if card.reasoning_per_1m_sgd is not None
        else card.output_per_1m_sgd
    )
    fx = card.fx_rate_to_sgd if card.fx_rate_to_sgd > ZERO else Decimal("1")
    input_cost = (Decimal(usage.input_tokens) / ONE_MILLION) * card.input_per_1m_sgd * fx
    output_cost = (Decimal(usage.output_tokens) / ONE_MILLION) * card.output_per_1m_sgd * fx
    cached_cost = (
        (Decimal(usage.cached_tokens) / ONE_MILLION) * card.cached_input_per_1m_sgd * fx
    )
    reasoning_cost = (
        (Decimal(usage.reasoning_tokens) / ONE_MILLION) * reasoning_rate * fx
    )
    parts = [input_cost, output_cost, cached_cost, reasoning_cost]
    quantized = [money(part) for part in parts]
    return CostBreakdown(
        input_cost=quantized[0],
        output_cost=quantized[1],
        cached_cost=quantized[2],
        reasoning_cost=quantized[3],
        total=money(sum(quantized, ZERO)),
        currency=card.currency,
        rate_card_verified_at=card.verified_at,
    )


def estimate_cost(hint: TokenUsage, card: RateCard) -> Decimal:
    """调用前预留用上界估算；与 calculate_cost 使用同一费率卡与公式。"""
    return calculate_cost(hint, card).total


def free_cost() -> CostBreakdown:
    """免费 AI（Ollama）成本恒为 0；token 仍单独记录。"""
    zero = money(0)
    return CostBreakdown(zero, zero, zero, zero, zero)


def utilization(cost: Decimal, limit: Decimal) -> Decimal:
    """预算使用率；limit<=0 视为 100%，防止除零。"""
    if limit <= ZERO:
        return Decimal("1")
    return money(cost) / money(limit)


@dataclass(frozen=True)
class CostSummary:
    daily_cost: Decimal
    monthly_cost: Decimal
    meeting_costs: dict[str, Decimal]
    total_tokens: TokenUsage
    daily_utilization: Decimal
    monthly_utilization: Decimal
    free_mode_violations: int


def aggregate_costs(
    records: Sequence[UsageRecord],
    limits: object,
    now: datetime | None = None,
) -> CostSummary:
    """按 UTC 日/月/会议汇总成本，并校验 Free 模式成本恒为 0。"""
    now = now or utcnow()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    daily = ZERO
    monthly = ZERO
    meetings: dict[str, Decimal] = {}
    total = TokenUsage()
    violations = 0

    for record in records:
        cost = money(record.actual_cost)
        if record.mode == "FREE" and (cost > ZERO or record.usage.input_tokens > 0
                                      and record.provider != "ollama"):
            violations += 1
        if record.called_at >= day_start and record.provider != "ollama":
            daily += cost
        if record.called_at >= month_start and record.provider != "ollama":
            monthly += cost
        meetings[record.session_id] = meetings.get(record.session_id, ZERO) + cost
        total = TokenUsage(
            input_tokens=total.input_tokens + record.usage.input_tokens,
            output_tokens=total.output_tokens + record.usage.output_tokens,
            cached_tokens=total.cached_tokens + record.usage.cached_tokens,
            reasoning_tokens=total.reasoning_tokens + record.usage.reasoning_tokens,
            api_calls=total.api_calls + record.usage.api_calls,
            data_query_count=total.data_query_count + record.usage.data_query_count,
        )

    return CostSummary(
        daily_cost=money(daily),
        monthly_cost=money(monthly),
        meeting_costs={k: money(v) for k, v in meetings.items()},
        total_tokens=total,
        daily_utilization=utilization(daily, money(getattr(limits, "daily_sgd", "0.50"))),
        monthly_utilization=utilization(monthly, money(getattr(limits, "monthly_sgd", "15.00"))),
        free_mode_violations=violations,
    )
