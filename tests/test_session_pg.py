"""P2 会话迁移：映射契约、保真校验、mock 隔离。

这里只测纯函数与防护逻辑（不连真实 PostgreSQL）；真实入库由
scripts/migrate_sessions_to_pg.py 在 5432 上执行并对账验证。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.app.storage import session_pg

_REPO_ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture
def research_snapshot() -> dict:
    """独立的合成会话，仅用于测试迁移契约。"""
    return {
        "session_id": "RES-test-archive",
        "mode": "FREE",
        "status": "COMPLETED",
        "result": {"status": "NO_TRADE"},
        "disclaimer": "Synthetic test data",
        "started_at": "2026-01-01T12:00:00Z",
        "finished_at": "2026-01-01T12:01:00Z",
        "records": [
            {
                "agent_id": f"agent-{agent}",
                "model_id": f"model-{agent}",
                "stage": stage,
                "output_tokens": 250,
                "actual_cost_sgd": "0" if agent % 2 else 0,
            }
            for stage in ("LOAD", "RETRIEVE", "ANALYZE", "DEBATE", "VOTE", "FINALIZE")
            for agent in range(5)
        ],
        "votes": [{"decision": vote} for vote in ("REJECT", "REJECT", "REJECT", "WAIT", "WAIT")],
    }


def test_complete_audit_snapshot_passes_validation(research_snapshot):
    assert session_pg.validate_snapshot(research_snapshot) == []
    assert session_pg.detect_fixture(research_snapshot) is None


def test_completed_is_not_a_decision_state(research_snapshot):
    """COMPLETED 是运行态，不能塞进 status；取值必须来自 result.status。"""
    status, source, final = session_pg.resolve_status(research_snapshot)
    assert status == "NO_TRADE"
    assert source == "COMPLETED"
    assert final == "NO_TRADE"
    assert status in session_pg.DECISION_STATES


def test_failed_and_blocked_running_states(research_snapshot):
    failed = {**research_snapshot, "status": "FAILED", "result": None}
    assert session_pg.resolve_status(failed)[:2] == ("CANCELLED", "FAILED")
    blocked = {**research_snapshot, "status": "BLOCKED"}
    assert session_pg.resolve_status(blocked)[:2] == ("BLOCK", "BLOCKED")


def test_completed_with_unknown_result_is_rejected(research_snapshot):
    """result.status 不合法时拒绝猜测，绝不编一个决策态。"""
    bad = {**research_snapshot, "result": {"status": "WHATEVER"}}
    with pytest.raises(session_pg.SnapshotRejected, match="不是合法决策态"):
        session_pg.resolve_status(bad)


# ---------------------------------------------------------------------------
# 票型映射：原始票型必须保真，未知票型必须报错
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("raw", "norm"),
    [
        ("APPROVE", "AGREE"),
        ("REJECT", "DISAGREE"),
        ("WAIT", "WAIT"),
        ("NO_TRADE", "NO_TRADE"),
        ("ABSTAIN", "ABSTAIN"),
        ("AGREE", "AGREE"),
        ("DISAGREE", "DISAGREE"),
    ],
)
def test_decision_mapping_keeps_original(raw, norm):
    assert session_pg.normalize_decision(raw) == (norm, raw)
    assert norm in {"AGREE", "DISAGREE", "ABSTAIN", "WAIT", "NO_TRADE"}


def test_unknown_vote_is_never_silently_dropped():
    """导入器遇到未知票型会抛错并让事务回滚，不允许少一票还报成功。"""
    with pytest.raises(session_pg.SnapshotRejected, match="拒绝静默丢票"):
        session_pg.normalize_decision("MAYBE")


def test_vote_set_is_preserved(research_snapshot):
    original = sorted(v["decision"] for v in research_snapshot["votes"])
    assert original == ["REJECT", "REJECT", "REJECT", "WAIT", "WAIT"]
    normalized = [session_pg.normalize_decision(v)[0]
                  for v in sorted(original)]
    assert normalized == ["DISAGREE", "DISAGREE", "DISAGREE", "WAIT", "WAIT"]


# ---------------------------------------------------------------------------
# mock 隔离
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("record_overrides", "finished_at", "reason"),
    [
        ({"model_id": "mock-a0"}, None, "fake agent model_id"),
        ({"summary": "isolated:a0"}, None, "isolated:"),
        ({"output_tokens": 4}, None, "output tokens"),
        ({}, "2026-01-01T12:00:00.002Z", "内完成"),
    ],
)
def test_mock_fixture_is_rejected(research_snapshot, record_overrides, finished_at, reason):
    for record in research_snapshot["records"]:
        record.update(record_overrides)
    if finished_at is not None:
        research_snapshot["finished_at"] = finished_at

    assert reason in session_pg.detect_fixture(research_snapshot)
    assert any(reason in problem for problem in session_pg.validate_snapshot(research_snapshot))


def test_incomplete_session_is_not_written_to_postgres(monkeypatch):
    """启动即失败的会话 / mock 会话不得触碰数据库（单测不能连真库）。"""
    from backend.app.api import free_research

    def _boom():
        raise AssertionError("不应连接 PostgreSQL")

    monkeypatch.setattr(
        "backend.app.db.records.get_engine", _boom, raising=False
    )
    incomplete = {
        "session_id": "RES-incomplete",
        "mode": "FREE",
        "records": [],
        "votes": [],
    }
    assert free_research._persist_to_postgres(incomplete) is None


def test_decimal_cost_normalization_handles_mixed_types(research_snapshot):
    """存档里 actual_cost_sgd 混有 int / str，必须统一成 Decimal。"""
    from decimal import Decimal

    assert session_pg._as_decimal(0) == Decimal(0)
    assert session_pg._as_decimal("0.00015395") == Decimal("0.00015395")
    assert session_pg._as_decimal(None) == Decimal(0)
    assert session_pg._as_decimal("not-a-number") == Decimal(0)
    for rec in research_snapshot["records"]:
        assert isinstance(session_pg._as_decimal(rec["actual_cost_sgd"]), Decimal)


def test_archive_endpoint_is_registered():
    """审计端点必须真的挂进 OpenAPI，不是只在文档里写写。"""
    from backend.app.main import app

    endpoints = app.openapi()["paths"]
    assert "get" in endpoints["/api/research/free/archive"]


def test_archive_endpoint_reports_db_failure_honestly(monkeypatch):
    """DB 挂了要报 503，且不能把异常正文 / 连接串透给客户端。"""
    from fastapi import HTTPException

    from backend.app.api import free_research

    def _boom():
        raise RuntimeError("postgresql://user:secret@host/nightbrew is down")

    monkeypatch.setattr(
        "backend.app.db.records.get_engine", _boom, raising=False
    )
    with pytest.raises(HTTPException) as caught:
        free_research.free_archive(role="viewer")
    assert caught.value.status_code == 503
    assert "PG_ARCHIVE_UNAVAILABLE" in caught.value.detail
    assert "secret" not in str(caught.value.detail)


def test_schema_file_is_idempotent_by_design():
    sql = (_REPO_ROOT / "migrations" / "011_p2_research_archive.sql").read_text(
        encoding="utf-8"
    )
    assert "CREATE TABLE IF NOT EXISTS" in sql
    assert "ADD COLUMN IF NOT EXISTS" in sql
    assert "CREATE EXTENSION IF NOT EXISTS timescaledb" not in sql
    assert "approval_version" in sql and "proposal_hash" in sql
    assert "original_decision" in sql and "source_status" in sql
