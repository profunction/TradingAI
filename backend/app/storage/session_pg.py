"""P2：把 Free Mode 会话快照迁入 PostgreSQL（真实审计，不做任何推断）。

设计约束（Master Prompt / 禁止 fake dashboard / 禁止篡改审计）：
  1. **只搬运，不补结论**。原始 JSON 全量保存在 research_sessions.meta.raw_snapshot，
     任何在关系表里落地的字段都能在 JSON 里找到出处；找不到的（symbol / exchange /
     confidence）一律留空或打显式占位说明，绝不填「看起来合理」的假数据。
  2. **两个维度分列**。004 的 status / decision CHECK 是「决策态」枚举；JSON 里的
     COMPLETED 是「运行态」、APPROVE / REJECT 是「原始票型」。放到不同列，
     不放宽 CHECK，不静默丢票。
  3. **5/5 双字段一致契约** approval_version + proposal_hash 原样落库，
     votes.valid 由「本票 approval_version == result.approval_version」推导，
     不硬编码 true。
  4. **幂等**。同一 session_key 重复导入会清理旧子行再写，不产生重复行。
  5. **拒绝 mock**。detect_fixture() 识别单测 fake agent / isolated 会话，
     测试产物永远不能进审计库。

调用方持有一个 SQLAlchemy Connection 并管理事务；本模块不自行 commit，
避免一次导入被拆成多个半截事务。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

# ---------------------------------------------------------------------------
# 映射表：只做维度转换，原始值一律另存 original_decision / source_status
# ---------------------------------------------------------------------------

DECISION_TO_NORM: dict[str, str] = {
    "APPROVE": "AGREE",
    "REJECT": "DISAGREE",
    "AGREE": "AGREE",
    "DISAGREE": "DISAGREE",
    "ABSTAIN": "ABSTAIN",
    "WAIT": "WAIT",
    "NO_TRADE": "NO_TRADE",
}

# research_sessions.status 的合法决策态（与 004 CHECK 一致）
DECISION_STATES: frozenset[str] = frozenset(
    {"OPEN", "ANALYZING", "DEBATING", "VOTING", "APPROVED",
     "WAIT", "NO_TRADE", "BLOCK", "CANCELLED", "EXPIRED"}
)

# 原始运行态 → 决策态（COMPLETED 需要结合 result.status，见 resolve_status）
RUNNING_TO_DECISION: dict[str, str] = {
    "FAILED": "CANCELLED",
    "BLOCKED": "BLOCK",
    "CANCELLED": "CANCELLED",
    "EXPIRED": "EXPIRED",
}

TEST_DATA_MODE = "TEST_SYNTHETIC"


class SnapshotRejected(ValueError):
    """快照不满足审计导入条件（含单测 mock）；调用方必须展示原因，不能当成功。"""


@dataclass
class ImportReport:
    session_key: str
    session_uuid: str
    snapshot_id: str
    decision_status: str
    source_status: str
    final_decision: str | None
    approval_version: int | None
    proposal_hash: str | None
    agents: int = 0
    analysis_rows: int = 0
    debate_rows: int = 0
    vote_rows: int = 0
    evidence_rows: int = 0
    total_output_tokens: int = 0
    total_input_tokens: int = 0
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_key": self.session_key,
            "session_uuid": self.session_uuid,
            "snapshot_id": self.snapshot_id,
            "decision_status": self.decision_status,
            "source_status": self.source_status,
            "final_decision": self.final_decision,
            "approval_version": self.approval_version,
            "proposal_hash": self.proposal_hash,
            "counts": {
                "agents": self.agents,
                "agent_analysis": self.analysis_rows,
                "debate_messages": self.debate_rows,
                "votes": self.vote_rows,
                "evidence_packages": self.evidence_rows,
            },
            "tokens": {
                "input": self.total_input_tokens,
                "output": self.total_output_tokens,
            },
            "warnings": list(self.warnings),
        }


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------

def detect_fixture(snapshot: Mapping[str, Any]) -> str | None:
    """识别单测 mock 会话；返回拒绝原因，None 表示看起来是真实推理。

    这些特征来自 tests/ 里 fake agent 的实际产物，不是猜测：
      model_id = 'mock-a0'、summary = 'isolated:a0'、30 条记录但总 tokens ~130、
      started_at 与 finished_at 相差 2ms、5 票全 APPROVE。
    """
    records = list(snapshot.get("records") or [])
    models = {str(r.get("model_id") or "") for r in records}
    if any(m.startswith("mock-") or "mock" in m.lower() for m in models):
        return f"fake agent model_id: {sorted(models)[:3]}"
    if any("isolated:" in str(r.get("summary") or "") for r in records):
        return "record summary 含 isolated: 测试标记"
    if records:
        total_out = sum(_as_int(r.get("output_tokens")) for r in records)
        if len(records) >= 20 and total_out < 200:
            return f"{len(records)} 条记录仅 {total_out} output tokens，疑似 mock"
    started = _parse_ts(snapshot.get("started_at"))
    finished = _parse_ts(snapshot.get("finished_at"))
    if started and finished:
        elapsed = (finished - started).total_seconds()
        if len(records) >= 20 and elapsed < 1.0:
            return f"{len(records)} 条记录在 {elapsed:.3f}s 内完成，疑似 mock"
    return None


def validate_snapshot(snapshot: Mapping[str, Any]) -> list[str]:
    """返回全部问题；空列表表示可以导入。不在这里静默修数据。"""
    problems: list[str] = []
    session_key = str(snapshot.get("session_id") or "").strip()
    if not session_key:
        problems.append("缺少 session_id")
    elif not all(ch.isalnum() or ch in "-_" for ch in session_key):
        problems.append(f"非法 session_id: {session_key!r}")
    if str(snapshot.get("mode") or "").upper() != "FREE":
        problems.append(f"mode={snapshot.get('mode')!r}，P2 导入器只处理 FREE")
    records = list(snapshot.get("records") or [])
    if not records:
        problems.append("records 为空，无可审计推理记录")
    for idx, rec in enumerate(records):
        for key in ("agent_id", "model_id", "stage", "output_tokens"):
            if rec.get(key) is None:
                problems.append(f"records[{idx}] 缺少 {key}")
    if len({str(r.get("agent_id")) for r in records}) < 2:
        problems.append("Agent 数 < 2，不构成多 Agent 独立研究")
    if not snapshot.get("disclaimer"):
        problems.append("缺少 disclaimer，无法标注数据可信度")
    fixture = detect_fixture(snapshot)
    if fixture:
        problems.append(f"疑似单测 mock：{fixture}")
    return problems


def resolve_status(snapshot: Mapping[str, Any]) -> tuple[str, str, str | None]:
    """(决策态 status, 原始运行态 source_status, final_decision)。

    COMPLETED 不是决策态，必须取 result.status；若 result.status 也不在枚举里，
    直接拒绝，绝不猜一个状态。
    """
    source = str(snapshot.get("status") or "COMPLETED")
    result = snapshot.get("result") or {}
    final = result.get("status") if isinstance(result, Mapping) else None
    final_str = str(final) if final is not None else None

    if source in RUNNING_TO_DECISION:
        return RUNNING_TO_DECISION[source], source, final_str
    if source in DECISION_STATES:
        return source, source, final_str or source
    if source == "COMPLETED":
        if final_str in DECISION_STATES:
            return final_str, source, final_str
        raise SnapshotRejected(
            f"status=COMPLETED 但 result.status={final_str!r} 不是合法决策态，拒绝猜测"
        )
    raise SnapshotRejected(f"未知原始运行态 {source!r}，拒绝猜测映射")


def normalize_decision(raw: Any) -> tuple[str, str]:
    """(规范决策, 原始票型)。未知票型抛错，不静默丢弃这一票。"""
    original = str(raw or "").strip().upper()
    if original not in DECISION_TO_NORM:
        raise SnapshotRejected(
            f"未知票型 {raw!r}；拒绝静默丢票，请先在 DECISION_TO_NORM 明确映射"
        )
    return DECISION_TO_NORM[original], original


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _as_decimal(value: Any) -> Decimal:
    """actual_cost_sgd 在存档里混有 int / str / Decimal 字符串。"""
    try:
        return Decimal(str(value or 0))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(0)


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _digest(parts: Any, *, prefix: str = "sha256:") -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return prefix + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _evidence(rec: Mapping[str, Any]) -> tuple[list[Any], list[Any], list[str]]:
    """从 record.summary 里取出真实 supporting / opposing evidence 与 query_id。"""
    summary = rec.get("summary")
    supporting: list[Any] = []
    opposing: list[Any] = []
    query_ids: list[str] = []
    if isinstance(summary, Mapping):
        supporting = list(summary.get("support_evidence") or [])
        opposing = list(summary.get("dissent_evidence") or [])
    for item in [*supporting, *opposing]:
        if isinstance(item, Mapping) and item.get("query_id"):
            query_ids.append(str(item["query_id"]))
    return supporting, opposing, sorted(set(query_ids))


def _latency_ms(rec: Mapping[str, Any]) -> int | None:
    start, end = _parse_ts(rec.get("started_at")), _parse_ts(rec.get("finished_at"))
    if not start or not end:
        return None
    return max(0, int((end - start).total_seconds() * 1000))


# ---------------------------------------------------------------------------
# 主导入
# ---------------------------------------------------------------------------

def import_snapshot(conn: Connection, snapshot: Mapping[str, Any]) -> ImportReport:
    """在调用方事务内把一份真实快照写入 7 张表。重复执行安全。

    抛 SnapshotRejected / ValueError 时，调用方应回滚整个事务。
    """
    problems = validate_snapshot(snapshot)
    if problems:
        raise SnapshotRejected("；".join(problems))

    session_key = str(snapshot["session_id"]).strip()
    records = list(snapshot["records"])
    votes = list(snapshot.get("votes") or [])
    result = snapshot.get("result") or {}
    decision_status, source_status, final_decision = resolve_status(snapshot)

    approval_version = _as_int(result.get("approval_version")) or None
    proposal_hash = str(result.get("proposal_hash") or "") or None
    data_mode = str(snapshot.get("data_mode") or TEST_DATA_MODE)
    started_at = _parse_ts(snapshot.get("started_at"))
    finished_at = _parse_ts(snapshot.get("finished_at"))
    max_rounds = max(1, min(3, _as_int(snapshot.get("max_rounds")) or 1))
    current_round = _as_int(snapshot.get("rounds")) or 1
    warnings: list[str] = []

    # ---- 1. 不可变快照 -----------------------------------------------------
    # 研究会话必须绑定 FROZEN 快照。TEST_SYNTHETIC 会话共用一行，payload 里
    # 明确写明「非真实行情」，不生成任何合成 K 线。
    snapshot_id = (
        TEST_DATA_MODE if data_mode == TEST_DATA_MODE else f"SNAP-{session_key}"
    )
    snapshot_payload = {
        "kind": "SESSION_ARCHIVE_SNAPSHOT",
        "data_mode": data_mode,
        "disclaimer": snapshot.get("disclaimer"),
        "note": (
            "P2 归档快照：原始 Free Mode 会话未携带行情快照，此 payload 仅记录"
            "数据来源声明，不含任何价格 / K 线；生产会话须由 CentralDataEngine 落真实快照。"
        ),
    }
    payload_digest = _digest(snapshot_payload)
    conn.execute(
        text("""
            INSERT INTO data_snapshots
              (id, session_mode, status, as_of_ts, frozen_at, payload,
               payload_digest, source_ids, meta)
            VALUES
              (:id, :mode, 'FROZEN', :as_of, :as_of, CAST(:payload AS jsonb),
               :digest, :sources, CAST(:meta AS jsonb))
            ON CONFLICT (id) DO NOTHING
        """),
        {
            "id": snapshot_id,
            "mode": str(snapshot.get("mode") or "FREE").upper(),
            "as_of": started_at,
            "payload": _json(snapshot_payload),
            "digest": payload_digest,
            "sources": [data_mode],
            "meta": _json({"immutable": True, "p2_archive": True}),
        },
    )

    # ---- 2. agents（来自真实 records，5 个不同模型家族）---------------------
    agent_models: dict[str, str] = {}
    for rec in records:
        agent_id = str(rec["agent_id"])
        agent_models.setdefault(agent_id, str(rec.get("model_id") or ""))
    for agent_id, model_id in sorted(agent_models.items()):
        display = agent_id.removeprefix("free-").replace("_", " ").title() or agent_id
        conn.execute(
            text("""
                INSERT INTO agents (id, display_name, tier, provider, model_id, config)
                VALUES (:id, :name, 'FREE', 'ollama', :model, CAST(:config AS jsonb))
                ON CONFLICT (id) DO UPDATE SET model_id = EXCLUDED.model_id
            """),
            {
                "id": agent_id,
                "name": display,
                "model": model_id,
                "config": _json({"source": "p2_session_archive", "model_id": model_id}),
            },
        )

    # ---- 3. research_sessions（幂等：复用 uuid，先清子表）------------------
    # symbol / exchange / trigger_reason 是 004 的 NOT NULL 列，而原始 JSON
    # 根本没有这些字段。这里只放显式占位并写进 meta 说明，不冒充真实交易标的。
    placeholder_note = (
        "原始 JSON 不含 symbol / exchange / trigger_reason；此处为 P2 归档占位，"
        "不代表真实交易标的或触发原因。"
    )
    if not snapshot.get("symbol") and not snapshot.get("exchange"):
        warnings.append(placeholder_note)

    meta: dict[str, Any] = {
        "raw_snapshot": dict(snapshot),
        "import": {
            "schema": "011_p2_research_archive",
            "imported_at": datetime.now(UTC).isoformat(),
            "policy": "no inference; original JSON preserved verbatim",
        },
        "placeholder_note": placeholder_note,
        "stages_done": list(snapshot.get("stages_done") or []),
        "result": result,
        "disclaimer": snapshot.get("disclaimer"),
    }

    existing = conn.execute(
        text("SELECT id FROM research_sessions WHERE session_key = :key"),
        {"key": session_key},
    ).scalar()
    session_params = {
        "key": session_key,
        "mode": str(snapshot.get("mode") or "FREE").upper(),
        "account": "DEMO",  # TEST_SYNTHETIC 且规范禁止默认 LIVE
        "trigger": "SESSION_ARCHIVE_IMPORT",
        "symbol": str(snapshot.get("symbol") or "N/A"),
        "exchange": str(snapshot.get("exchange") or data_mode),
        "snapshot": snapshot_id,
        "status": decision_status,
        "rounds_max": max_rounds,
        "current_round": current_round,
        "started": started_at,
        "ended": finished_at,
        "final": final_decision,
        "meta": _json(meta),
        "source_status": source_status,
        "data_mode": data_mode,
        "approval_version": approval_version,
        "proposal_hash": proposal_hash,
    }
    if existing:
        session_uuid = str(existing)
        for child in ("agent_analysis", "debate_messages", "votes", "evidence_packages"):
            conn.execute(
                text(f"DELETE FROM {child} WHERE session_id = :sid"),
                {"sid": session_uuid},
            )
        conn.execute(
            text("""
                UPDATE research_sessions SET
                  mode=:mode, account_target=:account, trigger_reason=:trigger,
                  symbol=:symbol, exchange=:exchange, snapshot_id=:snapshot,
                  status=:status, rounds_max=:rounds_max,
                  current_round=:current_round, started_at=:started,
                  ended_at=:ended, final_decision=:final,
                  meta=CAST(:meta AS jsonb), source_status=:source_status,
                  data_mode=:data_mode, approval_version=:approval_version,
                  proposal_hash=:proposal_hash
                WHERE session_key = :key
            """),
            session_params,
        )
    else:
        session_uuid = str(conn.execute(
            text("""
                INSERT INTO research_sessions
                  (session_key, mode, account_target, trigger_reason, symbol,
                   exchange, snapshot_id, status, rounds_max, current_round,
                   budget_limit_sgd, started_at, ended_at, final_decision,
                   meta, source_status, data_mode, approval_version, proposal_hash)
                VALUES
                  (:key, :mode, :account, :trigger, :symbol, :exchange,
                   :snapshot, :status, :rounds_max, :current_round,
                   0.1000, :started, :ended, :final, CAST(:meta AS jsonb),
                   :source_status, :data_mode, :approval_version, :proposal_hash)
                RETURNING id
            """),
            session_params,
        ).scalar())

    # ---- 4. agent_analysis：30 条真实推理，逐条保留 --------------------------
    total_in = total_out = 0
    all_support: list[Any] = []
    all_oppose: list[Any] = []
    all_query_ids: list[str] = []
    for rec in records:
        agent_id = str(rec["agent_id"])
        stage = str(rec["stage"])
        supporting, opposing, query_ids = _evidence(rec)
        all_support.extend(supporting)
        all_oppose.extend(opposing)
        all_query_ids.extend(query_ids)
        token_in = _as_int(rec.get("input_tokens"))
        token_out = _as_int(rec.get("output_tokens"))
        total_in += token_in
        total_out += token_out
        output = {
            "summary": rec.get("summary"),
            "model_id": rec.get("model_id"),
            "dissent_count": _as_int(rec.get("dissent_count")),
            "api_calls": _as_int(rec.get("api_calls")),
            "input_digest_note": (
                "原存档未记录逐条 LLM 输入摘要；input_digest 为导入时按"
                " session/agent/stage/round/model 确定性重建，不是伪造的原始输入哈希。"
            ),
        }
        conn.execute(
            text("""
                INSERT INTO agent_analysis
                  (session_id, agent_id, stage, round, snapshot_id, input_digest,
                   output, supporting_evidence, opposing_evidence, data_query_ids,
                   token_in, token_out, cost_sgd, latency_ms, created_at)
                VALUES
                  (:sid, :agent, :stage, 1, :snapshot, :digest,
                   CAST(:output AS jsonb), CAST(:supporting AS jsonb),
                   CAST(:opposing AS jsonb), :query_ids,
                   :token_in, :token_out, :cost, :latency, :created)
            """),
            {
                "sid": session_uuid,
                "agent": agent_id,
                "stage": stage,
                "snapshot": snapshot_id,
                "digest": _digest([session_key, agent_id, stage, 1, rec.get("model_id")],
                                  prefix="sha256:reconstructed:"),
                "output": _json(output),
                "supporting": _json(supporting),
                "opposing": _json(opposing),
                "query_ids": query_ids,
                "token_in": token_in,
                "token_out": token_out,
                "cost": _as_decimal(rec.get("actual_cost_sgd")),
                "latency": _latency_ms(rec),
                "created": _parse_ts(rec.get("started_at")) or started_at,
            },
        )

    # ---- 5. debate_messages：debate 阶段的真实输出，不新编内容 ---------------
    debate_rows = 0
    for rec in records:
        if str(rec.get("stage")) != "debate":
            continue
        supporting, opposing, query_ids = _evidence(rec)
        summary = rec.get("summary")
        content = summary if isinstance(summary, str) else _json(summary)
        citations = [
            {
                "query_id": item.get("query_id"),
                "source": item.get("source"),
                "snapshot_id": snapshot_id,
            }
            for item in [*supporting, *opposing]
            if isinstance(item, Mapping)
        ]
        conn.execute(
            text("""
                INSERT INTO debate_messages
                  (session_id, round, from_agent, content, citations,
                   is_dissent, created_at)
                VALUES (:sid, 1, :agent, :content, CAST(:citations AS jsonb),
                        :dissent, :created)
            """),
            {
                "sid": session_uuid,
                "agent": str(rec["agent_id"]),
                "content": content or "",
                "citations": _json(citations),
                "dissent": _as_int(rec.get("dissent_count")) > 0,
                "created": _parse_ts(rec.get("started_at")) or started_at,
            },
        )
        debate_rows += 1

    # ---- 6. votes：原始票型 + 规范决策双列，valid 由版本号推导 ---------------
    for vote in votes:
        decision, original = normalize_decision(vote.get("decision"))
        vote_version = _as_int(vote.get("approval_version")) or None
        vote_hash = str(vote.get("proposal_hash") or "") or None
        digest = vote_hash or proposal_hash or ""
        if not digest:
            raise SnapshotRejected(f"{vote.get('agent_id')} 的票缺少 proposal_hash，拒绝写入")
        # 5/5 契约：方案修订后旧版本票失效。只有与 result 同版本才算有效票。
        is_valid = (
            approval_version is not None
            and vote_version == approval_version
            and vote_hash == proposal_hash
        )
        conn.execute(
            text("""
                INSERT INTO votes
                  (session_id, agent_id, round, decision, proposal_digest,
                   rationale, valid, created_at,
                   original_decision, approval_version, proposal_hash)
                VALUES
                  (:sid, :agent, 1, :decision, :digest, :rationale,
                   :valid, :created, :original, :version, :hash)
            """),
            {
                "sid": session_uuid,
                "agent": str(vote.get("agent_id")),
                "decision": decision,
                "digest": digest,
                "rationale": vote.get("rationale"),
                "valid": is_valid,
                "created": finished_at or started_at,
                "original": original,
                "version": vote_version,
                "hash": vote_hash,
            },
        )

    # ---- 7. evidence_packages：按原始 evidence 聚合，不含量合成数据 ---------
    evidence_payload = {
        "kind": "P2_SESSION_EVIDENCE_AGGREGATE",
        "note": "按原始 records[].summary 的 evidence 聚合，不含全量 K 线或合成行情。",
        "disclaimer": snapshot.get("disclaimer"),
        "record_count": len(records),
        "stages": sorted({str(r.get("stage")) for r in records}),
    }
    conn.execute(
        text("""
            INSERT INTO evidence_packages
              (session_id, snapshot_id, payload, data_query_ids,
               supporting_evidence, opposing_evidence, payload_digest,
               token_estimate, created_at)
            VALUES
              (:sid, :snapshot, CAST(:payload AS jsonb), :query_ids,
               CAST(:supporting AS jsonb), CAST(:opposing AS jsonb),
               :digest, :tokens, :created)
        """),
        {
            "sid": session_uuid,
            "snapshot": snapshot_id,
            "payload": _json(evidence_payload),
            "query_ids": sorted(set(all_query_ids)),
            "supporting": _json(all_support),
            "opposing": _json(all_oppose),
            "digest": _digest(evidence_payload),
            "tokens": total_in + total_out,
            "created": finished_at or started_at,
        },
    )

    return ImportReport(
        session_key=session_key,
        session_uuid=session_uuid,
        snapshot_id=snapshot_id,
        decision_status=decision_status,
        source_status=source_status,
        final_decision=final_decision,
        approval_version=approval_version,
        proposal_hash=proposal_hash,
        agents=len(agent_models),
        analysis_rows=len(records),
        debate_rows=debate_rows,
        vote_rows=len(votes),
        evidence_rows=1,
        total_output_tokens=total_out,
        total_input_tokens=total_in,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# 读回与对账
# ---------------------------------------------------------------------------

def list_sessions(conn: Connection, limit: int = 50) -> list[dict[str, Any]]:
    """只读列出 PG 审计库中的会话摘要（一次聚合查询，不返回记录正文）。

    与 /api/research/free/sessions（读进程内存 + JSON 回放）互补：
    这里读的是关系表，是「审计视图」，不是运行态。
    """
    rows = conn.execute(
        text("""
            SELECT s.session_key, s.status, s.source_status, s.data_mode,
                   s.final_decision, s.approval_version, s.proposal_hash,
                   s.snapshot_id, s.started_at, s.ended_at,
                   (SELECT count(*) FROM agent_analysis a
                      WHERE a.session_id = s.id)                  AS analysis_rows,
                   (SELECT coalesce(sum(a.token_out), 0) FROM agent_analysis a
                      WHERE a.session_id = s.id)                  AS output_tokens,
                   (SELECT count(*) FROM votes v
                      WHERE v.session_id = s.id)                  AS vote_rows,
                   (SELECT count(*) FROM votes v
                      WHERE v.session_id = s.id AND v.valid)      AS valid_votes,
                   (SELECT count(*) FROM debate_messages d
                      WHERE d.session_id = s.id)                  AS debate_rows,
                   (SELECT count(*) FROM evidence_packages e
                      WHERE e.session_id = s.id)                  AS evidence_rows
            FROM research_sessions s
            ORDER BY s.started_at DESC
            LIMIT :limit
        """),
        {"limit": max(1, min(limit, 200))},
    ).mappings().all()
    items: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        for key in ("started_at", "ended_at"):
            if item.get(key) is not None:
                item[key] = str(item[key])
        items.append(item)
    return items


def read_session(conn: Connection, session_key: str) -> dict[str, Any] | None:
    """读回一份会话的可审计摘要；不存在的返回 None。"""
    row = conn.execute(
        text("""
            SELECT id, session_key, mode, status, source_status, data_mode,
                   final_decision, approval_version, proposal_hash,
                   started_at, ended_at, meta, snapshot_id
            FROM research_sessions WHERE session_key = :key
        """),
        {"key": session_key},
    ).mappings().first()
    if row is None:
        return None
    sid = str(row["id"])

    def count(table: str) -> int:
        return int(conn.execute(
            text(f"SELECT count(*) FROM {table} WHERE session_id = :sid"),
            {"sid": sid},
        ).scalar() or 0)

    analysis = conn.execute(
        text("""
            SELECT coalesce(sum(token_in),0) AS tin,
                   coalesce(sum(token_out),0) AS tout,
                   coalesce(sum(cost_sgd),0) AS cost
            FROM agent_analysis WHERE session_id = :sid
        """),
        {"sid": sid},
    ).mappings().first()
    votes = conn.execute(
        text("""
            SELECT agent_id, decision, original_decision, approval_version,
                   proposal_hash, valid
            FROM votes WHERE session_id = :sid ORDER BY agent_id
        """),
        {"sid": sid},
    ).mappings().all()
    return {
        "session_uuid": sid,
        "session_key": row["session_key"],
        "status": row["status"],
        "source_status": row["source_status"],
        "data_mode": row["data_mode"],
        "final_decision": row["final_decision"],
        "approval_version": row["approval_version"],
        "proposal_hash": row["proposal_hash"],
        "snapshot_id": row["snapshot_id"],
        "counts": {
            "agent_analysis": count("agent_analysis"),
            "debate_messages": count("debate_messages"),
            "votes": count("votes"),
            "evidence_packages": count("evidence_packages"),
        },
        "tokens": {
            "input": int(analysis["tin"]),
            "output": int(analysis["tout"]),
        },
        "cost_sgd": str(analysis["cost"]),
        "votes": [dict(v) for v in votes],
        "raw_snapshot": (row["meta"] or {}).get("raw_snapshot"),
    }


def verify_against_snapshot(
    conn: Connection, session_key: str, snapshot: Mapping[str, Any]
) -> dict[str, Any]:
    """JSON ↔ PG 对账：任何不一致都必须显式列出，不能只报「导入成功」。"""
    stored = read_session(conn, session_key)
    if stored is None:
        return {"ok": False, "mismatches": ["PG 中查不到该 session_key"]}
    records = list(snapshot.get("records") or [])
    votes = list(snapshot.get("votes") or [])
    result = snapshot.get("result") or {}
    mismatches: list[str] = []

    expected_out = sum(_as_int(r.get("output_tokens")) for r in records)
    expected_in = sum(_as_int(r.get("input_tokens")) for r in records)
    if stored["tokens"]["output"] != expected_out:
        mismatches.append(f"output_tokens PG={stored['tokens']['output']} JSON={expected_out}")
    if stored["tokens"]["input"] != expected_in:
        mismatches.append(f"input_tokens PG={stored['tokens']['input']} JSON={expected_in}")
    if stored["counts"]["agent_analysis"] != len(records):
        mismatches.append(
            f"agent_analysis PG={stored['counts']['agent_analysis']} JSON={len(records)}")
    if stored["counts"]["votes"] != len(votes):
        mismatches.append(f"votes PG={stored['counts']['votes']} JSON={len(votes)}")
    if stored["source_status"] != str(snapshot.get("status")):
        mismatches.append(
            f"source_status PG={stored['source_status']} JSON={snapshot.get('status')}")
    if stored["final_decision"] != str(result.get("status")):
        mismatches.append(
            f"final_decision PG={stored['final_decision']} JSON={result.get('status')}")
    if stored["proposal_hash"] != str(result.get("proposal_hash") or ""):
        mismatches.append("proposal_hash 与 JSON 不一致")
    if stored["approval_version"] != _as_int(result.get("approval_version")):
        mismatches.append("approval_version 与 JSON 不一致")

    json_original = [normalize_decision(v.get("decision"))[1] for v in votes]
    pg_original = [v["original_decision"] for v in stored["votes"]]
    if sorted(json_original) != sorted(pg_original):
        mismatches.append(
            f"原始票型 PG={sorted(pg_original)} JSON={sorted(json_original)}")

    if stored["raw_snapshot"] != dict(snapshot):
        mismatches.append("meta.raw_snapshot 与原 JSON 不完全一致")

    return {
        "ok": not mismatches,
        "mismatches": mismatches,
        "summary": {
            "session_key": session_key,
            "status": f"{stored['status']} (source={stored['source_status']})",
            "counts": stored["counts"],
            "tokens": stored["tokens"],
            "approval_version": stored["approval_version"],
            "proposal_hash": stored["proposal_hash"],
            "original_votes": pg_original,
            "valid_votes": sum(1 for v in stored["votes"] if v["valid"]),
        },
    }
