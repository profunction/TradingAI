"""确定性数据门禁 Data Gate（Central Data Engine / M03，Phase 1）。

设计依据：docs/DATA_CENTER.md §6（判定矩阵）、§5.5 时钟分级、§5.6 交叉验证、
§6.3 与预算门禁的关系；docs/ARCHITECTURE.md B2。

位置：Decision Engine **之前**的独立硬门。输出 ALLOW / WAIT / BLOCK / CANCEL，
不依赖任何 AI 判断，AI 不可覆盖，Decision Engine 只能消费结果。

纯标准库、无副作用、不联网；同一输入必得同一输出。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from backend.app.data.quality import QualityStatus

UTC = timezone.utc


class GateDecision(str, Enum):
    """Data Gate 四态输出（与 decision.engine.DataGateResult 取值一致）。"""

    ALLOW = "ALLOW"
    WAIT = "WAIT"
    BLOCK = "BLOCK"
    CANCEL = "CANCEL"


class CrossValidation(str, Enum):
    """多源交叉验证结论。"""

    OK = "OK"
    SINGLE_SOURCE = "SINGLE_SOURCE"
    DIVERGENT = "DIVERGENT"
    UNKNOWN = "UNKNOWN"


class ProtectiveAction(str, Enum):
    """不等 AI 投票与预算的保护性动作（MASTER_PROMPT §10 / §6.3）。"""

    TAKE_PROFIT = "TAKE PROFIT"
    STOP_LOSS = "STOP LOSS"
    EMERGENCY_EXIT = "EMERGENCY EXIT"


PROTECTIVE_VALUES: frozenset[str] = frozenset(a.value for a in ProtectiveAction)

# 关键字段命中这些质量态即禁止一切新授权（DATA_CENTER.md §3.2 / §6.1）
BLOCK_QUALITY_STATUSES: frozenset[QualityStatus] = frozenset({
    QualityStatus.STALE, QualityStatus.SUSPECT, QualityStatus.OUTLIER,
    QualityStatus.DIVERGENT, QualityStatus.MISSING, QualityStatus.MALFORMED,
    QualityStatus.UNAVAILABLE, QualityStatus.UNVERIFIED,
})


@dataclass(frozen=True)
class GateThresholds:
    """全部阈值配置化，禁止硬编码在业务分支里。"""

    price_warn_ms: int = 5_000
    price_block_ms: int = 10_000
    book_warn_ms: int = 3_000
    book_block_ms: int = 5_000
    fx_warn_ms: int = 900_000         # 15 min
    fx_block_ms: int = 1_800_000      # 30 min
    clock_warn_ms: int = 250
    clock_suspect_ms: int = 1_000
    clock_block_ms: int = 5_000
    max_spread_pct: float = 0.5
    min_liquidity_usd: float = 10_000.0
    min_sources_for_live: int = 2
    revalidation_threshold_pct: float = 0.3


@dataclass
class GateInput:
    """由程序采集的确定性输入；不含任何 AI 建议或自由文本。"""

    snapshot_id: str = ""
    snapshot_status: str = "OPEN"
    snapshot_valid: bool = False       # payload_digest 校验结果
    account_target: str = "DEMO"       # DEMO / LIVE
    already_authorized: bool = False
    protective_action: str | None = None

    price_age_ms: int | None = None
    orderbook_age_ms: int | None = None
    fx_age_ms: int | None = None
    clock_skew_ms: int = 0

    key_fields: dict[str, QualityStatus] = field(default_factory=dict)
    cross_validation: str = CrossValidation.UNKNOWN.value
    source_count: int = 0
    feed_connected: bool = True
    gap_unfilled: bool = False
    spread_pct: float | None = None
    liquidity_usd: float | None = None
    cross_currency: bool = False
    fx_available: bool = True
    fees_available: bool = True
    price_deviation_pct: float = 0.0
    news_stale: bool = False
    allow_synthetic: bool = False


@dataclass(frozen=True)
class GateResult:
    """Data Gate 输出；reason_codes 可写入 risk_events / data_quality_events。"""

    decision: GateDecision
    reason_codes: tuple[str, ...]
    snapshot_id: str
    evaluated_at: datetime
    allow_new_authorization: bool
    allow_protective_exit: bool
    conservative_exit_only: bool = False
    demo_may_continue: bool = False
    warnings: tuple[str, ...] = ()
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def value(self) -> str:
        return self.decision.value

    def as_dict(self) -> dict[str, Any]:
        """供 check_risk() 与 Decision Engine 消费的紧凑结构。"""
        return {
            "decision": self.decision.value,
            "reason_codes": list(self.reason_codes),
            "snapshot_id": self.snapshot_id,
            "allow_new_authorization": self.allow_new_authorization,
            "allow_protective_exit": self.allow_protective_exit,
            "conservative_exit_only": self.conservative_exit_only,
            "demo_may_continue": self.demo_may_continue,
            "warnings": list(self.warnings),
        }


def as_decision_engine_result(decision: GateDecision):
    """桥接到 backend.app.decision.engine.DataGateResult（延迟 import）。

    data 层不依赖 decision 层；仅在需要构造 DecisionContext 时调用。
    """
    from backend.app.decision.engine import DataGateResult

    return DataGateResult(decision.value)


class DataGate:
    """确定性数据门禁。

    判定优先级：保护性动作例外 → CANCEL → BLOCK → WAIT → ALLOW。
    任何硬条件命中即短路为 BLOCK，不会被后续的软条件降级。
    """

    def __init__(self, thresholds: GateThresholds | None = None) -> None:
        self.thresholds = thresholds or GateThresholds()

    def evaluate(self, inp: GateInput) -> GateResult:
        """执行判定；纯函数，同输入同输出，不读写外部状态。"""
        th = self.thresholds
        now = datetime.now(UTC)
        base = {
            "snapshot_id": inp.snapshot_id,
            "evaluated_at": now,
            "detail": {"account_target": inp.account_target},
        }

        # 1) 保护性动作：止盈 / 止损 / 紧急撤离不等 AI 投票与预算（§6.3）
        if inp.protective_action in PROTECTIVE_VALUES:
            conservative = (not inp.feed_connected) or inp.price_age_ms is None
            return GateResult(
                decision=GateDecision.ALLOW,
                reason_codes=("PROTECTIVE_ACTION_BYPASS_AI_VOTE",),
                allow_new_authorization=False,
                allow_protective_exit=True,
                conservative_exit_only=conservative,
                warnings=(
                    ("RISK_ENGINE_DECIDES_EXIT_ORDER_TYPE",)
                    if conservative else ()
                ),
                **base,
            )

        # 2) CANCEL：已授权后快照失效或现价偏离超阈值（§6.1 / MASTER_PROMPT §8）
        if inp.already_authorized:
            if inp.snapshot_status in ("EXPIRED", "INVALID"):
                return self._result(
                    GateDecision.CANCEL, ("SNAPSHOT_EXPIRED_OR_INVALID",), inp, now
                )
            if inp.price_deviation_pct > th.revalidation_threshold_pct:
                return self._result(
                    GateDecision.CANCEL, ("PRICE_DEVIATION_REVALIDATION",), inp, now
                )

        block: list[str] = []
        wait: list[str] = []

        # 3) 快照硬门
        if not inp.snapshot_id:
            block.append("SNAPSHOT_ID_MISSING")
        if inp.snapshot_status != "FROZEN":
            block.append("SNAPSHOT_NOT_FROZEN")
        if not inp.snapshot_valid:
            block.append("SNAPSHOT_DIGEST_INVALID")

        # 4) 关键字段新鲜度
        self._check_age(
            inp.price_age_ms, th.price_warn_ms, th.price_block_ms,
            "PRICE", block, wait,
        )
        self._check_age(
            inp.orderbook_age_ms, th.book_warn_ms, th.book_block_ms,
            "ORDERBOOK", block, wait,
        )
        if inp.cross_currency or inp.fx_age_ms is not None:
            self._check_age(
                inp.fx_age_ms, th.fx_warn_ms, th.fx_block_ms,
                "FX", block, wait,
            )

        # 5) 时钟偏差（§5.5：<250ms OK，250–1000ms SUSPECT，>1000ms STALE，>5s BLOCK）
        skew = abs(inp.clock_skew_ms)
        if skew > th.clock_block_ms:
            block.append("CLOCK_SKEW_BLOCK")
        elif skew >= th.clock_suspect_ms:
            block.append("CLOCK_STALE_BLOCK")
        elif skew >= th.clock_warn_ms:
            wait.append("CLOCK_SKEW_WAIT")

        # 6) 多源交叉验证
        if inp.cross_validation == CrossValidation.DIVERGENT.value:
            block.append("CROSS_VALIDATION_DIVERGENT")
        elif inp.cross_validation == CrossValidation.SINGLE_SOURCE.value:
            if inp.account_target == "LIVE":
                block.append("LIVE_REQUIRES_TWO_SOURCES")
            else:
                wait.append("SINGLE_SOURCE_DEMO_WAIT")
        if inp.account_target == "LIVE" and inp.source_count < th.min_sources_for_live:
            block.append("LIVE_REQUIRES_TWO_SOURCES")

        # 7) 关键字段质量态
        for field_name, status in sorted(inp.key_fields.items()):
            if status in BLOCK_QUALITY_STATUSES:
                block.append(f"KEY_FIELD_{status.value}_{field_name}")
            elif status is QualityStatus.SYNTHETIC and not inp.allow_synthetic:
                wait.append(f"SYNTHETIC_NEEDS_RULE_{field_name}")
            elif (
                status is QualityStatus.SINGLE_SOURCE
                and inp.account_target == "LIVE"
            ):
                block.append(f"SINGLE_SOURCE_LIVE_{field_name}")

        # 8) 连接 / 缺口 / 流动性与成本
        if not inp.feed_connected:
            block.append("FEED_DISCONNECTED")
        if inp.gap_unfilled:
            block.append("UNFILLED_GAP_IN_DECISION_WINDOW")
        if inp.spread_pct is not None and inp.spread_pct > th.max_spread_pct:
            block.append("SPREAD_EXCEEDS_RISK_LIMIT")
        if inp.liquidity_usd is not None and inp.liquidity_usd < th.min_liquidity_usd:
            block.append("LIQUIDITY_BELOW_MINIMUM")
        if inp.cross_currency and (not inp.fx_available or inp.fx_age_ms is None):
            block.append("FX_RATE_MISSING")
        if not inp.fees_available:
            block.append("FEES_MISSING")
        if inp.news_stale:
            wait.append("NEWS_STALE_WAIT")

        if block:
            return self._result(GateDecision.BLOCK, tuple(sorted(set(block))), inp, now)
        if wait:
            return self._result(GateDecision.WAIT, tuple(sorted(set(wait))), inp, now)
        return self._result(GateDecision.ALLOW, ("ALL_CHECKS_PASSED",), inp, now)

    @staticmethod
    def _check_age(
        age_ms: int | None,
        warn_ms: int,
        block_ms: int,
        label: str,
        block: list[str],
        wait: list[str],
    ) -> None:
        """把某类数据的年龄映射为 BLOCK / WAIT；None 视为缺失（硬阻断）。"""
        if age_ms is None:
            block.append(f"{label}_MISSING")
            return
        if age_ms > block_ms:
            block.append(f"{label}_STALE_BLOCK")
        elif age_ms >= warn_ms:
            wait.append(f"{label}_AGE_WAIT")

    @staticmethod
    def _result(
        decision: GateDecision,
        reasons: tuple[str, ...],
        inp: GateInput,
        now: datetime,
    ) -> GateResult:
        """统一构造结果，避免各处重复设置授权标志。"""
        is_live = inp.account_target == "LIVE"
        return GateResult(
            decision=decision,
            reason_codes=reasons,
            snapshot_id=inp.snapshot_id,
            evaluated_at=now,
            allow_new_authorization=decision is GateDecision.ALLOW,
            allow_protective_exit=False,
            demo_may_continue=decision is GateDecision.WAIT and not is_live,
            warnings=() if decision is GateDecision.ALLOW else (
                "DATA_NOT_FRESH_NO_NEW_AUTHORIZATION",
            ),
            detail={
                "account_target": inp.account_target,
                "blocking_count": len(reasons) if decision is GateDecision.BLOCK else 0,
            },
        )


def describe_matrix() -> list[dict[str, str]]:
    """返回 Data Gate 判定表（供 GUI、部署文档与团队汇报使用）。

    与 evaluate() 的分支一一对应，避免文档与实现漂移。
    """
    return [
        {
            "level": "例外",
            "condition": "止盈 / 止损 / 紧急撤离",
            "action": "不等 AI 投票与预算，直接允许保守退出；出场方式由 Risk Engine 决定",
        },
        {
            "level": "CANCEL",
            "condition": "已授权后快照变 EXPIRED/INVALID，或现价偏离 > 0.3%",
            "action": "撤销 signal，不发单；已发单按风控紧急处理",
        },
        {
            "level": "BLOCK",
            "condition": "无有效 snapshot_id；快照非 FROZEN；digest 不匹配",
            "action": "禁止一切新授权，记录 risk_events，不生成 signal",
        },
        {
            "level": "BLOCK",
            "condition": "关键价格 > 10s；盘口 > 5s；FX > 30min；关键字段缺失",
            "action": "禁止新授权，宁可漏交易",
        },
        {
            "level": "BLOCK",
            "condition": "时钟偏差 > 5s；1–5s 判定 STALE 同样禁止授权",
            "action": "禁止新授权，触发时间同步重校",
        },
        {
            "level": "BLOCK",
            "condition": "交叉验证 DIVERGENT；关键字段 MISSING/MALFORMED/UNAVAILABLE",
            "action": "禁止新授权，隔离待复核",
        },
        {
            "level": "BLOCK",
            "condition": "交易所断线；决策窗口内存在未补齐 GAP；Spread 超限；流动性不足",
            "action": "禁止新授权",
        },
        {
            "level": "BLOCK",
            "condition": "跨币种缺有效 FX；手续费数据缺失；Live 少于 2 个独立源",
            "action": "禁止新授权（净收益不可信 / 单源不允许 Live）",
        },
        {
            "level": "WAIT",
            "condition": "价格 5–10s；盘口 3–5s；FX 15–30min；时钟偏差 250–1000ms",
            "action": "Demo 可继续但需标注，Live 暂停新授权",
        },
        {
            "level": "WAIT",
            "condition": "价格仅单源（Demo）；SYNTHETIC 未获显式规则；新闻 / 情绪轻度过期",
            "action": "等待数据恢复，不授权 Live",
        },
        {
            "level": "ALLOW",
            "condition": "全部关键字段 OK（或显式允许的 SYNTHETIC）、TTL 内、≥2 源一致",
            "action": "进入 AI 投票 / 风控检查；时间偏差 < 250ms、无未补洞",
        },
    ]
