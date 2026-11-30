"""Free Mode 六阶段研究流程（ARCHITECTURE.md §5）。

核心规则：
1. 阶段 1 的 Agent 签名里没有 peer_outputs，数据结构上无法看到他人输出。
2. 反对意见写入 dissent[]，永不丢弃。
3. 只有 5/5 且同一 approval_version + proposal_hash 才 APPROVED。
4. 方案被修订则 approval_version+1，旧审批立即失效。
5. Data Gate 在调用任何 Agent 前执行；BLOCK 时 AI 不可覆盖。
6. 一次事件触发一次 run()，不循环调用 LLM；辩论最多 3 轮。
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Protocol, TypedDict

from backend.app.agents.base import (
    BaseAgent,
    DebateOutput,
    Stage,
    StageRecord,
    Vote,
)
from backend.app.agents.evidence import EvidencePackage


@dataclass(frozen=True)
class DataGateResult:
    """来自数据中心的前置硬门判定；AI 不能覆盖。"""

    status: Literal["ALLOW", "BLOCK", "WAIT"]
    reasons: tuple[str, ...] = ()


class DataGate(Protocol):
    def evaluate(self, snapshot_id: str, data_version: str) -> DataGateResult: ...


@dataclass(frozen=True)
class StaticDataGate:
    """用于测试与明确降级的静态门；生产应由 Central Data Engine 实现。"""

    result: DataGateResult

    def evaluate(self, snapshot_id: str, data_version: str) -> DataGateResult:
        return self.result


@dataclass(frozen=True)
class ResearchRequest:
    snapshot_id: str
    data_version: str
    symbol: str
    evidence: EvidencePackage


@dataclass
class ResearchSession:
    """一次研究会话的可变状态；阶段函数按顺序修改它。"""

    request: ResearchRequest
    records: list[StageRecord] = field(default_factory=list)
    isolated: dict[str, str] = field(default_factory=dict)
    peer: dict[str, str] = field(default_factory=dict)
    cross: dict[str, str] = field(default_factory=dict)
    debate: dict[str, DebateOutput] = field(default_factory=dict)
    revised: dict[str, str] = field(default_factory=dict)
    votes: list[Vote] = field(default_factory=list)
    dissent: list[str] = field(default_factory=list)
    approval_version: int = 1
    proposal_hash: str = ""
    rounds: int = 0
    gate: DataGateResult | None = None
    status: str = "PENDING"
    reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ResearchResult:
    status: Literal["APPROVED", "WAIT", "NO_TRADE", "BLOCK"]
    approval_version: int
    proposal_hash: str
    rounds: int
    votes: tuple[Vote, ...]
    records: tuple[StageRecord, ...]
    dissent: tuple[str, ...]
    reasons: tuple[str, ...]


def compute_proposal_hash(text: str) -> str:
    """方案指纹；方案一旦修改，旧版本的所有审批失效。"""
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]}"


def _proposal_text(mapping: Mapping[str, str]) -> str:
    return "\n".join(f"{key}:{value}" for key, value in sorted(mapping.items()))


class FreeModeFlow:
    """Pure-Python 编排器：CI 无 langgraph 也能用 MockModel 完整运行。"""

    def __init__(
        self,
        agents: Sequence[BaseAgent],
        data_gate: DataGate,
        max_rounds: int = 3,
    ) -> None:
        if len(agents) != 5:
            raise ValueError("Free Mode 必须恰好 5 个 Agent")
        agent_ids = [agent.profile.agent_id for agent in agents]
        if len(set(agent_ids)) != 5:
            raise ValueError("Agent ID 必须唯一")
        if not 1 <= max_rounds <= 3:
            raise ValueError("辩论轮数必须在 1-3 之间")
        self.agents = tuple(agents)
        self.data_gate = data_gate
        self.max_rounds = max_rounds

    def new_session(self, request: ResearchRequest) -> ResearchSession:
        return ResearchSession(request=request)

    def _record(
        self,
        session: ResearchSession,
        agent: BaseAgent,
        stage: Stage,
        *,
        output: Any = None,
        vote: Vote | None = None,
        peer_reviews: Sequence[str] = (),
        revision_log: Sequence[str] = (),
        started_at: datetime | None = None,
    ) -> StageRecord:
        """统一生成 §5.2 强制字段，避免 Agent 漏记或篡改计量。"""
        finished = datetime.now(timezone.utc)
        source = output if output is not None else vote
        content = source.content if output is not None else vote.rationale
        usage = source.usage
        dissent = (
            list(output.dissent_evidence)
            if output is not None
            else ([vote.dissent] if vote and vote.dissent else [])
        )
        return StageRecord(
            agent_id=agent.profile.agent_id,
            model_id=agent.profile.model_id,
            stage=str(stage),
            snapshot_id=session.request.snapshot_id,
            data_version=session.request.data_version,
            independent_output=content if stage is Stage.INDEPENDENT_ANALYSIS else "",
            support_evidence=list(source.support_evidence) if output is not None else [],
            dissent_evidence=dissent,
            peer_reviews=list(peer_reviews),
            revision_log=list(revision_log),
            final_conclusion=content if stage is Stage.FINAL_VOTE else "",
            started_at=started_at or finished,
            finished_at=finished,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_tokens=usage.cached_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            api_calls=usage.api_calls,
            actual_cost=usage.actual_cost,
            estimated_cost=usage.estimated_cost,
        )

    def stage_data_gate(self, session: ResearchSession) -> None:
        """任何 Agent 调用之前执行；BLOCK/WAIT 直接短路。"""
        gate = self.data_gate.evaluate(session.request.snapshot_id, session.request.data_version)
        session.gate = gate
        if gate.status == "BLOCK":
            session.status = "BLOCK"
            session.reasons.extend(gate.reasons or ("data_gate_blocked",))
        elif gate.status == "WAIT":
            session.status = "WAIT"
            session.reasons.extend(gate.reasons or ("data_gate_wait",))
        else:
            session.status = "ALLOW"

    def stage_independent(self, session: ResearchSession) -> None:
        """阶段 1：只传证据副本，没有 peer_outputs 参数，无法看到他人输出。"""
        for agent in self.agents:
            started = datetime.now(timezone.utc)
            outcome = agent.independent_analysis(
                session.request.snapshot_id,
                session.request.data_version,
                session.request.evidence.model_copy(deep=True),
            )
            session.isolated[agent.profile.agent_id] = outcome.content
            session.dissent.extend(outcome.dissent_evidence)
            session.records.append(
                self._record(
                    session, agent, Stage.INDEPENDENT_ANALYSIS, output=outcome, started_at=started
                )
            )

    def stage_peer_review(self, session: ResearchSession) -> None:
        for agent in self.agents:
            started = datetime.now(timezone.utc)
            outcome = agent.peer_review(session.request.snapshot_id, dict(session.isolated))
            session.peer[agent.profile.agent_id] = outcome.content
            session.dissent.extend(outcome.dissent_evidence)
            session.records.append(
                self._record(
                    session,
                    agent,
                    Stage.PEER_REVIEW,
                    output=outcome,
                    peer_reviews=list(session.isolated.values()),
                    started_at=started,
                )
            )

    def stage_cross_verify(self, session: ResearchSession) -> None:
        for agent in self.agents:
            started = datetime.now(timezone.utc)
            outcome = agent.cross_verify(session.request.snapshot_id, dict(session.peer))
            session.cross[agent.profile.agent_id] = outcome.content
            session.dissent.extend(outcome.dissent_evidence)
            session.records.append(
                self._record(
                    session, agent, Stage.CROSS_VERIFICATION, output=outcome, started_at=started
                )
            )
        session.proposal_hash = compute_proposal_hash(_proposal_text(session.cross))

    def stage_debate(self, session: ResearchSession) -> None:
        proposals = dict(session.revised or session.cross)
        for agent in self.agents:
            started = datetime.now(timezone.utc)
            outcome = agent.debate(session.request.snapshot_id, session.rounds + 1, proposals)
            session.debate[agent.profile.agent_id] = outcome
            session.dissent.extend(outcome.dissent_evidence)
            session.records.append(
                self._record(session, agent, Stage.DEBATE, output=outcome, started_at=started)
            )

    def stage_revise(self, session: ResearchSession) -> None:
        critique = "\n".join(
            f"{key}:{value.content}" for key, value in sorted(session.debate.items())
        )
        for agent in self.agents:
            started = datetime.now(timezone.utc)
            outcome = agent.revise(session.request.snapshot_id, critique)
            session.revised[agent.profile.agent_id] = outcome.content
            session.dissent.extend(outcome.dissent_evidence)
            session.records.append(
                self._record(
                    session,
                    agent,
                    Stage.REVISION,
                    output=outcome,
                    revision_log=[f"round={session.rounds + 1}"],
                    started_at=started,
                )
            )

        new_hash = compute_proposal_hash(_proposal_text(session.revised))
        if new_hash != session.proposal_hash:
            session.approval_version += 1
            session.proposal_hash = new_hash
            session.reasons.append("方案已修订，旧版审批失效")

    def stage_final_vote(self, session: ResearchSession) -> None:
        proposal = _proposal_text(session.revised or session.cross)
        for agent in self.agents:
            started = datetime.now(timezone.utc)
            vote = agent.final_vote(
                session.request.snapshot_id,
                session.approval_version,
                proposal,
                session.proposal_hash,
            )
            session.votes.append(vote)
            if vote.dissent:
                session.dissent.append(vote.dissent)
            session.records.append(
                self._record(session, agent, Stage.FINAL_VOTE, vote=vote, started_at=started)
            )

    def _debate_consensus(self, session: ResearchSession) -> bool:
        return bool(session.debate) and all(item.consensus for item in session.debate.values())

    def finalize(self, session: ResearchSession) -> ResearchResult:
        """只有 5/5 同意同一版本与指纹才 APPROVED；Data Gate BLOCK 不可覆盖。"""
        if session.status not in ("BLOCK", "WAIT"):
            valid = [
                vote
                for vote in session.votes
                if vote.decision == "APPROVE"
                and vote.approval_version == session.approval_version
                and vote.proposal_hash == session.proposal_hash
            ]
            if len(session.votes) == 5 and len(valid) == 5:
                session.status = "APPROVED"
            elif any(vote.decision == "REJECT" for vote in session.votes):
                session.status = "NO_TRADE"
                session.reasons.append("存在 REJECT 票，未达 5/5")
            else:
                session.status = "WAIT"
                session.reasons.append("未获 5/5 同意或票面版本已失效")

        if any(
            vote.approval_version != session.approval_version
            or vote.proposal_hash != session.proposal_hash
            for vote in session.votes
        ):
            session.reasons.append("stale_version_vote_ignored")

        return ResearchResult(
            status=session.status,  # type: ignore[arg-type]
            approval_version=session.approval_version,
            proposal_hash=session.proposal_hash,
            rounds=session.rounds,
            votes=tuple(session.votes),
            records=tuple(session.records),
            dissent=tuple(session.dissent),
            reasons=tuple(session.reasons),
        )

    def run(self, request: ResearchRequest) -> ResearchResult:
        """一次事件触发一次研究，不循环调用模型。"""
        session = self.new_session(request)
        self.stage_data_gate(session)
        if session.status in ("BLOCK", "WAIT"):
            return self.finalize(session)

        for stage_fn in (self.stage_independent, self.stage_peer_review, self.stage_cross_verify):
            stage_fn(session)

        while session.rounds < self.max_rounds and not self._debate_consensus(session):
            self.stage_debate(session)
            self.stage_revise(session)
            session.rounds += 1

        self.stage_final_vote(session)
        return self.finalize(session)


class ResearchState(TypedDict):
    session: ResearchSession
    result: ResearchResult | None


def build_langgraph(flow: FreeModeFlow) -> Any:
    """可选 LangGraph 图；缺依赖时给清晰错误，不影响 Pure-Python 流程。

    langgraph 只在调用本函数时 import，保证 CI core 环境可 import 本模块并跑 Mock 测试。
    """
    try:
        from langgraph.graph import END, StateGraph
    except ImportError as exc:
        raise RuntimeError(
            "缺少可选依赖 langgraph：请在目标电脑执行 pip install -e '.[agents]'；"
            "当前开发电脑禁止安装依赖。Mock 测试可直接调用 FreeModeFlow.run()。"
        ) from exc

    graph: Any = StateGraph(ResearchState)

    def node_gate(state: ResearchState) -> ResearchState:
        flow.stage_data_gate(state["session"])
        return state

    def node_independent(state: ResearchState) -> ResearchState:
        flow.stage_independent(state["session"])
        return state

    def node_peer(state: ResearchState) -> ResearchState:
        flow.stage_peer_review(state["session"])
        return state

    def node_cross(state: ResearchState) -> ResearchState:
        flow.stage_cross_verify(state["session"])
        return state

    def node_round(state: ResearchState) -> ResearchState:
        session = state["session"]
        flow.stage_debate(session)
        flow.stage_revise(session)
        session.rounds += 1
        return state

    def node_final(state: ResearchState) -> ResearchState:
        state["result"] = flow.finalize(state["session"])
        return state

    def after_gate(state: ResearchState) -> str:
        return "end" if state["session"].status in ("BLOCK", "WAIT") else "independent"

    def after_round(state: ResearchState) -> str:
        session = state["session"]
        done = session.rounds >= flow.max_rounds or flow._debate_consensus(session)
        return "final" if done else "round"

    graph.add_node("data_gate", node_gate)
    graph.add_node("independent", node_independent)
    graph.add_node("peer_review", node_peer)
    graph.add_node("cross_verify", node_cross)
    graph.add_node("round", node_round)
    graph.add_node("final_vote", node_final)
    graph.set_entry_point("data_gate")
    graph.add_conditional_edges("data_gate", after_gate, {"end": END, "independent": "independent"})
    graph.add_edge("independent", "peer_review")
    graph.add_edge("peer_review", "cross_verify")
    graph.add_edge("cross_verify", "round")
    graph.add_conditional_edges("round", after_round, {"final": "final_vote", "round": "round"})
    graph.add_edge("final_vote", END)
    return graph.compile()
