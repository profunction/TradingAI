"""追加式审计日志（Phase 6）。

对齐 docs/DATABASE_SCHEMA.md 的 audit_logs 表：
actor_type / actor_id / action / resource / resource_id / before / after / ip_address / created_at。

硬约束：
- 只有 append 与 replay；没有 update/delete 方法，历史不可改。
- 每条事件带 sequence / prev_digest / digest 哈希链，写入 after JSONB 的 _audit 子对象，
  便于事后检测篡改。
- DatabaseAuditLog 只发 INSERT，不给应用 UPDATE/DELETE 权限（DB 层另需 revoke）。
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class AuditEvent:
    """一条审计事件；字段与 audit_logs 表一一对应。"""

    actor_type: str
    actor_id: str
    action: str
    resource: str
    resource_id: str = ""
    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)
    ip_address: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    sequence: int = 0
    prev_digest: str = "0" * 64
    digest: str = ""

    def as_row(self) -> dict[str, Any]:
        """转换成 audit_logs 插入行；哈希链放在 after._audit 中。"""
        after = dict(self.after)
        after["_audit"] = {
            "sequence": self.sequence,
            "prev_digest": self.prev_digest,
            "digest": self.digest,
        }
        return {
            "actor_type": self.actor_type,
            "actor_id": self.actor_id,
            "action": self.action,
            "resource": self.resource,
            "resource_id": self.resource_id,
            "before": json.dumps(self.before, sort_keys=True, ensure_ascii=False, default=str),
            "after": json.dumps(after, sort_keys=True, ensure_ascii=False, default=str),
            "ip_address": self.ip_address,
            "created_at": self.created_at,
        }


def _canonical(event: AuditEvent) -> str:
    payload = {
        "actor_type": event.actor_type, "actor_id": event.actor_id,
        "action": event.action, "resource": event.resource,
        "resource_id": event.resource_id,
        "before": event.before, "after": event.after,
        "ip_address": event.ip_address,
        "created_at": event.created_at.isoformat(),
        "sequence": event.sequence, "prev_digest": event.prev_digest,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def _digest(event: AuditEvent) -> str:
    return hashlib.sha256(_canonical(event).encode("utf-8")).hexdigest()


class AuditStore(Protocol):
    def append(self, event: AuditEvent) -> AuditEvent: ...

    def replay(self) -> tuple[AuditEvent, ...]: ...


class InMemoryAuditStore:
    """单测与本地开发用；只提供 append / replay，不提供任何修改接口。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._events: list[AuditEvent] = []

    def append(self, event: AuditEvent) -> AuditEvent:
        with self._lock:
            previous = self._events[-1].digest if self._events else "0" * 64
            chained = replace(
                event,
                sequence=len(self._events) + 1,
                prev_digest=previous,
                created_at=event.created_at or datetime.now(UTC),
            )
            chained = replace(chained, digest=_digest(chained))
            self._events.append(chained)
            return chained

    def replay(self) -> tuple[AuditEvent, ...]:
        with self._lock:
            return tuple(self._events)


class DatabaseAuditLog:
    """生产审计适配器：仅 INSERT；连接由外部注入，不 import 数据库驱动。

    row 为 AuditEvent.as_row() 的结果，DBAPI 使用 %s 占位符（psycopg2）。
    """

    def __init__(self, connection_factory) -> None:  # type: ignore[no-untyped-def]
        self._connection_factory = connection_factory

    def append(self, event: AuditEvent) -> AuditEvent:
        row = event.as_row()
        conn = self._connection_factory()
        try:
            with conn:  # type: ignore[attr-defined]
                with conn.cursor() as cur:  # type: ignore[attr-defined]
                    cur.execute(
                        """INSERT INTO audit_logs
                           (actor_type, actor_id, action, resource, resource_id,
                            before, after, ip_address, created_at)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (
                            row["actor_type"], row["actor_id"], row["action"],
                            row["resource"], row["resource_id"], row["before"],
                            row["after"], row["ip_address"], row["created_at"],
                        ),
                    )
        finally:
            conn.close()  # type: ignore[attr-defined]
        return event

    def replay(self) -> tuple[AuditEvent, ...]:
        raise NotImplementedError("审计历史由只读账户直连数据库查询，本适配器不提供业务回放")


def verify_chain(events: Sequence[AuditEvent]) -> bool:
    """验证哈希链连续且未被篡改；空链视为有效。"""
    previous = "0" * 64
    for expected_sequence, event in enumerate(events, start=1):
        if event.sequence != expected_sequence or event.prev_digest != previous:
            return False
        if event.digest != _digest(event):
            return False
        previous = event.digest
    return True
