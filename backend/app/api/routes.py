"""Phase 6 API 路由：Kill Switch 闭环、OMS 状态、交易所探针清单。

安全约定：
- 所有端点经 RBAC 校验；Kill Switch 仅 operator/admin，AI/viewer 一律拒绝。
- 端点只返回真实状态：撤销计数来自 OMS.kill_switch()，探针清单默认全 UNVERIFIED。
- 不联网、不写密钥、不伪造成交或已验证状态。
- X-Role 头是当前骨架的角色来源，不是完整身份认证；禁止公网暴露。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException

from backend.app.api import authorize_kill_switch, require_view
from backend.app.execution.oms import OMS
from backend.app.security.rbac import PermissionDenied

router = APIRouter()

# 进程内真实 OMS 实例；测试可通过 dependency_overrides 注入替身。
_oms = OMS()


def get_oms() -> OMS:
    """返回唯一的 OMS 实例，避免多处下单路径。"""
    return _oms


def _role_or_403(role: str) -> None:
    """把 RBAC 拒绝映射为明确 403，不静默降级。"""
    try:
        require_view(role)
    except PermissionDenied as exc:
        raise HTTPException(
            status_code=403,
            detail={"error": "RBAC_DENIED", "message": str(exc)},
        ) from exc


@router.post("/api/oms/kill-switch")
def kill_switch(
    role: str = Header(default="viewer", alias="X-Role"),
    oms: OMS = Depends(get_oms),
) -> dict:
    """紧急停止：撤销未终态订单并锁定 Live，返回真实撤销计数。"""
    try:
        permission_model = authorize_kill_switch(role)
    except PermissionDenied as exc:
        raise HTTPException(
            status_code=403,
            detail={"error": "RBAC_DENIED", "message": str(exc)},
        ) from exc

    try:
        cancelled = oms.kill_switch()
        live_locked = not oms.live.enabled
    except Exception as exc:  # noqa: BLE001 - 必须如实返回失败，禁止伪造成功
        raise HTTPException(
            status_code=500,
            detail={"error": "KILL_SWITCH_FAILED", "message": type(exc).__name__},
        ) from exc

    return {
        "status": "ok",
        "cancelled": cancelled,
        "live_locked": live_locked,
        "permission_model": permission_model,
        "note": "仅表示本地订单已撤销且 Live 已锁定；止损不保证实际成交价格。",
    }


@router.get("/api/oms/status")
def oms_status(
    role: str = Header(default="viewer", alias="X-Role"),
    oms: OMS = Depends(get_oms),
) -> dict:
    """返回 OMS 真实状态；无订单时就是 0，不生成任何示例数据。"""
    _role_or_403(role)
    return {
        "orders_total": len(oms.orders),
        "demo_positions": len([q for q in oms.demo.positions.values() if q > 0]),
        "live_positions": len([q for q in oms.live.positions.values() if q > 0]),
        "demo_cash": str(oms.demo.cash),
        "live_enabled": oms.live.enabled,
        "live_locked": not oms.live.enabled,
    }


@router.get("/api/exchange/sources")
def exchange_sources(
    role: str = Header(default="viewer", alias="X-Role"),
) -> dict:
    """返回数据源探针清单（不联网）；所有条目默认 UNVERIFIED/enabled=false。"""
    _role_or_403(role)
    from scripts.probe_sources import build_probe_manifest

    return {
        "network_access": "NONE",
        "sources": build_probe_manifest(),
        "note": "清单不是验证结果；未实测前任何来源不得显示为已连接。",
    }
