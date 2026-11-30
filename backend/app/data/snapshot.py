"""不可变快照管理器 SnapshotManager（Central Data Engine / M03，Phase 1）。

设计依据：docs/DATA_CENTER.md §4（标识、状态机、冻结、TTL、不可变性、
会话绑定、方案 digest 变化作废旧票）与 data-analyst 的 snapshot_id 硬契约。

标识格式：SNP-{yyyyMMddTHHmmssSSSZ}-{FREE|HYBRID|SYSTEM}-{SEQ:04d}
状态机：  OPEN → FROZEN → EXPIRED | INVALID

硬约束：
- 纯标准库；冻结后 payload 与 payload_digest 禁止修改（对齐 DDL 的
  fn_snapshot_immutable trigger），篡改可经 verify_integrity() 检出并作废。
- 不联网、不伪造行情；空载荷禁止冻结。
- 研究会话强制绑定同一 FROZEN 快照；方案 digest 变化即旧票失效。
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any

from backend.app.data.quality import sha256_hex, ttl_ms_for

UTC = UTC

SNAPSHOT_ID_PATTERN = r"^SNP-(\d{8}T\d{9}Z)-(FREE|HYBRID|SYSTEM)-(\d{4})$"
_SNAPSHOT_ID_RE = re.compile(SNAPSHOT_ID_PATTERN)

DEFAULT_SNAPSHOT_TTL_MS = 5_000

# payload 顶层键 → 数据类型，用于推断最短 TTL（DATA_CENTER.md §4.3）
CHANNEL_BY_PAYLOAD_KEY: dict[str, str] = {
    "prices": "tick", "price": "tick", "ticks": "tick",
    "orderbooks": "orderbook", "orderbook": "orderbook",
    "fx_rates": "fx_rate", "fx": "fx_rate",
    "candles": "candle_closed", "candle": "candle_closed",
    "fees": "fees", "fee": "fees",
    "news": "news", "sentiment": "sentiment",
    "macro": "macro", "onchain": "onchain",
}


class SnapshotMode(str, Enum):
    """快照所属会话模式（与 data-analyst 硬契约一致，使用全大写）。"""

    FREE = "FREE"
    HYBRID = "HYBRID"
    SYSTEM = "SYSTEM"


class SnapshotStatus(str, Enum):
    """快照生命周期四态。"""

    OPEN = "OPEN"          # 正在收集，不得用于研究
    FROZEN = "FROZEN"      # 已计算 digest，不可变，供一轮研究使用
    EXPIRED = "EXPIRED"    # 超过 TTL 或市场跳变超阈值
    INVALID = "INVALID"    # 数据错误 / digest 不匹配 / 方案被修改


ALLOWED_TRANSITIONS: dict[SnapshotStatus, frozenset[SnapshotStatus]] = {
    SnapshotStatus.OPEN: frozenset({
        SnapshotStatus.FROZEN, SnapshotStatus.INVALID,
    }),
    SnapshotStatus.FROZEN: frozenset({
        SnapshotStatus.EXPIRED, SnapshotStatus.INVALID,
    }),
    SnapshotStatus.EXPIRED: frozenset({SnapshotStatus.INVALID}),
    SnapshotStatus.INVALID: frozenset(),
}


class SnapshotError(Exception):
    """快照相关错误基类。"""


class SnapshotStateError(SnapshotError):
    """非法状态迁移。"""


class SnapshotBindingError(SnapshotError):
    """会话 / 产物引用了与绑定不一致的 snapshot_id。"""


class SnapshotIntegrityError(SnapshotError):
    """载荷与摘要不匹配。"""


def _format_stamp(dt: datetime) -> str:
    """UTC 毫秒时间戳：yyyyMMddTHHmmssSSSZ。"""
    utc = dt.astimezone(UTC)
    return utc.strftime("%Y%m%dT%H%M%S") + f"{utc.microsecond // 1000:03d}Z"


def parse_snapshot_id(snapshot_id: str) -> dict[str, str]:
    """校验并返回 {stamp, mode, seq}；非法格式抛 ValueError。"""
    match = _SNAPSHOT_ID_RE.match(snapshot_id or "")
    if not match:
        raise ValueError(f"invalid snapshot_id format: {snapshot_id!r}")
    return {"stamp": match.group(1), "mode": match.group(2), "seq": match.group(3)}


def infer_channels(payload: dict[str, Any]) -> tuple[str, ...]:
    """从 payload 顶层键推断数据类型；未知键忽略，不猜测行情。"""
    channels = []
    for key in payload:
        channel = CHANNEL_BY_PAYLOAD_KEY.get(key)
        if channel:
            channels.append(channel)
    return tuple(sorted(set(channels)))


def _min_ttl_seconds(channels: Iterable[str]) -> float:
    """取所有字段中最短 TTL（DATA_CENTER.md §4.2：快照 TTL = 最短字段 TTL）。"""
    positive = [ttl_ms_for(ch) for ch in channels if ttl_ms_for(ch) > 0]
    return (min(positive) if positive else DEFAULT_SNAPSHOT_TTL_MS) / 1000.0


@dataclass
class Snapshot:
    """不可变数据快照。

    freeze() 后 _immutable=True，__setattr__ 保护 payload / digest / id /
    mode / as_of_ts；状态字段（status / expires_at / frozen_at）仍可更新，
    对应 DATABASE_SCHEMA.md「只允许 INSERT 与状态字段更新」。
    """

    id: str
    mode: SnapshotMode
    status: SnapshotStatus
    as_of_ts: datetime
    payload: dict[str, Any]
    payload_digest: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    frozen_at: datetime | None = None
    expires_at: datetime | None = None
    source_ids: tuple[str, ...] = ()
    clock_offset_ms: int = 0
    meta: dict[str, Any] = field(default_factory=dict)
    _immutable: bool = field(default=False, repr=False, compare=False)

    _PROTECTED = frozenset({
        "payload", "payload_digest", "id", "mode", "as_of_ts", "source_ids",
    })

    def __setattr__(self, name: str, value: Any) -> None:
        if name in self._PROTECTED and self.__dict__.get("_immutable", False):
            raise AttributeError(
                f"snapshot payload/digest is immutable: cannot modify {name!r}"
            )
        super().__setattr__(name, value)

    def verify_integrity(self) -> bool:
        """重算 digest 与现存摘要比较；payload 被篡改即可检出（验收 T10）。"""
        if not self.payload_digest:
            return False
        return sha256_hex(self.payload) == self.payload_digest

    def is_usable(self, *, now: datetime | None = None) -> bool:
        """仅 FROZEN、digest 匹配且未过期时可用于研究 / 授权。"""
        if self.status is not SnapshotStatus.FROZEN:
            return False
        if not self.verify_integrity():
            return False
        moment = now or datetime.now(UTC)
        if self.expires_at is not None and moment >= self.expires_at:
            return False
        return True

    def describe(self) -> dict[str, Any]:
        """供 GUI / 查询接口的安全摘要，不含 payload 明细。"""
        return {
            "snapshot_id": self.id,
            "mode": self.mode.value,
            "status": self.status.value,
            "as_of_ts": self.as_of_ts.isoformat(),
            "payload_digest": self.payload_digest,
            "frozen_at": self.frozen_at.isoformat() if self.frozen_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "immutable": self._immutable,
            "source_ids": list(self.source_ids),
            "clock_offset_ms": self.clock_offset_ms,
        }


class SnapshotManager:
    """快照的创建 / 冻结 / 过期 / 失效 / 会话绑定。

    Cloud-First：当前快照用内存字典保存；目标电脑按 DATA_CENTER.md §4.2
    写 Redis `snap:current`（TTL = 快照最短 TTL）并落库 data_snapshots。
    """

    def __init__(self, *, now_fn: Callable[[], datetime] | None = None) -> None:
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self._snapshots: dict[str, Snapshot] = {}
        self._seq_by_stamp: dict[str, int] = {}
        self._current_id: str | None = None
        self._session_snapshot: dict[str, str] = {}
        self._session_proposal: dict[str, str] = {}
        self._votes_invalidated: set[str] = set()
        self._frozen_events: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 创建与冻结
    # ------------------------------------------------------------------

    def open(
        self,
        mode: SnapshotMode | str,
        payload: dict[str, Any],
        *,
        as_of_ts: datetime | None = None,
        source_ids: Iterable[str] = (),
        clock_offset_ms: int = 0,
        meta: dict[str, Any] | None = None,
    ) -> Snapshot:
        """创建 OPEN 快照；同一毫秒内 SEQ 自增，保证 ID 唯一可排序。"""
        resolved = mode if isinstance(mode, SnapshotMode) else SnapshotMode(str(mode).upper())
        moment = as_of_ts or self._now_fn()
        stamp = _format_stamp(moment)
        seq = self._seq_by_stamp.get(stamp, 0) + 1
        self._seq_by_stamp[stamp] = seq
        snapshot_id = f"SNP-{stamp}-{resolved.value}-{seq:04d}"
        snapshot = Snapshot(
            id=snapshot_id,
            mode=resolved,
            status=SnapshotStatus.OPEN,
            as_of_ts=moment.astimezone(UTC),
            payload=copy.deepcopy(payload),
            source_ids=tuple(source_ids),
            clock_offset_ms=clock_offset_ms,
            meta=copy.deepcopy(meta or {}),
        )
        self._snapshots[snapshot_id] = snapshot
        return snapshot

    def freeze(self, snapshot_id: str, *, now: datetime | None = None) -> Snapshot:
        """冻结快照：计算 digest、设置最短 TTL、置为不可变、写 snap:current。

        空载荷禁止冻结，避免产生看似有效但无任何数据的快照。
        """
        snapshot = self._require(snapshot_id)
        self._transition(snapshot, SnapshotStatus.FROZEN)
        if not snapshot.payload:
            raise SnapshotStateError("cannot freeze an empty snapshot payload")
        moment = now or self._now_fn()
        channels = infer_channels(snapshot.payload)
        ttl_seconds = _min_ttl_seconds(channels)
        snapshot.payload_digest = sha256_hex(snapshot.payload)
        snapshot.frozen_at = moment
        snapshot.expires_at = moment + timedelta(seconds=ttl_seconds)
        snapshot.meta["channels"] = list(channels)
        snapshot.meta["ttl_seconds"] = ttl_seconds
        snapshot._immutable = True
        self._current_id = snapshot_id
        self._frozen_events.append({
            "event": "snapshot_frozen",
            "snapshot_id": snapshot_id,
            "payload_digest": snapshot.payload_digest,
            "expires_at": snapshot.expires_at.isoformat(),
        })
        return snapshot

    def _transition(self, snapshot: Snapshot, target: SnapshotStatus) -> None:
        """校验状态迁移，禁止 EXPIRED/INVALID 复活为 FROZEN。"""
        allowed = ALLOWED_TRANSITIONS.get(snapshot.status, frozenset())
        if target not in allowed:
            raise SnapshotStateError(
                f"illegal snapshot transition: {snapshot.status.value} -> {target.value}"
            )
        snapshot.status = target

    def expire(self, snapshot_id: str) -> Snapshot:
        """标记 EXPIRED（TTL 超时 / 价格跳变），并作废该会话已完成投票。"""
        snapshot = self._require(snapshot_id)
        self._transition(snapshot, SnapshotStatus.EXPIRED)
        self._invalidate_votes_for(snapshot_id)
        return snapshot

    def invalidate(self, snapshot_id: str, *, reason: str = "") -> Snapshot:
        """标记 INVALID（数据错误 / digest 不匹配 / 方案被修改）。"""
        snapshot = self._require(snapshot_id)
        self._transition(snapshot, SnapshotStatus.INVALID)
        snapshot.meta["invalid_reason"] = reason
        self._invalidate_votes_for(snapshot_id)
        return snapshot

    def refresh(self, snapshot_id: str, *, now: datetime | None = None) -> Snapshot:
        """按 TTL 自动过期；返回最新状态的快照。"""
        snapshot = self._require(snapshot_id)
        moment = now or self._now_fn()
        if (
            snapshot.status is SnapshotStatus.FROZEN
            and snapshot.expires_at is not None
            and moment >= snapshot.expires_at
        ):
            self.expire(snapshot_id)
        return snapshot

    def validate_integrity(self, snapshot_id: str) -> bool:
        """重算 digest；不匹配则自动置 INVALID 并返回 False（验收 T10）。"""
        snapshot = self._require(snapshot_id)
        if snapshot.verify_integrity():
            return True
        if snapshot.status is not SnapshotStatus.INVALID:
            self.invalidate(snapshot_id, reason="PAYLOAD_DIGEST_MISMATCH")
        return False

    def _require(self, snapshot_id: str) -> Snapshot:
        snapshot = self._snapshots.get(snapshot_id)
        if snapshot is None:
            raise SnapshotError(f"snapshot not found: {snapshot_id!r}")
        return snapshot

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    def get(self, snapshot_id: str) -> Snapshot | None:
        return self._snapshots.get(snapshot_id)

    def current(self, *, now: datetime | None = None) -> Snapshot | None:
        """返回当前可用 FROZEN 快照；过期即返回 None，不返回旧值。"""
        if self._current_id is None:
            return None
        snapshot = self.refresh(self._current_id, now=now)
        return snapshot if snapshot.is_usable(now=now) else None

    def frozen_events(self) -> list[dict[str, Any]]:
        """返回冻结事件（对应 §4.2 的 WebSocket snapshot_frozen 推送）。"""
        return list(self._frozen_events)

    def describe_all(self) -> list[dict[str, Any]]:
        return [s.describe() for s in self._snapshots.values()]

    # ------------------------------------------------------------------
    # 会话 / 产物绑定（DATA_CENTER.md §4.2 / ARCHITECTURE.md B2）
    # ------------------------------------------------------------------

    def bind_session(self, session_id: str, snapshot_id: str) -> None:
        """研究会话只能绑定 FROZEN 快照；OPEN 快照不得用于研究。"""
        snapshot = self._require(snapshot_id)
        if snapshot.status is not SnapshotStatus.FROZEN:
            raise SnapshotStateError(
                "research session must bind to a FROZEN snapshot"
            )
        self._session_snapshot[session_id] = snapshot_id
        self._votes_invalidated.discard(session_id)

    def bound_snapshot(self, session_id: str) -> str | None:
        return self._session_snapshot.get(session_id)

    def check_same_snapshot(self, session_id: str, snapshot_id: str) -> bool:
        """agent_analysis / votes / evidence_packages / signals 引用校验。"""
        bound = self._session_snapshot.get(session_id)
        return bound is not None and bound == snapshot_id

    def require_same_snapshot(
        self, session_id: str, snapshot_id: str, *, artifact: str = "artifact"
    ) -> None:
        """引用不同 snapshot_id 时抛错，拒绝写入（验收 S06）。"""
        if not self.check_same_snapshot(session_id, snapshot_id):
            raise SnapshotBindingError(
                f"{artifact} references {snapshot_id!r}, but session "
                f"{session_id!r} is bound to {self.bound_snapshot(session_id)!r}"
            )

    # ------------------------------------------------------------------
    # 方案 digest 与旧票失效（§4.3 / MASTER_PROMPT §8）
    # ------------------------------------------------------------------

    def bind_proposal(self, session_id: str, proposal_digest: str) -> None:
        """绑定当前方案摘要；调用方在方案任一字段变更后重新绑定。"""
        previous = self._session_proposal.get(session_id)
        if previous is not None and previous != proposal_digest:
            self._votes_invalidated.add(session_id)
        self._session_proposal[session_id] = proposal_digest

    def are_votes_valid(self, session_id: str) -> bool:
        """快照失效或方案变更 → 旧票全部作废，不复用旧审批。"""
        if session_id in self._votes_invalidated:
            return False
        bound = self._session_snapshot.get(session_id)
        if bound is not None:
            snapshot = self._snapshots.get(bound)
            if snapshot is None or snapshot.status is not SnapshotStatus.FROZEN:
                return False
        return True

    def _invalidate_votes_for(self, snapshot_id: str) -> None:
        for session_id, bound in self._session_snapshot.items():
            if bound == snapshot_id:
                self._votes_invalidated.add(session_id)
