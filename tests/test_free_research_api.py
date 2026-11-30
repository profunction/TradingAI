"""Free Mode 研究 API 契约测试。

不调用任何模型、不访问 Ollama：_flow_factory 与 build_free_agents 均被替换为
Mock 替身。断言端点契约、TEST_SYNTHETIC 标注、5/5 判定与 409/404 行为。
"""

import time

import pytest
from fastapi.testclient import TestClient

from backend.app.agents.base import (
    AgentProfile,
    AnalysisOutput,
    BaseAgent,
    DebateOutput,
    ModelUsage,
    Vote,
)
from backend.app.agents.free_mode import (
    DataGateResult,
    FreeModeFlow,
    StaticDataGate,
)
from backend.app.api import free_research
from backend.app.main import app


class MockAgent(BaseAgent):
    """可控替身：输出是标记字符串，不是行情、投票或收益结论。"""

    def __init__(self, agent_id: str) -> None:
        super().__init__(
            AgentProfile(agent_id=agent_id, model_id=f"mock-{agent_id}", role="test")
        )

    def _out(self, content: str) -> AnalysisOutput:
        return AnalysisOutput(
            content=content,
            usage=ModelUsage(input_tokens=10, output_tokens=5, api_calls=1),
        )

    def independent_analysis(self, snapshot_id, data_version, evidence) -> AnalysisOutput:
        return self._out(f"isolated:{self.profile.agent_id}")

    def peer_review(self, snapshot_id, peer_outputs) -> AnalysisOutput:
        return self._out(f"peer:{self.profile.agent_id}")

    def cross_verify(self, snapshot_id, peer_outputs) -> AnalysisOutput:
        return self._out(f"cross:{self.profile.agent_id}")

    def debate(self, snapshot_id, round_index, proposals) -> DebateOutput:
        return DebateOutput(
            content=f"debate:{self.profile.agent_id}",
            usage=ModelUsage(input_tokens=8, output_tokens=4, api_calls=1),
            consensus=True,
        )

    def revise(self, snapshot_id, critique) -> AnalysisOutput:
        return self._out(f"revise:{self.profile.agent_id}")

    def final_vote(self, snapshot_id, approval_version, proposal, proposal_hash) -> Vote:
        return Vote(
            agent_id=self.profile.agent_id,
            decision="APPROVE",
            approval_version=approval_version,
            proposal_hash=proposal_hash,
            rationale="mock approve",
            usage=ModelUsage(input_tokens=6, output_tokens=2, api_calls=1),
        )


def _mock_flow(max_rounds: int = 1) -> FreeModeFlow:
    agents = [MockAgent(f"a{i}") for i in range(5)]
    gate = StaticDataGate(
        DataGateResult(status="ALLOW", reasons=("TEST_GATE_FOR_SYNTHETIC_SNAPSHOT",))
    )
    return FreeModeFlow(agents=agents, data_gate=gate, max_rounds=max_rounds)


@pytest.fixture()
def client() -> TestClient:
    free_research._SESSIONS.clear()
    free_research._ACTIVE = None
    return TestClient(app)


def test_agents_endpoint_lists_five_distinct_families(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Scheduler:
        loaded_model_ids = tuple(f"mock-a{i}" for i in range(5))

    monkeypatch.setattr(
        "backend.app.agents.local_adapter.build_free_agents",
        lambda: ([MockAgent(f"a{i}") for i in range(5)], _Scheduler()),
    )
    response = client.get("/api/research/free/agents")
    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] == "FREE"
    assert len(payload["assembled"]) == 5
    assert payload["distinct_families"] == 5
    assert payload["cost"] == "free (local Ollama)"


def test_run_returns_session_and_status_completes_with_5of5(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(free_research, "_flow_factory", _mock_flow)
    response = client.post("/api/research/free/run")
    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] == "FREE"
    assert payload["data_mode"] == "TEST_SYNTHETIC"
    session_id = payload["session_id"]
    assert payload["poll"].endswith(session_id)

    status = client.get(f"/api/research/free/status/{session_id}").json()
    for _ in range(100):
        if status["status"] in ("COMPLETED", "FAILED", "BLOCKED", "WAIT"):
            break
        time.sleep(0.05)
        status = client.get(f"/api/research/free/status/{session_id}").json()

    assert status["status"] == "COMPLETED"
    assert status["data_mode"] == "TEST_SYNTHETIC"
    assert "TEST_SYNTHETIC" in status["disclaimer"]
    assert status["result"]["status"] == "APPROVED"  # 5/5 同版本同指纹
    assert len(status["votes"]) == 5
    assert all(vote["decision"] == "APPROVE" for vote in status["votes"])
    assert len(status["records"]) == 30  # 6 阶段 × 5 Agent
    assert set(status["stages_done"]) == {
        "data_gate", "independent_analysis", "peer_review",
        "cross_verification", "debate", "revision", "final_vote",
    }
    total_output_tokens = sum(rec["output_tokens"] for rec in status["records"])
    # 25+25+25+20+25+10 = 130：六阶段 × 5 Agent 的真实计量逐条透传，不伪造
    assert total_output_tokens == 130

    # 每条记录都必须回显该阶段真实输出：此前 StageRecord 只在阶段 1/6 有专用字段，
    # peer_review / cross_verification / debate / revision 的摘要恒为空。
    assert all(rec["summary"] for rec in status["records"]), "存在空摘要记录"
    assert {rec["stage"] for rec in status["records"]} == {
        "independent_analysis", "peer_review", "cross_verification",
        "debate", "revision", "final_vote",
    }
    assert any(rec["summary"].startswith("peer:") for rec in status["records"])
    assert any(rec["summary"].startswith("revise:") for rec in status["records"])


def test_second_run_while_active_returns_409(client: TestClient) -> None:
    fake = free_research._RunState(session_id="RES-conflict")
    fake.status = "RUNNING"
    free_research._ACTIVE = fake
    try:
        response = client.post("/api/research/free/run")
        assert response.status_code == 409
        assert response.json()["detail"]["error"] == "RESEARCH_IN_PROGRESS"
    finally:
        free_research._ACTIVE = None


def test_status_unknown_session_returns_404(client: TestClient) -> None:
    response = client.get("/api/research/free/status/RES-not-exist")
    assert response.status_code == 404
    assert response.json()["detail"]["error"] == "SESSION_NOT_FOUND"


def test_rbac_denies_invalid_role(client: TestClient) -> None:
    response = client.get("/api/research/free/agents", params={"role": "not-a-role"})
    assert response.status_code == 403
