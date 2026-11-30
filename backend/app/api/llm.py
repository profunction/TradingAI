"""付费 AI 就绪状态与真实探测 —— 5 个槽位的接线层。

两个端点职责严格分开：

- `GET /api/llm/providers` **不发任何网络请求**，只读环境变量与历史记账，
  报告「key 是否配置 / 模型标识 / 最近一次真实调用的结果」。不臆测可用性。
- `POST /api/llm/probe?slot=xxx` 才真正调用一次（max_tokens=16），把 tokens、
  实际费用、延迟写进 `api_usage`。失败同样记账，保证花费与故障都可追溯。

配额类错误（余额为 0）与网络故障分开归类，避免把「没钱」说成「服务挂了」。
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from backend.app.api import require_view
from backend.app.db import records
from backend.app.llm.cloud_adapter import PAID_MODEL_SLOTS, resolve_model_id
from backend.app.security.rbac import PermissionDenied

router = APIRouter()

PROBE_MAX_TOKENS = 16
PROBE_PROMPT = "Reply with exactly: OK"

# 探测串行化：并发探测会让预算记账互相踩。
_PROBE_LOCK = threading.Lock()

# litellm 的 gemini provider 读 GEMINI_API_KEY，本项目 .env 用 GOOGLE_API_KEY。
os.environ.setdefault("GEMINI_API_KEY", os.environ.get("GOOGLE_API_KEY", ""))


def _role_or_403(role: str) -> None:
    try:
        require_view(role)
    except PermissionDenied as exc:
        raise HTTPException(
            status_code=403,
            detail={"error": "RBAC_DENIED", "message": str(exc)},
        ) from exc


def _slot_by_id(slot_id: str):
    for slot in PAID_MODEL_SLOTS:
        if slot.slot == slot_id:
            return slot
    raise HTTPException(
        status_code=404,
        detail={"error": "SLOT_NOT_FOUND", "slot": slot_id,
                "known": [s.slot for s in PAID_MODEL_SLOTS]},
    )


def _key_configured(slot) -> bool:
    return bool((os.environ.get(slot.key_env) or "").strip())


def _classify_error(exc: Exception) -> str:
    """把供应商错误归类成稳定代码，供 GUI 展示与统计。"""
    text = f"{type(exc).__name__}: {exc}".lower()
    if "credit_balance_exhausted" in text or "insufficient_quota" in text or "no credits" in text:
        return "NO_CREDIT"
    if "invalid_api_key" in text or "authentication" in text or "401" in text:
        return "AUTH_FAILED"
    if "rate limit" in text or "429" in text:
        return "RATE_LIMITED"
    if "503" in text or "serviceunavailable" in text or "high demand" in text:
        return "PROVIDER_UNAVAILABLE"
    if "timeout" in text or "timed out" in text:
        return "TIMEOUT"
    if "not installed" in text:
        return "LITELLM_MISSING"
    return "ERROR"


@router.get("/api/llm/providers")
def llm_providers(role: str = "viewer") -> dict:
    """5 个付费槽位的配置与最近一次真实探测结果（只读，不发请求）。"""
    _role_or_403(role)

    try:
        history = records.recent_api_usage(limit=200)
        history_error = None
    except records.RecordWriteError as exc:
        history = []
        history_error = str(exc)

    last_by_provider: dict[str, dict[str, Any]] = {}
    for row in history:  # 已按 id 倒序，首次出现即为最新
        last_by_provider.setdefault(row["provider"], row)

    configured = sum(1 for slot in PAID_MODEL_SLOTS if _key_configured(slot))
    return {
        "required_for_hybrid": len(PAID_MODEL_SLOTS),
        "configured": configured,
        "hybrid_ready": configured == len(PAID_MODEL_SLOTS),
        "note": (
            "Hybrid 需要 5 个付费 AI 全部同意才能授权新开仓；"
            "缺少任一 key 时保持锁定，不减少投票人数。"
        ),
        "slots": [
            {
                "slot": slot.slot,
                "provider": slot.provider,
                "key_env": slot.key_env,
                "key_configured": _key_configured(slot),
                "model_id": resolve_model_id(slot),
                "last_probe": last_by_provider.get(slot.provider),
            }
            for slot in PAID_MODEL_SLOTS
        ],
        "history_error": history_error,
    }


@router.get("/api/llm/spend")
def llm_spend(role: str = "viewer") -> dict:
    """真实累计花费（来自 api_usage 表，不是预算配置值）。"""
    _role_or_403(role)
    try:
        return records.spend_totals()
    except records.RecordWriteError as exc:
        raise HTTPException(
            status_code=503,
            detail={"error": "DB_UNAVAILABLE", "message": str(exc)},
        ) from exc


@router.post("/api/llm/probe")
def llm_probe(
    slot: str = Query(..., description="槽位 id，见 /api/llm/providers"),
    role: str = "viewer",
) -> dict:
    """对指定槽位做一次真实最小调用，并记账。

    会真实产生费用（max_tokens=16，通常 < $0.001）。失败也写 api_usage，
    让「这次探测花了几毛、为什么失败」可追溯。
    """
    _role_or_403(role)
    target = _slot_by_id(slot)

    if not _key_configured(target):
        raise HTTPException(
            status_code=400,
            detail={
                "error": "KEY_NOT_CONFIGURED",
                "slot": target.slot,
                "key_env": target.key_env,
                "message": f"{target.key_env} 为空，未发起任何请求",
            },
        )

    model_id = resolve_model_id(target)
    request_id = uuid.uuid4().hex

    with _PROBE_LOCK:
        started = time.time()
        try:
            import litellm

            litellm.suppress_debug_info = True
            response = litellm.completion(
                model=model_id,
                messages=[{"role": "user", "content": PROBE_PROMPT}],
                max_tokens=PROBE_MAX_TOKENS,
                timeout=45,
            )
            latency_ms = int((time.time() - started) * 1000)
            usage = getattr(response, "usage", None)
            input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
            output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
            try:
                cost = float(litellm.completion_cost(completion_response=response))
            except Exception:  # noqa: BLE001 - 费率表缺该模型时不假装知道价格
                cost = 0.0
            content = (response.choices[0].message.content or "")[:60]

            status_code = "ok"
            error_code = None
            payload = {
                "slot": target.slot,
                "provider": target.provider,
                "model_id": model_id,
                "request_id": request_id,
                "ok": True,
                "status": status_code,
                "latency_ms": latency_ms,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "actual_cost": cost,
                "reply": content,
            }
        except Exception as exc:  # noqa: BLE001 - 供应商异常必须原样归类后回传
            latency_ms = int((time.time() - started) * 1000)
            error_code = _classify_error(exc)
            input_tokens = 0
            output_tokens = 0
            cost = 0.0
            status_code = f"error:{error_code}"
            payload = {
                "slot": target.slot,
                "provider": target.provider,
                "model_id": model_id,
                "request_id": request_id,
                "ok": False,
                "status": status_code,
                "error": error_code,
                "message": f"{type(exc).__name__}: {str(exc)[:300]}",
                "latency_ms": latency_ms,
            }

        # 记账：成功与失败都写，审计才有意义。
        # call_status 受 CHECK 约束只有 OK/ERROR/BUDGET_REJECTED，细分原因写 error_code。
        try:
            usage_id = records.insert_api_usage(
                provider=target.provider,
                model_id=model_id,
                request_id=request_id,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                actual_cost=cost,
                call_status="OK" if error_code is None else "ERROR",
                error_code=error_code,
                api_calls=1,
            )
            payload["api_usage_id"] = usage_id
        except records.RecordWriteError as exc:
            payload["record_error"] = str(exc)

    return payload
