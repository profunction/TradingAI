"""Agent 抽象基类与阶段记录数据结构。

严格对齐 docs/ARCHITECTURE.md §5：六阶段研究流程、5/5 门槛、强制记录字段。
本模块不发起任何模型调用，不包含任何预设投票或硬编码分析结果。
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from backend.app.agents.evidence import EvidencePackage


class Stage(StrEnum):
    """六阶段研究流程。顺序不可颠倒。"""

    INDEPENDENT_ANALYSIS = "independent_analysis"
    PEER_REVIEW = "peer_review"
    CROSS_VERIFICATION = "cross_verification"
    DEBATE = "debate"
    REVISION = "revision"
    FINAL_VOTE = "final_vote"


@dataclass(frozen=True)
class AgentProfile:
    """Agent 身份：角色不同但模型可相同，身份必须可追溯。"""

    agent_id: str
    model_id: str
    role: str


@dataclass(frozen=True)
class ModelUsage:
    """一次模型调用的真实计量；未调用时全为 0。"""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    api_calls: int = 0
    actual_cost: Decimal = Decimal("0")
    estimated_cost: Decimal = Decimal("0")


@dataclass(frozen=True)
class AnalysisOutput:
    """单阶段产出：结论 + 支持/反对证据 + 真实计量。"""

    content: str
    support_evidence: list[str] = field(default_factory=list)
    dissent_evidence: list[str] = field(default_factory=list)
    usage: ModelUsage = field(default_factory=ModelUsage)


@dataclass(frozen=True)
class DebateOutput(AnalysisOutput):
    """辩论阶段的额外信号：是否可结束辩论、当前方案指纹。"""

    consensus: bool = False
    proposal_hash: str = ""


@dataclass(frozen=True)
class Vote:
    """最终投票。AI 只能投 APPROVE / REJECT / WAIT，不能携带交易参数。"""

    agent_id: str
    decision: Literal["APPROVE", "REJECT", "WAIT"]
    approval_version: int
    proposal_hash: str
    rationale: str
    dissent: str = ""
    usage: ModelUsage = field(default_factory=ModelUsage)


@dataclass
class StageRecord:
    """ARCHITECTURE.md §5.2 强制记录字段，缺一不可。

    由编排器统一生成，避免各 Agent 漏记或篡改计量。
    """

    agent_id: str
    model_id: str
    stage: str
    snapshot_id: str
    data_version: str
    # 本阶段该 Agent 的真实输出原文（各阶段通用）。independent_output / final_conclusion
    # 是 §5.2 的语义专用字段，只在阶段 1 / 6 有值；其余阶段此前无从回显，导致 GUI 记录
    # 摘要为空。stage_output 只做展示，不参与任何门禁判定。
    stage_output: str = ""
    independent_output: str = ""
    support_evidence: list[str] = field(default_factory=list)
    dissent_evidence: list[str] = field(default_factory=list)
    peer_reviews: list[str] = field(default_factory=list)
    revision_log: list[str] = field(default_factory=list)
    final_conclusion: str = ""
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    api_calls: int = 0
    actual_cost: Decimal = Decimal("0")
    estimated_cost: Decimal = Decimal("0")

    def required_fields_present(self) -> bool:
        """检查强制字段是否齐全（时间字段允许为 None 仅因阶段尚未结束）。"""
        return all(
            (
                self.agent_id,
                self.model_id,
                self.stage,
                self.snapshot_id,
                self.data_version,
                self.started_at,
            )
        )


class BaseAgent(ABC):
    """所有研究 Agent 的抽象基类。

    关键隔离约束：independent_analysis 的签名里【没有】peer_outputs 参数，
    因此第一阶段在数据结构上不可能看到其他 Agent 的输出。
    """

    def __init__(self, profile: AgentProfile) -> None:
        self.profile = profile

    @abstractmethod
    def independent_analysis(
        self,
        snapshot_id: str,
        data_version: str,
        evidence: EvidencePackage,
    ) -> AnalysisOutput:
        """阶段 1：独立分析，禁止查看其他 Agent 结论。"""
        raise NotImplementedError

    @abstractmethod
    def peer_review(
        self,
        snapshot_id: str,
        peer_outputs: Mapping[str, str],
    ) -> AnalysisOutput:
        """阶段 2：互相审核。"""
        raise NotImplementedError

    @abstractmethod
    def cross_verify(
        self,
        snapshot_id: str,
        peer_outputs: Mapping[str, str],
    ) -> AnalysisOutput:
        """阶段 3：交叉验证原始数据与指标。"""
        raise NotImplementedError

    @abstractmethod
    def debate(
        self,
        snapshot_id: str,
        round_index: int,
        proposals: Mapping[str, str],
    ) -> DebateOutput:
        """阶段 4：辩论；最多 3 轮，由编排器控制轮数。"""
        raise NotImplementedError

    @abstractmethod
    def revise(self, snapshot_id: str, critique: str) -> AnalysisOutput:
        """阶段 5：修订方案，必须保留反对意见。"""
        raise NotImplementedError

    @abstractmethod
    def final_vote(
        self,
        snapshot_id: str,
        approval_version: int,
        proposal: str,
        proposal_hash: str,
    ) -> Vote:
        """阶段 6：最终投票；版本与指纹由编排器给定，Agent 不得自行修改。"""
        raise NotImplementedError
