"""Free Mode 研究运行 API（把 Phase 2 编排器接到 HTTP 层）。

诚实约定（MASTER_PROMPT §19，不可违反）：
1. 本机数据源全部 UNVERIFIED，本端点的研究会话使用显式标注的测试证据包
   （data_mode=TEST_SYNTHETIC），**不代表真实行情**；生产研究必须由
   CentralDataEngine 生成真实快照并走真实 Data Gate。
2. 模型推理真实发生：5 个 Agent 来自 5 个不同模型家族（本地 Ollama，免费）。
3. 会话结果仅用于展示；ResearchResult **不构成任何交易授权**，不进入
   Decision / Risk / OMS。
4. 同一时刻只允许一个研究会话；未完成时再次触发返回 409。
5. X-Role 仅为骨架角色来源，见 backend/app/api/__init__.py。
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException

from backend.app.agents.evidence import EvidenceItem, EvidencePackage, IndicatorSummary
from backend.app.agents.free_mode import (
    DataGateResult,
    FreeModeFlow,
    ResearchRequest,
    StaticDataGate,
)
from backend.app.api import require_view
from backend.app.security.rbac import PermissionDenied
from backend.app.storage import session_pg, session_store

router = APIRouter()

TEST_DATA_MODE = "TEST_SYNTHETIC"

_STAGES = [
    ("data_gate", "Data Gate 前置门禁"),
    ("independent_analysis", "阶段1 独立分析"),
    ("peer_review", "阶段2 互相审核"),
    ("cross_verification", "阶段3 交叉验证"),
    ("debate", "阶段4 辩论"),
    ("revision", "阶段5 修订"),
    ("final_vote", "阶段6 最终投票"),
    ("finalize", "汇总裁决"),
]


@dataclass
class _RunState:
    session_id: str
    data_mode: str = TEST_DATA_MODE
    status: str = "RUNNING"          # RUNNING / COMPLETED / FAILED / BLOCKED / WAIT
    current_stage: str = "data_gate"
    stages_done: list[str] = field(default_factory=list)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    rounds: int = 0
    max_rounds: int = 1
    records: list[dict[str, Any]] = field(default_factory=list)
    votes: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "mode": "FREE",
            "data_mode": self.data_mode,
            "status": self.status,
            "current_stage": self.current_stage,
            "stage_label": dict(_STAGES).get(self.current_stage, self.current_stage),
            "stages_done": list(self.stages_done),
            "rounds": self.rounds,
            "max_rounds": self.max_rounds,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "records": list(self.records),
            "votes": list(self.votes),
            "result": self.result,
            "error": self.error,
            "disclaimer": (
                "TEST_SYNTHETIC：证据为测试数据，非真实行情；结果仅展示研究流程，"
                "不构成交易授权。生产会话须由 CentralDataEngine 提供真实快照。"
            ),
        }


_LOCK = threading.Lock()
_SESSIONS: dict[str, _RunState] = {}
_ACTIVE: _RunState | None = None


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _state_from_snapshot(data: dict[str, Any]) -> _RunState:
    """把落盘快照还原成运行态对象（只还原，不补任何缺失字段的默认结论）。"""
    return _RunState(
        session_id=str(data["session_id"]),
        data_mode=str(data.get("data_mode") or TEST_DATA_MODE),
        status=str(data.get("status") or "COMPLETED"),
        current_stage=str(data.get("current_stage") or "final_vote"),
        stages_done=list(data.get("stages_done") or []),
        started_at=_parse_ts(data.get("started_at")) or datetime.now(UTC),
        finished_at=_parse_ts(data.get("finished_at")),
        rounds=int(data.get("rounds") or 0),
        max_rounds=int(data.get("max_rounds") or 1),
        records=list(data.get("records") or []),
        votes=list(data.get("votes") or []),
        result=data.get("result"),
        error=data.get("error"),
    )


def _persist_to_postgres(snapshot: dict[str, Any]) -> str | None:
    """P2：把真实会话同步写入 PostgreSQL 审计库（best-effort）。

    返回 None = 成功或「无需入库」；返回字符串 = 失败原因，由调用方如实呈现。
    DB 不可用 / schema 未建 / 单测 mock 会话都不得影响 Free Mode 的研究结果：
    研究是真跑出来的，不能因为归档故障被标成 FAILED 或伪装成成功。
    """
    # 不完整的会话（启动即失败）与单测 fake agent 没有可审计的推理记录，
    # 直接跳过：既避免单测连真库，也避免把空会话 / mock 写进审计表。
    if session_pg.validate_snapshot(snapshot):
        return None
    try:
        from backend.app.db import records

        engine = records.get_engine()
        with engine.begin() as conn:
            session_pg.import_snapshot(conn, snapshot)
            check = session_pg.verify_against_snapshot(
                conn, str(snapshot["session_id"]), snapshot
            )
            if not check["ok"]:
                raise RuntimeError("；".join(check["mismatches"]))
        return None
    except Exception as exc:  # noqa: BLE001 - 归档故障必须如实呈现，不吞掉
        return f"{type(exc).__name__}: {exc}"


def _hydrate_sessions() -> None:
    """启动时把磁盘上的历史会话读回内存；损坏文件跳过，不阻断服务。"""
    for snapshot in session_store.load_all():
        try:
            state = _state_from_snapshot(snapshot)
        except (KeyError, TypeError, ValueError):
            continue
        _SESSIONS[state.session_id] = state


_hydrate_sessions()


def _role_or_403(role: str) -> None:
    try:
        require_view(role)
    except PermissionDenied as exc:
        raise HTTPException(
            status_code=403,
            detail={"error": "RBAC_DENIED", "message": str(exc)},
        ) from exc


def _demo_evidence(snapshot_id: str, data_version: str) -> EvidencePackage:
    """构造明确标注 TEST_SYNTHETIC 的测试证据包；绝不冒充真实行情。"""
    now = datetime.now(UTC).isoformat()
    return EvidencePackage(
        snapshot_id=snapshot_id,
        data_version=data_version,
        symbol="BTC/USDT",
        exchange="TEST-ONLY",
        key_market_data=[
            EvidenceItem(
                query_id="q-test-price",
                source="TEST_SYNTHETIC",
                fact="price=60000, spread=0.05%, liquidity=250000 (合成测试值)",
                as_of_ts=now,
                quality_status="UNVERIFIED",
            ),
        ],
        indicators=[
            IndicatorSummary(
                name="RSI_14",
                value="62.5",
                timeframe="1h",
                candle_range="last 14 closed candles",
            ),
            IndicatorSummary(
                name="EMA_20",
                value="59800",
                timeframe="1h",
                candle_range="last 20 closed candles",
            ),
        ],
        strategy="demo_trend_follow (TEST)",
        entry_zone=("59800", "60200"),
        take_profit="61500",
        stop_loss="59000",
        risk_metrics={"risk_per_trade_pct": "0.5", "max_daily_loss_pct": "1.0"},
        sources=["TEST_SYNTHETIC"],
        query_ids=["q-test-price"],
    )


def _record_to_dict(rec: Any) -> dict[str, Any]:
    """StageRecord → 可 JSON 化摘要；完整内容留在服务端，接口只回显关键计量。"""
    return {
        "agent_id": rec.agent_id,
        "model_id": rec.model_id,
        "stage": rec.stage,
        "started_at": rec.started_at.isoformat(),
        "finished_at": rec.finished_at.isoformat(),
        "input_tokens": rec.input_tokens,
        "output_tokens": rec.output_tokens,
        "api_calls": rec.api_calls,
        "actual_cost_sgd": str(rec.actual_cost),
        "summary": (
            rec.stage_output or rec.independent_output or rec.final_conclusion
        )[:240],
        "dissent_count": len(rec.dissent_evidence),
    }


def _vote_to_dict(vote: Any) -> dict[str, Any]:
    return {
        "agent_id": vote.agent_id,
        "decision": vote.decision,
        "approval_version": vote.approval_version,
        "proposal_hash": vote.proposal_hash,
        "rationale": (vote.rationale or "")[:200],
        "dissent": (vote.dissent or "")[:200],
    }


def _flow_factory(max_rounds: int) -> FreeModeFlow:
    """生产装配：5 个不同模型家族的本地免费 Agent。

    测试可通过替换本函数注入 Mock Agent，不触发任何模型调用。
    """
    from backend.app.agents.local_adapter import build_free_agents

    agents, _scheduler = build_free_agents()
    gate = StaticDataGate(
        DataGateResult(
            status="ALLOW",
            reasons=("TEST_GATE_FOR_SYNTHETIC_SNAPSHOT",),
        )
    )
    return FreeModeFlow(agents=agents, data_gate=gate, max_rounds=max_rounds)


def _execute(state: _RunState, flow: FreeModeFlow, request: ResearchRequest) -> None:
    """后台线程逐阶段执行六阶段流程，并把进度写入 state（带锁）。"""
    session = flow.new_session(request)

    def publish(stage: str, done: bool = True) -> None:
        with _LOCK:
            state.current_stage = stage
            if done and stage not in state.stages_done:
                state.stages_done.append(stage)

    def refresh(session: Any) -> None:
        with _LOCK:
            state.records = [_record_to_dict(rec) for rec in session.records]
            state.votes = [_vote_to_dict(vote) for vote in session.votes]
            state.rounds = session.rounds

    try:
        publish("data_gate", done=False)
        flow.stage_data_gate(session)
        if session.status in ("BLOCK", "WAIT"):
            with _LOCK:
                state.status = session.status
                state.error = "; ".join(session.reasons) or None
            return
        publish("data_gate")

        for stage_name, fn in (
            ("independent_analysis", flow.stage_independent),
            ("peer_review", flow.stage_peer_review),
            ("cross_verification", flow.stage_cross_verify),
        ):
            publish(stage_name, done=False)
            fn(session)
            refresh(session)
            publish(stage_name)

        publish("debate", done=False)
        flow.stage_debate(session)
        refresh(session)
        publish("debate")

        publish("revision", done=False)
        flow.stage_revise(session)
        session.rounds = 1
        refresh(session)
        publish("revision")

        publish("final_vote", done=False)
        flow.stage_final_vote(session)
        refresh(session)
        publish("final_vote")

        result = flow.finalize(session)
        with _LOCK:
            state.result = {
                "status": result.status,
                "approval_version": result.approval_version,
                "proposal_hash": result.proposal_hash,
                "rounds": result.rounds,
                "reasons": list(result.reasons),
                "dissent_count": len(result.dissent),
            }
            state.status = "COMPLETED" if result.status != "BLOCK" else "BLOCKED"
            state.finished_at = datetime.now(UTC)
    except Exception as exc:  # noqa: BLE001 - 失败必须如实呈现，禁止伪造成功
        with _LOCK:
            state.status = "FAILED"
            state.error = f"{type(exc).__name__}: {exc}"
            state.finished_at = datetime.now(UTC)

    # 无论成功还是失败都归档，保证历史会话可回溯。归档失败只如实记录，
    # 不改会话状态——会话本身是真跑出来的，不能因为磁盘 / DB 问题被标成 FAILED。
    # JSON 是权威回放源；PG 是 P2 的关系型审计副本，二者写入互不阻断。
    with _LOCK:
        snapshot = state.snapshot()
    archive_errors: list[str] = []
    try:
        session_store.save(snapshot)
    except (OSError, ValueError) as exc:
        archive_errors.append(f"会话存档失败：{type(exc).__name__}")
    pg_error = _persist_to_postgres(snapshot)
    if pg_error:
        archive_errors.append(f"PostgreSQL 审计入库失败：{pg_error}")
    if archive_errors:
        with _LOCK:
            state.error = (
                f"{state.error or ''} | " + " | ".join(archive_errors)
            ).strip(" |")
            # 重新落盘，让 JSON 与内存状态一致；归档告警属于元数据，
            # 不改变研究结论，PG 中的 raw_snapshot 仍是导入时的原始快照。
            updated = state.snapshot()
        try:
            session_store.save(updated)
        except (OSError, ValueError):
            pass


@router.get("/api/research/free/agents")
def free_agents(role: str = "viewer") -> dict:
    """Free Mode 装配状态：5 个 Agent 必须来自 5 个不同模型家族。"""
    _role_or_403(role)
    return _agents_payload()


def _agents_payload() -> dict:
    from backend.app.agents.local_adapter import build_free_agents

    try:
        agents, scheduler = build_free_agents()
    except Exception as exc:  # noqa: BLE001 - 配置缺失必须如实报告
        raise HTTPException(
            status_code=503,
            detail={
                "error": "FREE_MODE_NOT_CONFIGURED",
                "message": str(exc),
                "hint": "请确认 .env 的 5 个 OLLAMA_MODEL_* 与 ollama 服务已就绪。",
            },
        ) from exc
    return {
        "mode": "FREE",
        "assembled": [
            {
                "agent_id": a.profile.agent_id,
                "model_id": a.profile.model_id,
                "role": a.profile.role,
            }
            for a in agents
        ],
        "distinct_families": len({a.profile.model_id for a in agents}),
        "scheduler_models": list(scheduler.loaded_model_ids),
        "sequential_loading": True,
        "cost": "free (local Ollama)",
    }


@router.post("/api/research/free/run")
def free_run(
    role: str = "viewer",
    max_rounds: int = 1,
) -> dict:
    """启动一次 Free Mode 六阶段研究会话（后台线程，前端轮询 status）。

    证据为 TEST_SYNTHETIC 测试包；模型推理真实发生；结果不构成交易授权。
    """
    _role_or_403(role)
    global _ACTIVE
    with _LOCK:
        if _ACTIVE is not None and _ACTIVE.status == "RUNNING":
            raise HTTPException(
                status_code=409,
                detail={
                    "error": "RESEARCH_IN_PROGRESS",
                    "session_id": _ACTIVE.session_id,
                    "message": "同一时刻只允许一个研究会话；请先等待当前会话完成。",
                },
            )
        session_id = f"RES-{uuid.uuid4().hex[:12]}"
        rounds = max(1, min(int(max_rounds or 1), 3))
        state = _RunState(session_id=session_id, max_rounds=rounds)
        _SESSIONS[session_id] = state
        _ACTIVE = state

    flow = _flow_factory(rounds)
    now = datetime.now(UTC)
    request = ResearchRequest(
        snapshot_id=f"SNP-TESTSYNTHETIC-{now.strftime('%Y%m%dT%H%M%SZ')}",
        data_version=f"test-{now.strftime('%Y%m%d%H%M%S')}",
        symbol="BTC/USDT",
        evidence=_demo_evidence(
            f"SNP-TESTSYNTHETIC-{now.strftime('%Y%m%dT%H%M%SZ')}",
            f"test-{now.strftime('%Y%m%d%H%M%S')}",
        ),
    )
    thread = threading.Thread(
        target=_execute, args=(state, flow, request), daemon=True, name=session_id
    )
    thread.start()
    return {
        "session_id": session_id,
        "status": "RUNNING",
        "mode": "FREE",
        "data_mode": TEST_DATA_MODE,
        "max_rounds": rounds,
        "poll": f"/api/research/free/status/{session_id}",
        "note": "证据为测试数据（非真实行情）；模型推理真实发生；结果不构成交易授权。",
    }


@router.get("/api/research/free/sessions")
def free_sessions(role: str = "viewer") -> dict:
    """列出本进程内全部研究会话，按开始时间倒序。

    注意：会话当前只存在于进程内存（`_SESSIONS`），后端重启即丢失。该端点只回显
    真实存在的会话，不伪造任何历史记录；持久化到 PostgreSQL 是待完成项。
    """
    _role_or_403(role)
    with _LOCK:
        items = [
            {
                "session_id": state.session_id,
                "status": state.status,
                "current_stage": state.current_stage,
                "stage_label": dict(_STAGES).get(state.current_stage, state.current_stage),
                "data_mode": state.data_mode,
                "records": len(state.records),
                "votes": len(state.votes),
                "started_at": state.started_at.isoformat(),
                "finished_at": state.finished_at.isoformat() if state.finished_at else None,
                "verdict": (state.result or {}).get("status"),
            }
            for state in _SESSIONS.values()
        ]
    items.sort(key=lambda item: item["started_at"], reverse=True)
    return {"sessions": items}


@router.get("/api/research/free/archive")
def free_archive(role: str = "viewer", limit: int = 50) -> dict:
    """P2：只读列出 PostgreSQL 审计库中的研究会话（关系表，非运行态）。

    与 /api/research/free/sessions（进程内存 + JSON 回放）互补。DB 不可用 /
    schema 未执行时返回 503 并如实说明，绝不返回空列表冒充「没有会话」。
    """
    _role_or_403(role)
    try:
        from backend.app.db import records

        engine = records.get_engine()
        with engine.connect() as conn:
            items = session_pg.list_sessions(conn, limit=limit)
    except Exception as exc:  # noqa: BLE001 - 归档不可用必须显式报错
        # 不带异常正文，避免连接串 / 凭据经错误消息外泄
        raise HTTPException(
            status_code=503,
            detail=f"PG_ARCHIVE_UNAVAILABLE: {type(exc).__name__}",
        ) from exc
    return {
        "sessions": items,
        "source": "postgresql",
        "schema": "011_p2_research_archive",
        "count": len(items),
    }


@router.get("/api/research/free/status/{session_id}")
def free_status(session_id: str, role: str = "viewer") -> dict:
    """查询研究会话进度：阶段、每条记录的真实 token 计量与投票。"""
    _role_or_403(role)
    with _LOCK:
        state = _SESSIONS.get(session_id)
        if state is None:
            raise HTTPException(
                status_code=404,
                detail={"error": "SESSION_NOT_FOUND", "session_id": session_id},
            )
        return state.snapshot()
