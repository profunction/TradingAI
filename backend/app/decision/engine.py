"""独立决策引擎（Decision Engine）。

核心边界（docs/ARCHITECTURE.md §6）：
- AI 只有投票权，没有任何写权限：votes[] 只是输入事实，本模块不提供修改风险阈值/预算/下单的接口。
- Data Gate 必须是 ALLOW 才可能授权；它不是可被 AI 覆盖的软检查。
- OPA Rego 为声明式策略权威（policy.rego，版本化）；Python 提供同逻辑的确定性回退，
  使云端无 opa 二进制时也能跑真实单测。两者若出现分歧，以 Rego 为准并阻断发布。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from backend.app.strategies.adapter import Signal

POLICY_VERSION = "nightbrew.decision.v1"
PROTECTIVE_ACTIONS = frozenset({"TAKE PROFIT", "STOP LOSS", "EMERGENCY EXIT"})


class DecisionStatus(str, Enum):
    """决策输出的 10 种状态（与 MASTER_PROMPT §10 一致）。"""

    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"
    WAIT = "WAIT"
    NO_TRADE = "NO TRADE"
    BLOCK = "BLOCK"
    CANCEL = "CANCEL"
    TAKE_PROFIT = "TAKE PROFIT"
    STOP_LOSS = "STOP LOSS"
    EMERGENCY_EXIT = "EMERGENCY EXIT"


class DataGateResult(str, Enum):
    """Data Gate 的确定性输出。"""

    ALLOW = "ALLOW"
    WAIT = "WAIT"
    BLOCK = "BLOCK"
    CANCEL = "CANCEL"


class Mode(str, Enum):
    FREE = "FREE"
    HYBRID = "HYBRID"


class AccountType(str, Enum):
    DEMO = "DEMO"
    LIVE = "LIVE"


@dataclass(frozen=True)
class Vote:
    """一次投票记录。AI 只能提交此类只读事实，不能修改策略或阈值。"""

    agent_id: str
    tier: str                 # free | paid
    decision: str             # APPROVE | REJECT
    approval_version: str     # 与方案版本绑定，修改后旧票全部失效
    proposal_digest: str      # 同一版本方案的哈希，防止「同意的是不同方案」
    model_id: str = ""
    round: int = 1


@dataclass(frozen=True)
class RiskVerdict:
    """Risk Engine 的最小契约（duck typing 兼容 risk.engine.RiskReport）。"""

    passed: bool
    violations: tuple[str, ...] = ()
    protective_action: str | None = None


@dataclass
class DecisionContext:
    """决策输入；所有字段都必须由程序产生，不接受 AI 直接写入。"""

    votes: list[Vote]
    approval_version: str
    snapshot_valid: bool
    data_gate: DataGateResult
    risk_report: RiskVerdict
    budget_ok: bool
    live_authorized: bool
    signal_not_expired: bool
    mode: Mode
    signal: Signal | None = None
    account_type: AccountType = AccountType.DEMO
    required_approvers: int = 5
    now: datetime | None = None


@dataclass(frozen=True)
class DecisionResult:
    """决策输出，全部状态均可审计。"""

    status: DecisionStatus
    reason: str
    policy_version: str
    approval_version: str
    evaluated_at: datetime
    data_gate: DataGateResult
    risk_violations: tuple[str, ...] = ()
    evaluation_backend: str = "python-fallback"


def _normalize_risk(report: Any) -> RiskVerdict:
    """把任意符合契约的 RiskReport 规范化；缺少字段时按不通过处理。"""
    if report is None:
        return RiskVerdict(passed=False, violations=("RISK_REPORT_MISSING",))
    return RiskVerdict(
        passed=bool(getattr(report, "passed", False)),
        violations=tuple(getattr(report, "violations", ()) or ()),
        protective_action=getattr(report, "protective_action", None),
    )


def _required_tier(mode: Mode) -> str:
    """Hybrid 由付费层 5/5 决定；Free 由免费层 5/5 决定。"""
    return "paid" if mode is Mode.HYBRID else "free"


class DecisionEngine:
    """确定性决策引擎。默认使用 Python 回退实现，保证无 OPA 二进制也能测试。"""

    def __init__(self, policy_path: str | Path | None = None) -> None:
        self.policy_path = (
            Path(policy_path) if policy_path else Path(__file__).with_name("policy.rego")
        )

    # ---------- 主入口 ----------
    def decide(self, ctx: DecisionContext) -> DecisionResult:
        """按策略门槛输出唯一状态；任何不满足条件都返回保守状态。"""
        now = ctx.now or datetime.now(timezone.utc)
        risk = _normalize_risk(ctx.risk_report)

        def result(
            status: DecisionStatus, reason: str, backend: str = "python-fallback"
        ) -> DecisionResult:
            return DecisionResult(
                status=status,
                reason=reason,
                policy_version=POLICY_VERSION,
                approval_version=ctx.approval_version,
                evaluated_at=now,
                data_gate=ctx.data_gate,
                risk_violations=risk.violations,
                evaluation_backend=backend,
            )

        # 1. 保护性动作不等待 AI 投票；CANCEL 是彻底撤销，仍优先。
        if ctx.data_gate is DataGateResult.CANCEL:
            return result(DecisionStatus.CANCEL, "DATA_GATE_CANCEL")
        if risk.protective_action in PROTECTIVE_ACTIONS:
            return result(DecisionStatus(risk.protective_action), "RISK_PROTECTIVE_ACTION")

        # 2. Data Gate 是硬前置门：AI 投票无论如何都不能覆盖。
        if ctx.data_gate is DataGateResult.BLOCK:
            return result(DecisionStatus.BLOCK, "DATA_GATE_BLOCK")
        if ctx.data_gate is DataGateResult.WAIT:
            return result(DecisionStatus.WAIT, "DATA_GATE_WAIT")

        # 3. 风险与数据有效性。
        if not risk.passed:
            return result(DecisionStatus.BLOCK, "RISK_CHECK_FAILED")
        if not ctx.snapshot_valid:
            return result(DecisionStatus.BLOCK, "SNAPSHOT_INVALID")

        # 4. 方案过期 / 审批版本失效。
        if ctx.signal is None or not ctx.signal_not_expired or ctx.signal.is_expired(ctx.now):
            return result(DecisionStatus.CANCEL, "SIGNAL_EXPIRED")

        # 5. Live 授权与预算。
        if ctx.account_type is AccountType.LIVE and not ctx.live_authorized:
            return result(DecisionStatus.BLOCK, "LIVE_NOT_AUTHORIZED")
        if not ctx.budget_ok:
            return result(DecisionStatus.BLOCK, "BUDGET_EXHAUSTED")

        # 6. 全员一致门槛。
        tier = _required_tier(ctx.mode)
        relevant = [vote for vote in ctx.votes if vote.tier == tier]
        if len({vote.agent_id for vote in relevant}) != len(relevant):
            return result(DecisionStatus.BLOCK, "DUPLICATE_AGENT_VOTES")
        stale = [vote for vote in relevant if vote.approval_version != ctx.approval_version]
        if stale:
            return result(DecisionStatus.BLOCK, "STALE_APPROVAL")
        if len(relevant) < ctx.required_approvers:
            return result(DecisionStatus.WAIT, "VOTES_INCOMPLETE")
        if any(vote.decision != "APPROVE" for vote in relevant):
            return result(DecisionStatus.NO_TRADE, "NOT_UNANIMOUS")
        if len({vote.proposal_digest for vote in relevant}) != 1:
            return result(DecisionStatus.BLOCK, "PROPOSAL_VERSION_DIVERGENCE")

        # 7. 最终方向由信号决定；HOLD 不产生任何交易授权。
        if ctx.signal.direction.value == "HOLD":
            return result(DecisionStatus.HOLD, "SIGNAL_HOLD")
        direction = (
            DecisionStatus.BUY if ctx.signal.direction.value == "BUY" else DecisionStatus.SELL
        )
        return result(direction, "ALL_CONDITIONS_MET")

    # ---------- 可选 OPA 评估（Phase 6 目标电脑验证） ----------
    def opa_available(self) -> bool:
        """仅报告 opa 二进制是否可见，不假装已执行策略。"""
        return shutil.which("opa") is not None

    def evaluate_with_opa(self, ctx: DecisionContext) -> DecisionResult:
        """调用本机 opa 二进制评估 Rego；不可用或未安装时明确失败，禁止静默回退。"""
        if not self.opa_available():
            raise RuntimeError("OPA 二进制不可用；请显式使用 Python 回退，或在目标电脑安装 OPA")
        if not self.policy_path.is_file():
            raise FileNotFoundError(self.policy_path)
        payload = {
            "votes": [
                {
                    "agent_id": v.agent_id,
                    "tier": v.tier,
                    "decision": v.decision,
                    "approval_version": v.approval_version,
                    "proposal_digest": v.proposal_digest,
                }
                for v in ctx.votes
            ],
            "approval_version": ctx.approval_version,
            "snapshot_valid": ctx.snapshot_valid,
            "data_gate": ctx.data_gate.value,
            "risk_passed": _normalize_risk(ctx.risk_report).passed,
            "protective_action": _normalize_risk(ctx.risk_report).protective_action,
            "budget_ok": ctx.budget_ok,
            "live_authorized": ctx.live_authorized,
            "signal_not_expired": ctx.signal_not_expired,
            "mode": ctx.mode.value,
            "account_type": ctx.account_type.value,
            "direction": ctx.signal.direction.value if ctx.signal else "HOLD",
            "required_approvers": ctx.required_approvers,
        }
        completed = subprocess.run(
            [
                "opa", "eval",
                "--data", str(self.policy_path),
                "--input", "-",
                f"data.nightbrew.decision.v1.result",
            ],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=False,
            timeout=10,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"OPA 评估失败: {completed.stderr.strip()[:200]}")
        # 解析 OPA 的 JSON 输出并保留状态；格式不符时明确失败。
        output = json.loads(completed.stdout)
        expressions = output.get("result", [])
        if not expressions:
            raise RuntimeError("OPA 未返回结果")
        binding = expressions[0].get("expressions", [{}])[0].get("value", {})
        status = binding.get("status")
        if status not in {item.value for item in DecisionStatus}:
            raise RuntimeError(f"OPA 返回未知状态: {status}")
        base = self.decide(ctx)
        return DecisionResult(
            status=DecisionStatus(status),
            reason=str(binding.get("reason", "")),
            policy_version=POLICY_VERSION,
            approval_version=ctx.approval_version,
            evaluated_at=base.evaluated_at,
            data_gate=ctx.data_gate,
            risk_violations=base.risk_violations,
            evaluation_backend="opa",
        )


__all__ = [
    "POLICY_VERSION", "DecisionStatus", "DataGateResult", "Mode", "AccountType",
    "Vote", "RiskVerdict", "DecisionContext", "DecisionResult", "DecisionEngine",
]
