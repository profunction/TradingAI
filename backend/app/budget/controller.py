"""独立预算控制器（Phase 3）。

设计依据：docs/DATABASE_SCHEMA.md 的 budget_ledger / api_usage / model_rate_cards 契约，
以及 docs/METRICS.md §2 的成本与预算口径。

硬约束：
- 默认 S$15/月、S$0.50/日、S$0.10/会议、每日 5 次付费会议、每次最多 3 轮、80% 预警。
- 自动充值永远关闭；配置里写 true 也会被强制改回 false 并告警。
- 每次调用前预留预算；并发用「行锁 + 版本号」语义（DB 实现）或同等原子性（内存实现）。
- 达到上限：禁止新付费调用；免费 AI 继续监控；Hybrid 暂停新授权；
  止盈/止损/紧急撤离继续；禁止自动从 Hybrid Live 降级为 Free Live。
- 本模块不调用任何真实 API、不读取密钥、不硬编码模型价格。
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum
from typing import Protocol

ZERO = Decimal("0")
EIGHT = Decimal("0.00000001")


def money(value: object) -> Decimal:
    """把配置值统一转成 8 位小数的 Decimal，禁止 float 参与金额计算。"""
    if isinstance(value, Decimal):
        result = value
    else:
        try:
            result = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError(f"非法金额: {value!r}") from exc
    return result.quantize(EIGHT, rounding=ROUND_HALF_UP)


def utcnow() -> datetime:
    """返回带时区的 UTC 时间；所有预算周期以 UTC 计算。"""
    return datetime.now(UTC)


class BudgetScope(str, Enum):
    """预算作用域，与 budget_ledger.scope 字段一致。"""

    MONTH = "MONTH"
    DAY = "DAY"
    MEETING = "MEETING"


@dataclass
class BudgetLimits:
    """全部阈值可由配置 / GUI 修改；auto_topup_enabled 例外（强制关闭）。"""

    monthly_sgd: Decimal = Decimal("15.00000000")
    daily_sgd: Decimal = Decimal("0.50000000")
    per_meeting_sgd: Decimal = Decimal("0.10000000")
    max_paid_meetings_per_day: int = 5
    max_debate_rounds: int = 3
    alert_threshold: Decimal = Decimal("0.80000000")
    auto_topup_enabled: bool = False
    reservation_ttl_seconds: int = 300
    auto_topup_blocked: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        self.monthly_sgd = money(self.monthly_sgd)
        self.daily_sgd = money(self.daily_sgd)
        self.per_meeting_sgd = money(self.per_meeting_sgd)
        self.alert_threshold = Decimal(str(self.alert_threshold))
        if self.auto_topup_enabled:
            # 自动充值必须永久关闭：不抛异常，避免 GUI 保存配置时崩溃，但强制改回并留痕。
            self.auto_topup_enabled = False
            self.auto_topup_blocked = True
        self.validate()

    def validate(self) -> None:
        values = {
            "monthly_sgd": self.monthly_sgd,
            "daily_sgd": self.daily_sgd,
            "per_meeting_sgd": self.per_meeting_sgd,
            "alert_threshold": self.alert_threshold,
        }
        for name, value in values.items():
            if value < ZERO:
                raise ValueError(f"{name} 不能为负数")
        if self.alert_threshold > Decimal("1"):
            raise ValueError("alert_threshold 不能大于 1")
        if self.max_paid_meetings_per_day < 0 or self.max_debate_rounds < 1:
            raise ValueError("会议次数或讨论轮数配置非法")
        if self.reservation_ttl_seconds < 1:
            raise ValueError("预留过期时间必须为正数")

    @classmethod
    def from_settings(cls, settings: object) -> BudgetLimits:
        """从 backend.app.config.Settings（或任何同名属性的对象）构造。

        这里不 import config，避免本模块在纯标准库环境（如单测/静态检查）中依赖 pydantic。
        """
        return cls(
            monthly_sgd=money(getattr(settings, "budget_monthly_sgd", "15.00")),
            daily_sgd=money(getattr(settings, "budget_daily_sgd", "0.50")),
            per_meeting_sgd=money(getattr(settings, "budget_per_meeting_sgd", "0.10")),
            max_paid_meetings_per_day=int(getattr(settings, "max_paid_meetings_per_day", 5)),
            max_debate_rounds=int(getattr(settings, "max_debate_rounds", 3)),
            alert_threshold=Decimal(str(getattr(settings, "budget_alert_threshold", "0.80"))),
            auto_topup_enabled=bool(getattr(settings, "auto_topup_enabled", False)),
        )


@dataclass(frozen=True)
class UsageSnapshot:
    """某一作用域的当前使用情况。"""

    scope: BudgetScope
    period_start: datetime
    mode: str
    limit: Decimal
    reserved: Decimal
    consumed: Decimal
    meetings: int = 0

    @property
    def total(self) -> Decimal:
        return self.reserved + self.consumed

    @property
    def remaining(self) -> Decimal:
        remaining = self.limit - self.total
        return remaining if remaining > ZERO else ZERO

    @property
    def utilization(self) -> Decimal:
        if self.limit <= ZERO:
            return Decimal("1")
        return self.total / self.limit


@dataclass(frozen=True)
class _ReservationEntry:
    scope: BudgetScope
    period_start: datetime
    mode: str
    amount: Decimal


@dataclass
class Reservation:
    """一次 API 调用在三个作用域上的原子预留。"""

    id: str
    created_at: datetime
    expires_at: datetime
    amount: Decimal
    entries: tuple[_ReservationEntry, ...]
    status: str = "PENDING"  # PENDING / COMMITTED / RELEASED / EXPIRED


@dataclass(frozen=True)
class CommitResult:
    ok: bool
    actual_cost: Decimal
    overrun_scopes: tuple[BudgetScope, ...] = ()


@dataclass(frozen=True)
class ReservationResult:
    """reserve_call 的返回值；不抛异常，调用方必须检查 allowed。"""

    allowed: bool
    reason: str
    reservation_id: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class BudgetEffect:
    """预算耗尽后的系统行为（MASTER_PROMPT §7）。"""

    paid_calls_allowed: bool
    free_monitoring_allowed: bool
    new_authorizations_paused: bool
    risk_exits_allowed: bool
    auto_downgrade_allowed: bool
    allowed_mode_switch: str | None = None


class BudgetLedgerPort(Protocol):
    """账本原子操作端口。

    DB 实现必须用 SELECT ... FOR UPDATE（或等价的行锁）包住检查+更新，
    否则并发预留会超额。内存实现用 RLock 达到同等语义，仅供单测。
    """

    def ensure(
        self, scope: BudgetScope, period_start: datetime, mode: str, limit: Decimal
    ) -> None: ...

    def snapshot(
        self, scope: BudgetScope, period_start: datetime, mode: str
    ) -> UsageSnapshot: ...

    def try_start_meeting(
        self, day_start: datetime, mode: str, max_meetings: int
    ) -> bool: ...

    def try_reserve_many(
        self,
        scopes: Sequence[tuple[BudgetScope, datetime, str, Decimal]],
        amount: Decimal,
        now: datetime,
    ) -> Reservation | None: ...

    def commit(
        self, reservation_id: str, actual_cost: Decimal, now: datetime
    ) -> CommitResult: ...

    def release(self, reservation_id: str, now: datetime) -> bool: ...

    def expire(self, now: datetime) -> int: ...


class InMemoryBudgetLedger:
    """线程安全的内存账本，仅用于单测与本地契约验证，不用于生产。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rows: dict[tuple[BudgetScope, datetime, str], dict[str, object]] = {}
        self._reservations: dict[str, Reservation] = {}
        self._meetings: dict[tuple[datetime, str], int] = {}

    def ensure(
        self, scope: BudgetScope, period_start: datetime, mode: str, limit: Decimal
    ) -> None:
        key = (scope, period_start, mode)
        with self._lock:
            row = self._rows.setdefault(
                key, {"limit": money(limit), "reserved": ZERO, "consumed": ZERO, "meetings": 0}
            )
            row["limit"] = money(limit)  # GUI 修改预算后立即生效

    def snapshot(
        self, scope: BudgetScope, period_start: datetime, mode: str
    ) -> UsageSnapshot:
        key = (scope, period_start, mode)
        with self._lock:
            row = self._rows.get(
                key,
                {"limit": ZERO, "reserved": ZERO, "consumed": ZERO, "meetings": 0},
            )
            return UsageSnapshot(
                scope=scope,
                period_start=period_start,
                mode=mode,
                limit=row["limit"],  # type: ignore[arg-type]
                reserved=row["reserved"],  # type: ignore[arg-type]
                consumed=row["consumed"],  # type: ignore[arg-type]
                meetings=int(row["meetings"]),  # type: ignore[arg-type]
            )

    def try_start_meeting(
        self, day_start: datetime, mode: str, max_meetings: int
    ) -> bool:
        key = (day_start, mode)
        with self._lock:
            current = self._meetings.get(key, 0)
            if current >= max_meetings:
                return False
            self._meetings[key] = current + 1
            return True

    def try_reserve_many(
        self,
        scopes: Sequence[tuple[BudgetScope, datetime, str, Decimal]],
        amount: Decimal,
        now: datetime,
    ) -> Reservation | None:
        amount = money(amount)
        if amount <= ZERO:
            return None
        with self._lock:
            for scope, period_start, mode, _limit in scopes:
                self.ensure(scope, period_start, mode, _limit)
                row = self._rows[(scope, period_start, mode)]
                if money(row["reserved"]) + money(row["consumed"]) + amount > money(
                    row["limit"]
                ):
                    return None
            reservation_id = uuid.uuid4().hex
            entries = tuple(
                _ReservationEntry(scope, period_start, mode, amount)
                for scope, period_start, mode, _limit in scopes
            )
            for entry in entries:
                key = (entry.scope, entry.period_start, entry.mode)
                row = self._rows[key]
                row["reserved"] = money(row["reserved"]) + amount
            reservation = Reservation(
                id=reservation_id,
                created_at=now,
                expires_at=now + timedelta(seconds=300),
                amount=amount,
                entries=entries,
            )
            self._reservations[reservation_id] = reservation
            return reservation

    def commit(
        self, reservation_id: str, actual_cost: Decimal, now: datetime
    ) -> CommitResult:
        actual_cost = money(actual_cost)
        with self._lock:
            reservation = self._reservations.get(reservation_id)
            if reservation is None or reservation.status != "PENDING":
                return CommitResult(False, actual_cost)
            overrun: list[BudgetScope] = []
            for entry in reservation.entries:
                key = (entry.scope, entry.period_start, entry.mode)
                row = self._rows[key]
                row["reserved"] = money(row["reserved"]) - entry.amount
                row["consumed"] = money(row["consumed"]) + actual_cost
                if actual_cost > entry.amount:
                    overrun.append(entry.scope)
            reservation.status = "COMMITTED"
            return CommitResult(True, actual_cost, tuple(overrun))

    def release(self, reservation_id: str, now: datetime) -> bool:
        with self._lock:
            reservation = self._reservations.get(reservation_id)
            if reservation is None or reservation.status != "PENDING":
                return False
            for entry in reservation.entries:
                key = (entry.scope, entry.period_start, entry.mode)
                row = self._rows[key]
                row["reserved"] = money(row["reserved"]) - entry.amount
            reservation.status = "RELEASED"
            return True

    def expire(self, now: datetime) -> int:
        with self._lock:
            expired = [
                r for r in self._reservations.values()
                if r.status == "PENDING" and r.expires_at <= now
            ]
            for reservation in expired:
                self.release(reservation.id, now)
                reservation.status = "EXPIRED"
            return len(expired)


# budget_reservations 是 budget_ledger 的配套明细表；DDL 供迁移脚本引用（本文件不执行 SQL）。
RESERVATION_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS budget_reservations (
  id             text PRIMARY KEY,
  session_id     text NOT NULL,
  agent_id       text,
  scope          text NOT NULL CHECK (scope IN ('MONTH','DAY','MEETING')),
  period_start   timestamptz NOT NULL,
  mode           text NOT NULL CHECK (mode IN ('FREE','HYBRID')),
  amount_sgd     numeric(20,8) NOT NULL,
  status         text NOT NULL DEFAULT 'PENDING'
                 CHECK (status IN ('PENDING','COMMITTED','RELEASED','EXPIRED')),
  created_at     timestamptz NOT NULL DEFAULT now(),
  expires_at     timestamptz NOT NULL,
  UNIQUE (id, scope)
);
CREATE INDEX IF NOT EXISTS ix_budget_reservations_expiry
  ON budget_reservations(status, expires_at) WHERE status = 'PENDING';
"""


class DatabaseBudgetLedger:
    """生产账本适配器（DBAPI %s 占位符，适配 psycopg2）。

    不 import sqlalchemy/psycopg2：连接由外部注入，便于云端静态检查与单测。
    所有「检查 + 更新」必须在同一事务内对 budget_ledger 行执行 FOR UPDATE。
    """

    def __init__(self, connection_factory: Callable[[], object]) -> None:
        self._connection_factory = connection_factory

    def ensure(
        self, scope: BudgetScope, period_start: datetime, mode: str, limit: Decimal
    ) -> None:
        conn = self._connection_factory()
        try:
            with conn:  # type: ignore[attr-defined]
                with conn.cursor() as cur:  # type: ignore[attr-defined]
                    cur.execute(
                        """INSERT INTO budget_ledger
                           (scope, period_start, mode, limit_sgd)
                           VALUES (%s, %s, %s, %s)
                           ON CONFLICT (scope, period_start, mode) DO UPDATE
                           SET limit_sgd = EXCLUDED.limit_sgd""",
                        (scope.value, period_start, mode, str(money(limit))),
                    )
        finally:
            conn.close()  # type: ignore[attr-defined]

    def snapshot(
        self, scope: BudgetScope, period_start: datetime, mode: str
    ) -> UsageSnapshot:
        conn = self._connection_factory()
        try:
            with conn.cursor() as cur:  # type: ignore[attr-defined]
                cur.execute(
                    """SELECT limit_sgd, reserved_sgd, consumed_sgd FROM budget_ledger
                       WHERE scope=%s AND period_start=%s AND mode=%s""",
                    (scope.value, period_start, mode),
                )
                row = cur.fetchone()
        finally:
            conn.close()  # type: ignore[attr-defined]
        if row is None:
            return UsageSnapshot(scope, period_start, mode, ZERO, ZERO, ZERO)
        return UsageSnapshot(
            scope=scope,
            period_start=period_start,
            mode=mode,
            limit=money(row[0]),
            reserved=money(row[1]),
            consumed=money(row[2]),
        )

    def try_start_meeting(
        self, day_start: datetime, mode: str, max_meetings: int
    ) -> bool:
        """锁住 DAY 行后在事务内统计当日付费会议数，防止并发超限。"""
        conn = self._connection_factory()
        try:
            with conn:  # type: ignore[attr-defined]
                with conn.cursor() as cur:  # type: ignore[attr-defined]
                    cur.execute(
                        """SELECT id FROM budget_ledger
                           WHERE scope='DAY' AND period_start=%s AND mode=%s FOR UPDATE""",
                        (day_start, mode),
                    )
                    cur.execute(
                        """SELECT count(*) FROM research_sessions
                           WHERE mode=%s AND started_at >= %s AND started_at < %s""",
                        (
                            mode,
                            day_start,
                            day_start + timedelta(days=1),
                        ),
                    )
                    count = int(cur.fetchone()[0])
                    if count >= max_meetings:
                        return False
                    return True
        finally:
            conn.close()  # type: ignore[attr-defined]

    def try_reserve_many(
        self,
        scopes: Sequence[tuple[BudgetScope, datetime, str, Decimal]],
        amount: Decimal,
        now: datetime,
    ) -> Reservation | None:
        amount = money(amount)
        reservation_id = uuid.uuid4().hex
        conn = self._connection_factory()

        class _Denied(Exception):
            """在事务内触发回滚，避免部分作用域已预留。"""

        try:
            with conn:  # type: ignore[attr-defined]
                with conn.cursor() as cur:  # type: ignore[attr-defined]
                    entries: list[_ReservationEntry] = []
                    for scope, period_start, mode, _limit in scopes:
                        cur.execute(
                            """SELECT reserved_sgd, consumed_sgd, limit_sgd FROM budget_ledger
                               WHERE scope=%s AND period_start=%s AND mode=%s FOR UPDATE""",
                            (scope.value, period_start, mode),
                        )
                        row = cur.fetchone()
                        if row is None:
                            raise _Denied
                        if money(row[0]) + money(row[1]) + amount > money(row[2]):
                            raise _Denied
                        cur.execute(
                            """UPDATE budget_ledger
                               SET reserved_sgd = reserved_sgd + %s, version = version + 1,
                                   updated_at = now()
                               WHERE scope=%s AND period_start=%s AND mode=%s""",
                            (str(amount), scope.value, period_start, mode),
                        )
                        cur.execute(
                            """INSERT INTO budget_reservations
                               (id, session_id, agent_id, scope, period_start, mode,
                                amount_sgd, created_at, expires_at)
                               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                            (
                                reservation_id, "", "", scope.value, period_start, mode,
                                str(amount), now, now + timedelta(minutes=5),
                            ),
                        )
                        entries.append(
                            _ReservationEntry(scope, period_start, mode, amount)
                        )
                    return Reservation(
                        id=reservation_id,
                        created_at=now,
                        expires_at=now + timedelta(minutes=5),
                        amount=amount,
                        entries=tuple(entries),
                    )
        except _Denied:
            return None
        finally:
            conn.close()  # type: ignore[attr-defined]

    def commit(
        self, reservation_id: str, actual_cost: Decimal, now: datetime
    ) -> CommitResult:
        actual_cost = money(actual_cost)
        conn = self._connection_factory()
        try:
            with conn:  # type: ignore[attr-defined]
                with conn.cursor() as cur:  # type: ignore[attr-defined]
                    cur.execute(
                        """SELECT scope, period_start, mode, amount_sgd FROM budget_reservations
                           WHERE id=%s AND status='PENDING' FOR UPDATE""",
                        (reservation_id,),
                    )
                    rows = cur.fetchall()
                    if not rows:
                        return CommitResult(False, actual_cost)
                    overrun: list[BudgetScope] = []
                    for scope_name, period_start, mode, amount in rows:
                        cur.execute(
                            """UPDATE budget_ledger
                               SET reserved_sgd = reserved_sgd - %s,
                                   consumed_sgd = consumed_sgd + %s,
                                   version = version + 1, updated_at = now()
                               WHERE scope=%s AND period_start=%s AND mode=%s""",
                            (
                                str(money(amount)), str(actual_cost),
                                scope_name, period_start, mode,
                            ),
                        )
                        if actual_cost > money(amount):
                            overrun.append(BudgetScope(scope_name))
                        cur.execute(
                            """UPDATE budget_reservations SET status='COMMITTED'
                               WHERE id=%s AND scope=%s""",
                            (reservation_id, scope_name),
                        )
                    return CommitResult(True, actual_cost, tuple(overrun))
        finally:
            conn.close()  # type: ignore[attr-defined]

    def release(self, reservation_id: str, now: datetime) -> bool:
        conn = self._connection_factory()
        try:
            with conn:  # type: ignore[attr-defined]
                with conn.cursor() as cur:  # type: ignore[attr-defined]
                    cur.execute(
                        """SELECT scope, period_start, mode, amount_sgd FROM budget_reservations
                           WHERE id=%s AND status='PENDING' FOR UPDATE""",
                        (reservation_id,),
                    )
                    rows = cur.fetchall()
                    if not rows:
                        return False
                    for scope_name, period_start, mode, amount in rows:
                        cur.execute(
                            """UPDATE budget_ledger SET reserved_sgd = reserved_sgd - %s,
                               version = version + 1, updated_at = now()
                               WHERE scope=%s AND period_start=%s AND mode=%s""",
                            (str(money(amount)), scope_name, period_start, mode),
                        )
                        cur.execute(
                            """UPDATE budget_reservations SET status='RELEASED'
                               WHERE id=%s AND scope=%s""",
                            (reservation_id, scope_name),
                        )
                    return True
        finally:
            conn.close()  # type: ignore[attr-defined]

    def expire(self, now: datetime) -> int:
        conn = self._connection_factory()
        try:
            with conn:  # type: ignore[attr-defined]
                with conn.cursor() as cur:  # type: ignore[attr-defined]
                    cur.execute(
                        """SELECT scope, period_start, mode, amount_sgd FROM budget_reservations
                           WHERE status='PENDING' AND expires_at <= %s FOR UPDATE""",
                        (now,),
                    )
                    rows = cur.fetchall()
                    for scope_name, period_start, mode, amount in rows:
                        cur.execute(
                            """UPDATE budget_ledger SET reserved_sgd = reserved_sgd - %s,
                               version = version + 1, updated_at = now()
                               WHERE scope=%s AND period_start=%s AND mode=%s""",
                            (str(money(amount)), scope_name, period_start, mode),
                        )
                        cur.execute(
                            """UPDATE budget_reservations SET status='EXPIRED'
                               WHERE scope=%s AND period_start=%s AND mode=%s
                               AND status='PENDING' AND expires_at <= %s""",
                            (scope_name, period_start, mode, now),
                        )
                    return len(rows)
        finally:
            conn.close()  # type: ignore[attr-defined]


class BudgetController:
    """预算控制器：预留 -> 调用 -> 提交/释放，所有阈值可配置。"""

    def __init__(
        self,
        ledger: BudgetLedgerPort,
        limits: BudgetLimits | None = None,
        on_alert: Callable[[str, str], None] | None = None,
    ) -> None:
        self._ledger = ledger
        self._limits = limits or BudgetLimits()
        self._on_alert = on_alert
        self._lock = threading.RLock()
        self._meetings: dict[str, datetime] = {}
        self._mode: str = "HYBRID"
        if self._limits.auto_topup_blocked:
            self._alert("SECURITY", "自动充值配置被强制关闭")

    @property
    def limits(self) -> BudgetLimits:
        return self._limits

    def set_limits(self, limits: BudgetLimits) -> None:
        """GUI 修改预算后立即生效；自动充值仍强制关闭。"""
        limits.validate()
        if limits.auto_topup_enabled:
            limits.auto_topup_enabled = False
            limits.auto_topup_blocked = True
            self._alert("SECURITY", "自动充值配置被强制关闭")
        self._limits = limits

    def _alert(self, scope: str, message: str) -> None:
        if self._on_alert is not None:
            self._on_alert(scope, message)

    @staticmethod
    def _period_bounds(now: datetime) -> tuple[datetime, datetime]:
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return month_start, day_start

    def _scopes(
        self, meeting_start: datetime, now: datetime, mode: str
    ) -> list[tuple[BudgetScope, datetime, str, Decimal]]:
        month_start, day_start = self._period_bounds(now)
        return [
            (BudgetScope.MEETING, meeting_start, mode, self._limits.per_meeting_sgd),
            (BudgetScope.DAY, day_start, mode, self._limits.daily_sgd),
            (BudgetScope.MONTH, month_start, mode, self._limits.monthly_sgd),
        ]

    def start_meeting(
        self, session_id: str, mode: str, now: datetime | None = None
    ) -> ReservationResult:
        """登记一次付费会议，检查每日 5 次上限。Free 模式不占付费会议名额。"""
        now = now or utcnow()
        if mode not in {"FREE", "HYBRID"}:
            return ReservationResult(False, "未知 AI 模式")
        if mode == "FREE":
            with self._lock:
                self._meetings[session_id] = now
            return ReservationResult(True, "FREE 模式不占用付费预算")
        _, day_start = self._period_bounds(now)
        self._ledger.ensure(BudgetScope.DAY, day_start, mode, self._limits.daily_sgd)
        if not self._ledger.try_start_meeting(
            day_start, mode, self._limits.max_paid_meetings_per_day
        ):
            self._alert(BudgetScope.DAY.value, "每日付费会议次数已达上限")
            return ReservationResult(False, "每日付费会议次数已达上限")
        with self._lock:
            self._meetings[session_id] = now
        return ReservationResult(True, "会议已登记")

    def check_rounds(self, rounds: int) -> bool:
        """每次会议最多 3 轮讨论。"""
        return rounds <= self._limits.max_debate_rounds

    def reserve_call(
        self,
        estimated_cost: object,
        session_id: str,
        agent_id: str,
        mode: str,
        now: datetime | None = None,
    ) -> ReservationResult:
        """调用付费 API 前的原子预留。estimated_cost 来自 RateCardEstimator。"""
        now = now or utcnow()
        amount = money(estimated_cost)
        if mode not in {"FREE", "HYBRID"}:
            return ReservationResult(False, "未知 AI 模式")
        if mode == "FREE":
            if amount > ZERO:
                self._alert("SECURITY", "FREE 模式禁止付费调用")
                return ReservationResult(False, "FREE 模式禁止付费调用")
            return ReservationResult(True, "FREE 模式无需预算预留")
        with self._lock:
            meeting_start = self._meetings.get(session_id)
        if meeting_start is None:
            return ReservationResult(False, "会议未登记，禁止付费调用")
        if amount <= ZERO:
            return ReservationResult(False, "预留金额必须大于 0")

        scopes = self._scopes(meeting_start, now, mode)
        warnings: list[str] = []
        for scope, period_start, scope_mode, limit in scopes:
            self._ledger.ensure(scope, period_start, scope_mode, limit)
            snapshot = self._ledger.snapshot(scope, period_start, scope_mode)
            projected = (
                (snapshot.total + amount) / snapshot.limit
                if snapshot.limit else Decimal("1")
            )
            if projected >= self._limits.alert_threshold:
                message = f"{scope.value} 预算使用率达到 {projected:.0%}"
                warnings.append(message)
                self._alert(scope.value, message)

        reservation = self._ledger.try_reserve_many(scopes, amount, now)
        if reservation is None:
            self._alert(BudgetScope.MONTH.value, "预算预留失败：已达上限")
            return ReservationResult(False, "预算已达上限，拒绝新的付费调用", None, tuple(warnings))
        return ReservationResult(
            True, "预留成功", reservation.id, tuple(warnings)
        )

    def commit(
        self, reservation_id: str, actual_cost: object, now: datetime | None = None
    ) -> CommitResult:
        result = self._ledger.commit(reservation_id, money(actual_cost), now or utcnow())
        if not result.ok:
            self._alert("BUDGET", f"提交失败：预留 {reservation_id} 不存在或已结束")
        if result.overrun_scopes:
            self._alert(
                "BUDGET",
                "实际费用超过预留：" + ",".join(s.value for s in result.overrun_scopes),
            )
        return result

    def release(self, reservation_id: str, now: datetime | None = None) -> bool:
        return self._ledger.release(reservation_id, now or utcnow())

    def expire_reservations(self, now: datetime | None = None) -> int:
        return self._ledger.expire(now or utcnow())

    def snapshot_usage(
        self, mode: str = "HYBRID", now: datetime | None = None
    ) -> dict[BudgetScope, UsageSnapshot]:
        now = now or utcnow()
        month_start, day_start = self._period_bounds(now)
        result: dict[BudgetScope, UsageSnapshot] = {}
        specs = [
            (BudgetScope.MONTH, month_start, self._limits.monthly_sgd),
            (BudgetScope.DAY, day_start, self._limits.daily_sgd),
        ]
        for scope, period_start, limit in specs:
            self._ledger.ensure(scope, period_start, mode, limit)
            result[scope] = self._ledger.snapshot(scope, period_start, mode)
        return result

    def authorization_effect(
        self, mode: str = "HYBRID", account_type: str = "DEMO"
    ) -> BudgetEffect:
        """预算耗尽后的确定性行为；AI 不可覆盖。"""
        usage = self.snapshot_usage(mode if mode in {"FREE", "HYBRID"} else "HYBRID")
        exhausted = any(snapshot.utilization >= Decimal("1") for snapshot in usage.values())
        return BudgetEffect(
            paid_calls_allowed=not exhausted,
            free_monitoring_allowed=True,
            new_authorizations_paused=exhausted and mode == "HYBRID",
            risk_exits_allowed=True,
            auto_downgrade_allowed=False,
            allowed_mode_switch=None,
        )

    def request_mode_change(
        self,
        current: str,
        requested: str,
        user_authorized: bool,
        account_type: str = "DEMO",
    ) -> tuple[bool, str]:
        """禁止任何自动模式切换；只有用户可以切换或提高预算。"""
        if not user_authorized:
            self._alert(
                "SECURITY", f"拒绝自动模式切换 {current} -> {requested}（需用户明确授权）"
            )
            return False, "模式切换必须由用户明确授权"
        if current == "HYBRID_LIVE" and requested == "FREE_LIVE":
            # 明确的用户切换是允许的；自动降级永远不允许（authorization_effect 中恒 False）。
            self._alert("SECURITY", "用户明确授权 Hybrid Live -> Free Live，记录审计日志")
        with self._lock:
            self._mode = requested
        return True, "用户已授权，模式切换生效"
