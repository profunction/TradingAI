"""P2 会话迁移：映射契约、保真校验、mock 隔离。

这里只测纯函数与防护逻辑（不连真实 PostgreSQL）；真实入库由
scripts/migrate_sessions_to_pg.py 在 5432 上执行并对账验证。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.app.storage import session_pg

_REPO_ROOT = Path(__file__).resolve().parents[1]
_REAL_SESSION = _REPO_ROOT / "var" / "sessions" / "RES-bfa745c0527c.json"
_FIXTURES = _REPO_ROOT / "var" / "sessions" / "_test_fixtures"


@pytest.fixture
def real_snapshot() -> dict:
    """唯一保留在生产存档目录的真实 Ollama 会话。"""
    return json.loads(_REAL_SESSION.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 真实会话契约
# ---------------------------------------------------------------------------

def test_real_session_is_a_complete_audit_record(real_snapshot):
    records = real_snapshot["records"]
    assert len(records) == 30                      # 6 阶段 × 5 Agent
    assert len({r["agent_id"] for r in records}) == 5
    assert len({r["model_id"] for r in records}) == 5   # 5 个不同模型家族
    assert len(real_snapshot["votes"]) == 5
    assert sum(r["output_tokens"] for r in records) == 8038
    # 存档把 Decimal 序列化成了字符串 "0"，必须用 Decimal 归一化后判断
    assert all(session_pg._as_decimal(r["actual_cost_sgd"]) == 0 for r in records)


def test_real_session_passes_validation(real_snapshot):
    assert session_pg.validate_snapshot(real_snapshot) == []
    assert session_pg.detect_fixture(real_snapshot) is None


def test_completed_is_not_a_decision_state(real_snapshot):
    """COMPLETED 是运行态，不能塞进 status；取值必须来自 result.status。"""
    status, source, final = session_pg.resolve_status(real_snapshot)
    assert status == "NO_TRADE"
    assert source == "COMPLETED"
    assert final == "NO_TRADE"
    assert status in session_pg.DECISION_STATES


def test_failed_and_blocked_running_states(real_snapshot):
    failed = {**real_snapshot, "status": "FAILED", "result": None}
    assert session_pg.resolve_status(failed)[:2] == ("CANCELLED", "FAILED")
    blocked = {**real_snapshot, "status": "BLOCKED"}
    assert session_pg.resolve_status(blocked)[:2] == ("BLOCK", "BLOCKED")


def test_completed_with_unknown_result_is_rejected(real_snapshot):
    """result.status 不合法时拒绝猜测，绝不编一个决策态。"""
    bad = {**real_snapshot, "result": {"status": "WHATEVER"}}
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


def test_real_vote_set_is_preserved(real_snapshot):
    original = sorted(v["decision"] for v in real_snapshot["votes"])
    # 真实票型：2×WAIT + 3×REJECT；不是 5 票全 APPROVE（那是 mock）
    assert original == ["REJECT", "REJECT", "REJECT", "WAIT", "WAIT"]
    normalized = [session_pg.normalize_decision(v)[0]
                  for v in sorted(original)]
    assert normalized == ["DISAGREE", "DISAGREE", "DISAGREE", "WAIT", "WAIT"]


# ---------------------------------------------------------------------------
# mock 隔离
# ---------------------------------------------------------------------------

def test_every_mock_fixture_is_detected():
    files = sorted(_FIXTURES.glob("*.json"))
    assert len(files) == 7
    for path in files:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        assert session_pg.detect_fixture(snapshot) is not None, path.name
        assert session_pg.validate_snapshot(snapshot), path.name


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


def test_decimal_cost_normalization_handles_mixed_types(real_snapshot):
    """存档里 actual_cost_sgd 混有 int / str，必须统一成 Decimal。"""
    from decimal import Decimal

    assert session_pg._as_decimal(0) == Decimal(0)
    assert session_pg._as_decimal("0.00015395") == Decimal("0.00015395")
    assert session_pg._as_decimal(None) == Decimal(0)
    assert session_pg._as_decimal("not-a-number") == Decimal(0)
    for rec in real_snapshot["records"]:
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
