"""接口限流（Phase 6）：内存实现 + DB 实现抽象。

内存实现用滑动窗口（单调时钟 + RLock），适合单进程与单测；
DB 实现用原子 UPDATE ... RETURNING，适合多进程共用计数，DDL 以常量提供供迁移使用。
两者返回同一 RateDecision，调用方不得绕过限流直接访问下游。
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RateLimitRule:
    """窗口内最大调用次数；禁止 0 或负数上限。"""

    max_calls: int
    window_seconds: int

    def __post_init__(self) -> None:
        if self.max_calls <= 0 or self.window_seconds <= 0:
            raise ValueError("限流参数必须为正整数")


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    remaining: int
    retry_after_seconds: int


class RateLimiter(Protocol):
    def check(self, key: str, rule: RateLimitRule) -> RateDecision: ...


class InMemoryRateLimiter:
    """单进程滑动窗口；同一 key 的检查与写入在同一把锁内，避免并发穿透。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._hits: dict[str, deque[float]] = {}

    def check(self, key: str, rule: RateLimitRule) -> RateDecision:
        now = time.monotonic()
        cutoff = now - rule.window_seconds
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= rule.max_calls:
                retry = max(1, int(hits[0] + rule.window_seconds - now) + 1)
                return RateDecision(False, 0, retry)
            hits.append(now)
            return RateDecision(True, rule.max_calls - len(hits), 0)


RATE_LIMIT_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS rate_limit_counters (
  key          text NOT NULL,
  window_start timestamptz NOT NULL,
  hit_count    integer NOT NULL DEFAULT 0,
  PRIMARY KEY (key, window_start)
);
"""


class DatabaseRateLimiter:
    """多进程限流适配器（DBAPI %s 占位符）；固定窗口，连接由外部注入。"""

    def __init__(self, connection_factory) -> None:  # type: ignore[no-untyped-def]
        self._connection_factory = connection_factory

    def check(self, key: str, rule: RateLimitRule) -> RateDecision:
        conn = self._connection_factory()
        try:
            with conn:  # type: ignore[attr-defined]
                with conn.cursor() as cur:  # type: ignore[attr-defined]
                    cur.execute(
                        """INSERT INTO rate_limit_counters (key, window_start, hit_count)
                           VALUES (%s, date_trunc('second', now()), 1)
                           ON CONFLICT (key, window_start)
                           DO UPDATE SET hit_count = rate_limit_counters.hit_count + 1
                           RETURNING hit_count""",
                        (key,),
                    )
                    count = int(cur.fetchone()[0])
            allowed = count <= rule.max_calls
            return RateDecision(
                allowed,
                max(0, rule.max_calls - count),
                0 if allowed else rule.window_seconds,
            )
        finally:
            conn.close()  # type: ignore[attr-defined]
