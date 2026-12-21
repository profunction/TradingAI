"""PostgreSQL 记账层 —— 付费 AI 调用与研究会话的持久化写入面。

为什么需要：`api_usage` / `research_sessions` / `agent_analysis` / `votes` /
`debate_messages` 这几张表在 Phase 1 就建好了（5433 上确认存在），但一直没有代码
写入，导致「AI 花费可追溯、证据可审计」只停留在 schema 上。本模块补上最小写入面。

约束：
- 全部参数化 SQL，不做字符串拼接。
- 只写标识（provider / model_id / agent_id），**永不写密钥或请求正文**。
- 连接复用单个 Engine；写失败不静默吞掉，返回 None 并把原因交给调用方呈现。
- `actual_cost` / `estimated_cost` 用 Decimal 进出，避免浮点累加误差。
"""

from __future__ import annotations

import threading
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from backend.app.config import get_settings

_ENGINE: Engine | None = None
_LOCK = threading.Lock()


class RecordWriteError(RuntimeError):
    """记账写入失败；调用方必须把它呈现出来，不能当成成功。"""


def get_engine() -> Engine:
    """进程内复用 Engine；密码只在 DSN 里，不出现在任何日志。"""
    global _ENGINE
    with _LOCK:
        if _ENGINE is None:
            settings = get_settings()
            _ENGINE = create_engine(
                settings.sqlalchemy_url,
                pool_pre_ping=True,
                pool_size=5,
                max_overflow=5,
                connect_args={"connect_timeout": 5},
            )
        return _ENGINE


def insert_api_usage(
    *,
    provider: str,
    model_id: str,
    request_id: str,
    input_tokens: int,
    output_tokens: int,
    actual_cost: Decimal | float,
    call_status: str,
    session_id: str | None = None,
    agent_id: str | None = None,
    cached_tokens: int = 0,
    reasoning_tokens: int = 0,
    api_calls: int = 1,
    data_query_count: int = 0,
    estimated_cost: Decimal | float | None = None,
    error_code: str | None = None,
) -> int:
    """写一条真实调用记录，返回自增 id。失败抛 RecordWriteError。

    `call_status` 受 CHECK 约束，只能是 OK / ERROR / BUDGET_REJECTED（迁移 001 定义）；
    细分原因放 `error_code`（迁移 010 新增），这样「没余额」与「超时」在库里分得开。
    """
    if call_status not in {"OK", "ERROR", "BUDGET_REJECTED"}:
        raise RecordWriteError(
            f"call_status={call_status!r} 违反 api_usage_call_status_check，"
            "只允许 OK / ERROR / BUDGET_REJECTED"
        )

    sql = text(
        """
        INSERT INTO api_usage (
            session_id, agent_id, request_id, provider, model_id,
            input_tokens, output_tokens, cached_tokens, reasoning_tokens,
            api_calls, data_query_count, actual_cost, estimated_cost, call_status, error_code
        ) VALUES (
            :session_id, :agent_id, :request_id, :provider, :model_id,
            :input_tokens, :output_tokens, :cached_tokens, :reasoning_tokens,
            :api_calls, :data_query_count, :actual_cost, :estimated_cost, :call_status, :error_code
        )
        RETURNING id
        """
    )
    params: dict[str, Any] = {
        "session_id": session_id,
        "agent_id": agent_id,
        "request_id": request_id,
        "provider": provider,
        "model_id": model_id,
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "cached_tokens": int(cached_tokens),
        "reasoning_tokens": int(reasoning_tokens),
        "api_calls": int(api_calls),
        "data_query_count": int(data_query_count),
        "actual_cost": Decimal(str(actual_cost)),
        "estimated_cost": Decimal(
            str(estimated_cost if estimated_cost is not None else actual_cost)
        ),
        "call_status": call_status,
        "error_code": error_code,
    }
    try:
        with get_engine().begin() as connection:
            row = connection.execute(sql, params).fetchone()
    except Exception as exc:  # noqa: BLE001 - 记账失败必须显式暴露
        raise RecordWriteError(f"{type(exc).__name__}: {exc}") from exc
    if row is None:
        raise RecordWriteError("INSERT 未返回 id")
    return int(row[0])


def recent_api_usage(limit: int = 20) -> list[dict[str, Any]]:
    """最近若干条调用记录（用于 GUI 展示真实花费，不聚合、不估算）。"""
    sql = text(
        """
        SELECT id, provider, model_id, input_tokens, output_tokens,
               actual_cost, estimated_cost, call_status, error_code, called_at
        FROM api_usage
        ORDER BY id DESC
        LIMIT :limit
        """
    )
    try:
        with get_engine().connect() as connection:
            rows = connection.execute(sql, {"limit": max(1, min(limit, 200))}).mappings().all()
    except Exception as exc:  # noqa: BLE001
        raise RecordWriteError(f"{type(exc).__name__}: {exc}") from exc

    return [
        {
            "id": row["id"],
            "provider": row["provider"],
            "model_id": row["model_id"],
            "input_tokens": row["input_tokens"],
            "output_tokens": row["output_tokens"],
            # Decimal 不能直接 JSON 序列化
            "actual_cost": float(row["actual_cost"]) if row["actual_cost"] is not None else None,
            "estimated_cost": (
                float(row["estimated_cost"]) if row["estimated_cost"] is not None else None
            ),
            "call_status": row["call_status"],
            "error_code": row["error_code"],
            "called_at": row["called_at"].isoformat() if row["called_at"] else None,
        }
        for row in rows
    ]


def spend_totals() -> dict[str, Any]:
    """当日 / 当月真实累计花费（来自 api_usage，不是预算配置值）。"""
    sql = text(
        """
        SELECT
            COALESCE(SUM(actual_cost) FILTER (WHERE called_at::date = CURRENT_DATE), 0) AS today,
            COALESCE(SUM(actual_cost) FILTER (
                WHERE date_trunc('month', called_at) = date_trunc('month', CURRENT_DATE)
            ), 0) AS month,
            COUNT(*) FILTER (WHERE called_at::date = CURRENT_DATE) AS calls_today,
            COUNT(*) AS calls_total
        FROM api_usage
        """
    )
    try:
        with get_engine().connect() as connection:
            row = connection.execute(sql).mappings().one()
    except Exception as exc:  # noqa: BLE001
        raise RecordWriteError(f"{type(exc).__name__}: {exc}") from exc
    return {
        "today_sgd": float(row["today"]),
        "month_sgd": float(row["month"]),
        "calls_today": int(row["calls_today"]),
        "calls_total": int(row["calls_total"]),
    }
