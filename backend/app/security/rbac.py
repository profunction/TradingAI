"""角色权限控制（Phase 6）。

角色：viewer / operator / admin / ai_agent。
权限点：查看、切换模式、改预算、授权 Live、改风控参数、Kill Switch。
硬约束：
- Live 授权必须 admin + 用户二次确认（明确短语 + 5 分钟内 + explicit=True）。
- Kill Switch 允许 operator / admin，viewer 与 AI 均无权限。
- AI 没有任何写权限；即使 AI 自称 admin 也不放行。
- 所有拒绝都返回明确原因，不静默降级。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum


class Role(str, Enum):
    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"
    AI_AGENT = "ai_agent"


class Permission(str, Enum):
    VIEW = "view"
    SWITCH_MODE = "switch_mode"
    EDIT_BUDGET = "edit_budget"
    AUTHORIZE_LIVE = "authorize_live"
    EDIT_RISK = "edit_risk"
    KILL_SWITCH = "kill_switch"


WRITE_PERMISSIONS = frozenset(
    {Permission.SWITCH_MODE, Permission.EDIT_BUDGET,
     Permission.AUTHORIZE_LIVE, Permission.EDIT_RISK, Permission.KILL_SWITCH}
)

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.VIEWER: frozenset({Permission.VIEW}),
    Role.OPERATOR: frozenset({
        Permission.VIEW, Permission.SWITCH_MODE, Permission.EDIT_BUDGET,
        Permission.KILL_SWITCH,
    }),
    Role.ADMIN: frozenset(Permission),
    Role.AI_AGENT: frozenset({Permission.VIEW}),
}

LIVE_CONFIRMATION_PHRASE = "AUTHORIZE LIVE"
CONFIRMATION_TTL_SECONDS = 300


class PermissionDenied(PermissionError):
    """越权或缺少二次确认。"""


@dataclass(frozen=True)
class LiveConfirmation:
    """用户二次确认凭证；不存储密钥或账户资料。"""

    confirmed_by: str
    confirmed_at: datetime
    phrase: str = LIVE_CONFIRMATION_PHRASE
    explicit: bool = True


class RBAC:
    """确定性权限判定；不依赖 AI 判断，也不允许配置把 AI 提权。"""

    def check(self, role: Role | str, permission: Permission | str) -> bool:
        try:
            resolved_role = Role(role)
            resolved_permission = Permission(permission)
        except ValueError:
            return False
        return resolved_permission in ROLE_PERMISSIONS.get(resolved_role, frozenset())

    def require(self, role: Role | str, permission: Permission | str) -> None:
        if not self.check(role, permission):
            raise PermissionDenied(f"角色 {role} 无权执行 {permission}")

    def assert_no_ai_write(self, role: Role | str) -> None:
        """AI 只允许 VIEW；任何写权限请求一律拒绝。"""
        try:
            resolved = Role(role)
        except ValueError as exc:
            raise PermissionDenied(f"未知角色 {role}") from exc
        if resolved == Role.AI_AGENT and any(
            self.check(resolved, permission) for permission in WRITE_PERMISSIONS
        ):
            raise PermissionDenied("AI 不具备任何写权限")

    def authorize_live(
        self,
        role: Role | str,
        confirmation: LiveConfirmation | None,
        now: datetime | None = None,
    ) -> tuple[bool, str]:
        """Live 授权：admin + 明确短语 + explicit + 5 分钟内确认，缺一不可。"""
        self.assert_no_ai_write(role)
        if not self.check(role, Permission.AUTHORIZE_LIVE):
            return False, f"角色 {role} 无权授权 Live"
        if confirmation is None:
            return False, "Live 授权必须由用户二次确认"
        if not confirmation.explicit:
            return False, "二次确认必须显式完成"
        if confirmation.phrase != LIVE_CONFIRMATION_PHRASE:
            return False, "二次确认短语不匹配"
        if not confirmation.confirmed_by.strip():
            return False, "确认人不能为空"
        current = now or datetime.now(UTC)
        confirmed_at = confirmation.confirmed_at
        if confirmed_at.tzinfo is None:
            return False, "确认时间必须带时区"
        age = current - confirmed_at
        if age < timedelta(0) or age > timedelta(seconds=CONFIRMATION_TTL_SECONDS):
            return False, "二次确认已过期或时间非法"
        return True, "已通过 admin 角色与用户二次确认"
