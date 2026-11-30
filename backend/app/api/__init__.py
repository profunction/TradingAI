"""API 层：权限判定与路由集合。

本文件只依赖标准库与 security.rbac（纯 Python），因此即使本机没有 FastAPI，
权限逻辑也能被真实单测覆盖。路由模块单独放在 routes.py，需要 FastAPI 才能导入。

安全说明：当前请求角色来自 X-Role 请求头，仅用于本地回环环境的工程骨架，
不是完整身份认证。公网暴露前必须接入真实身份体系（Phase 6 后续）。
"""

from __future__ import annotations

from backend.app.security.rbac import (
    RBAC,
    Permission,
    PermissionDenied,
    Role,
)

# 若 data-analyst 的 RBAC 已加入 KILL_SWITCH 权限点则自动启用严格校验；
# 未加入时仅放行 operator/admin 且拒绝 viewer/ai_agent，并在响应中如实标注。
KILL_SWITCH_PERMISSION = getattr(Permission, "KILL_SWITCH", None)
_RBAC = RBAC()

KILL_SWITCH_ROLES = frozenset({Role.OPERATOR, Role.ADMIN})


def authorize_kill_switch(role: str | Role) -> str:
    """校验 Kill Switch 权限，返回实际使用的权限模型名称。"""
    _RBAC.assert_no_ai_write(role)
    try:
        resolved = Role(role)
    except ValueError as exc:
        raise PermissionDenied(f"未知角色: {role}") from exc
    if resolved not in KILL_SWITCH_ROLES:
        raise PermissionDenied(f"角色 {role} 无权触发 Kill Switch")
    if KILL_SWITCH_PERMISSION is not None:
        _RBAC.require(resolved, KILL_SWITCH_PERMISSION)
        return "kill_switch"
    # 兼容尚未定义 KILL_SWITCH 的 RBAC 版本：只按角色放行，不做静默提权。
    if not _RBAC.check(resolved, Permission.VIEW):
        raise PermissionDenied(f"角色 {role} 缺少基础 VIEW 权限")
    return "role_only_fallback"


def require_view(role: str | Role) -> None:
    """只读端点的最小权限校验。"""
    _RBAC.require(role, Permission.VIEW)


__all__ = ["authorize_kill_switch", "require_view", "KILL_SWITCH_PERMISSION", "KILL_SWITCH_ROLES"]
