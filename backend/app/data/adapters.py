"""数据源适配器骨架与断线重连状态机（Central Data Engine / M03，Phase 1）。

设计依据：docs/DATA_CENTER.md §1（Source Adapter 边界）、§2（默认 UNVERIFIED）、
§5.3 断线重连（指数退避 + 抖动 + 熔断 + gap-fill + 3 次心跳恢复）。

硬约束：
- ccxt 延迟 import；未安装 / 未启用 / 未验证时不产生任何网络行为。
- 不联网、不伪造结果、不返回任何编造行情；未接线统一返回 SOURCE_UNAVAILABLE。
- 只保存环境变量名，不保存密钥值；repr / describe 不含凭据。
- 不 import 重型依赖，不复制 GPL 项目源码。
"""

from __future__ import annotations

import os
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Protocol, runtime_checkable

from backend.app.data.quality import QualityStatus
from backend.app.data.registry import ALL_SPECS, DataSourceRegistry

UTC = timezone.utc


class AdapterUnavailable(Exception):
    """适配器未启用 / 未验证 / 依赖缺失，明确拒绝而非静默失败。"""

    def __init__(self, source_id: str, code: str, message: str) -> None:
        self.source_id = source_id
        self.code = code
        self.message = message
        super().__init__(f"{code}: {source_id!r} ({message})")


@dataclass(frozen=True)
class AdapterResult:
    """一次适配器调用的确定性结果；失败时 payload 恒为空。"""

    ok: bool
    source_id: str
    channel: str
    quality_status: QualityStatus
    payload: dict[str, Any] = field(default_factory=dict)
    error_code: str = ""
    message: str = ""
    raw_digest: str = ""
    fetched_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    from_cache: bool = False

    @classmethod
    def unavailable(
        cls,
        source_id: str,
        channel: str,
        error_code: str,
        message: str = "",
    ) -> "AdapterResult":
        """构造失败结果；绝不填充价格 / 成交量等行情字段。"""
        return cls(
            ok=False,
            source_id=source_id,
            channel=channel,
            quality_status=QualityStatus.UNAVAILABLE,
            payload={},
            error_code=error_code,
            message=message or error_code,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "source_id": self.source_id,
            "channel": self.channel,
            "quality_status": self.quality_status.value,
            "error_code": self.error_code,
            "message": self.message,
            "raw_digest": self.raw_digest,
            "fetched_at": self.fetched_at.isoformat(),
            "from_cache": self.from_cache,
            "payload_keys": sorted(self.payload.keys()),
        }


@runtime_checkable
class SourceAdapter(Protocol):
    """Source Adapter 协议：所有实现必须满足此只读契约。"""

    @property
    def source_id(self) -> str: ...

    def describe(self) -> dict[str, Any]: ...

    def connect(self) -> AdapterResult: ...

    def fetch_tick(self, symbol: str) -> AdapterResult: ...

    def fetch_orderbook(self, symbol: str, depth: int = 20) -> AdapterResult: ...

    def fetch_candles(
        self, symbol: str, timeframe: str, limit: int
    ) -> AdapterResult: ...

    def close(self) -> None: ...


@dataclass
class AdapterConfig:
    """适配器配置：只保存环境变量名，不保存密钥值。"""

    source_id: str
    enabled: bool = False
    verified: bool = False
    sandbox: bool = True
    base_url: str | None = None       # 未验证前留空，禁止编造 URL
    api_key_env: str = ""
    api_secret_env: str = ""
    passphrase_env: str = ""

    def credential_env_names(self) -> dict[str, str]:
        """返回环境变量名（不是值），供 GUI 展示配置状态。"""
        return {
            "api_key_env": self.api_key_env,
            "api_secret_env": self.api_secret_env,
            "passphrase_env": self.passphrase_env,
        }

    def has_credentials(self) -> bool:
        """只判断凭据是否存在，不读取或输出凭据内容。"""
        required = [n for n in (self.api_key_env, self.api_secret_env) if n]
        return bool(required) and all(os.environ.get(n) for n in required)


class _BaseAdapter:
    """所有适配器的共同默认：未接线，一律返回 UNAVAILABLE。"""

    def __init__(self, config: AdapterConfig) -> None:
        self.config = config
        self._connected = False

    @property
    def source_id(self) -> str:
        return self.config.source_id

    def __repr__(self) -> str:  # 防止日志意外打印密钥
        return (
            f"{type(self).__name__}(source_id={self.source_id!r}, "
            f"enabled={self.config.enabled}, verified={self.config.verified}, "
            f"connected={self._connected})"
        )

    def describe(self) -> dict[str, Any]:
        """安全描述，不含任何凭据值或真实 URL。"""
        return {
            "source_id": self.source_id,
            "adapter": type(self).__name__,
            "enabled": self.config.enabled,
            "verified": self.config.verified,
            "connected": self._connected,
            "sandbox": self.config.sandbox,
            "base_url": self.config.base_url,
            "credential_env_names": self.config.credential_env_names(),
            "credentials_present": self.config.has_credentials(),
            "network_calls": "DISABLED_ON_DEV_HOST",
        }

    def _require_ready(self) -> None:
        """未启用 / 未验证直接抛错，绝不产生网络行为。"""
        if not self.config.enabled or not self.config.verified:
            raise AdapterUnavailable(
                self.source_id,
                "ADAPTER_NOT_VERIFIED",
                "source must be verified and enabled on the target machine",
            )

    def _pending(self, channel: str) -> AdapterResult:
        """已验证但云端不联网：返回明确的未接线结果，不伪造行情。"""
        return AdapterResult.unavailable(
            self.source_id, channel,
            "NETWORK_WIRING_PENDING_TARGET_MACHINE",
            "real REST/WS calls are implemented only on the target Windows host",
        )

    def connect(self) -> AdapterResult:
        raise NotImplementedError

    def fetch_tick(self, symbol: str) -> AdapterResult:
        self._require_ready()
        return self._pending("tick")

    def fetch_orderbook(self, symbol: str, depth: int = 20) -> AdapterResult:
        self._require_ready()
        return self._pending("orderbook")

    def fetch_candles(
        self, symbol: str, timeframe: str, limit: int
    ) -> AdapterResult:
        self._require_ready()
        return self._pending("candle")

    def close(self) -> None:
        self._connected = False


class UnverifiedAdapter(_BaseAdapter):
    """默认适配器：源未验证，任何调用都返回 SOURCE_UNAVAILABLE。"""

    def connect(self) -> AdapterResult:
        return AdapterResult.unavailable(
            self.source_id, "connection", "SOURCE_UNAVAILABLE",
            "source is UNVERIFIED/UNSUPPORTED; no connection is attempted",
        )

    def fetch_tick(self, symbol: str) -> AdapterResult:
        return AdapterResult.unavailable(
            self.source_id, "tick", "SOURCE_UNAVAILABLE",
            "no price is returned from an unverified source",
        )

    def fetch_orderbook(self, symbol: str, depth: int = 20) -> AdapterResult:
        return AdapterResult.unavailable(
            self.source_id, "orderbook", "SOURCE_UNAVAILABLE"
        )

    def fetch_candles(
        self, symbol: str, timeframe: str, limit: int
    ) -> AdapterResult:
        return AdapterResult.unavailable(
            self.source_id, "candle", "SOURCE_UNAVAILABLE"
        )


class CcxtAdapter(_BaseAdapter):
    """CCXT 统一行情适配器骨架（延迟 import，不联网）。

    connect() 只做配置与依赖检查，不建立真实连接；真实 REST/WS 接线由
    目标电脑完成（DATA_CENTER.md §2.3 探针通过后）。
    """

    def connect(self) -> AdapterResult:
        self._require_ready()
        try:
            import ccxt  # noqa: F401  延迟 import，避免云端强依赖
        except ImportError:
            raise AdapterUnavailable(
                self.source_id, "CCXT_NOT_INSTALLED",
                "ccxt is not installed on this host; install on target machine",
            ) from None
        # 云端不联网：不实例化客户端、不请求任何端点
        return AdapterResult.unavailable(
            self.source_id, "connection",
            "NETWORK_WIRING_PENDING_TARGET_MACHINE",
            "ccxt importable but network calls are deferred to the target host",
        )


class OfficialRestAdapter(_BaseAdapter):
    """官方 REST / WS 直连适配器骨架（非 CCXT 源）。"""

    def connect(self) -> AdapterResult:
        self._require_ready()
        if not self.config.base_url:
            raise AdapterUnavailable(
                self.source_id, "BASE_URL_UNVERIFIED",
                "base_url is empty until the target machine probe confirms it",
            )
        return AdapterResult.unavailable(
            self.source_id, "connection",
            "NETWORK_WIRING_PENDING_TARGET_MACHINE",
            "no HTTP request is issued on the development host",
        )


# ---------------------------------------------------------------------------
# §5.3 断线重连状态机（纯逻辑，不 sleep、不联网）
# ---------------------------------------------------------------------------

class ConnectionState(str, Enum):
    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    RECONNECTING = "RECONNECTING"
    CIRCUIT_OPEN = "CIRCUIT_OPEN"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class ReconnectPolicy:
    """指数退避 + full jitter + 熔断 + 心跳恢复阈值。"""

    base_seconds: float = 1.0
    max_seconds: float = 60.0
    max_attempts: int = 5
    circuit_break_seconds: float = 300.0
    heartbeat_required: int = 3
    heartbeat_interval_seconds: float = 15.0
    stale_after_seconds: float = 30.0

    def backoff(self, attempt: int, *, jitter: float | None = None) -> float:
        """min(BASE * 2**attempt, MAX) 后乘 full jitter；jitter 可注入便于单测。"""
        raw = min(self.base_seconds * (2 ** max(0, attempt)), self.max_seconds)
        factor = random.random() if jitter is None else jitter
        return max(0.0, raw * min(max(factor, 0.0), 1.0))


class ReconnectStateMachine:
    """单个数据源的连接状态机；返回调度参数，不自行 sleep / 重连。"""

    def __init__(self, policy: ReconnectPolicy | None = None) -> None:
        self.policy = policy or ReconnectPolicy()
        self.state = ConnectionState.DISCONNECTED
        self.attempt = 0
        self.consecutive_heartbeats = 0
        self.gap_unfilled = False
        self.events: list[dict[str, Any]] = []

    def _emit(self, event: str, **detail: Any) -> None:
        self.events.append({"event": event, "state": self.state.value, **detail})

    def on_disconnect(self) -> None:
        """标记断线；Data Gate 消费 feed_connected=False 冻结新授权。"""
        self.state = ConnectionState.RECONNECTING
        self.attempt = 0
        self.consecutive_heartbeats = 0
        self._emit("feed_down", freeze_new_authorizations=True)

    def next_reconnect(self, *, jitter: float | None = None) -> dict[str, Any] | None:
        """返回 {attempt, sleep_seconds, state}；超过最大次数返回 None 并熔断。"""
        if self.attempt >= self.policy.max_attempts:
            self.state = ConnectionState.CIRCUIT_OPEN
            self._emit(
                "circuit_break",
                seconds=self.policy.circuit_break_seconds,
                keep_source_disabled=True,
            )
            return None
        self.attempt += 1
        self.state = ConnectionState.CONNECTING
        delay = self.policy.backoff(self.attempt - 1, jitter=jitter)
        return {
            "attempt": self.attempt,
            "sleep_seconds": round(delay, 6),
            "state": self.state.value,
        }

    def on_resubscribe(
        self, *, full_book_fetched: bool, gap_filled: bool
    ) -> bool:
        """重订阅后必须拉取全量盘口并 REST 补洞；WS delta 不可信任。

        未补齐则标记 GAP，该时段禁止授权（宁可漏交易）。
        """
        self.gap_unfilled = not (full_book_fetched and gap_filled)
        if self.gap_unfilled:
            self._emit("gap_unfilled", block_authorization=True)
        return not self.gap_unfilled

    def on_heartbeat(self) -> bool:
        """连续 3 次心跳后才把状态恢复为 CONNECTED。"""
        self.consecutive_heartbeats += 1
        if self.consecutive_heartbeats < self.policy.heartbeat_required:
            return False
        self.state = ConnectionState.CONNECTED
        self.attempt = 0
        self._emit("reconnect_ok", heartbeats=self.consecutive_heartbeats)
        return True

    def give_up(self) -> None:
        self.state = ConnectionState.UNAVAILABLE
        self._emit("source_unavailable", keep_source_disabled=True)

    @property
    def feed_connected(self) -> bool:
        """供 GateInput.feed_connected 使用；GAP 未补齐视为未连接。"""
        return self.state is ConnectionState.CONNECTED and not self.gap_unfilled

    def reset(self) -> None:
        self.state = ConnectionState.DISCONNECTED
        self.attempt = 0
        self.consecutive_heartbeats = 0
        self.gap_unfilled = False
        self.events.clear()


class AdapterRegistry:
    """按 source_id 提供适配器；默认全部是 UnverifiedAdapter。"""

    def __init__(self, registry: DataSourceRegistry | None = None) -> None:
        self.registry = registry or DataSourceRegistry()
        self._adapters: dict[str, SourceAdapter] = {}
        for spec in ALL_SPECS:
            self._adapters[spec.source_id] = UnverifiedAdapter(
                AdapterConfig(source_id=spec.source_id)
            )
        self._connections: dict[str, ReconnectStateMachine] = {}

    def get(self, source_id: str) -> SourceAdapter:
        adapter = self._adapters.get(source_id)
        if adapter is None:
            return UnverifiedAdapter(AdapterConfig(source_id=source_id))
        return adapter

    def attach_ccxt(self, source_id: str, config: AdapterConfig) -> CcxtAdapter:
        """显式挂载 CCXT 适配器；仍需源验证通过才允许 connect()。"""
        adapter = CcxtAdapter(config)
        self._adapters[source_id] = adapter
        return adapter

    def attach_official_rest(
        self, source_id: str, config: AdapterConfig
    ) -> OfficialRestAdapter:
        adapter = OfficialRestAdapter(config)
        self._adapters[source_id] = adapter
        return adapter

    def connection(self, source_id: str) -> ReconnectStateMachine:
        return self._connections.setdefault(source_id, ReconnectStateMachine())

    def describe(self) -> list[dict[str, Any]]:
        return [a.describe() for a in self._adapters.values()]
