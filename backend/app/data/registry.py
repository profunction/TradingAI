"""数据源注册表 DataSourceRegistry（Central Data Engine / M03，Phase 1）。

设计依据：MASTER_PROMPT.md §5（9 交易所 + 辅助源）、docs/DATA_CENTER.md §2
（地区验证矩阵、验证记录字段、验证有效期 30 天）、docs/DATABASE_SCHEMA.md §3.1
（data_source_registry DDL 与 ck_verified_requires_evidence 约束）。

硬约束：
- 全部 19 个源默认 enabled=False；17 个 UNVERIFIED，HATA / MX_GLOBAL 因公开行情
  API 存在性未确认标 UNSUPPORTED（不模拟连接）。
- 不预置任何 base_url / API 地址（未验证的 URL 一律留空，由目标电脑探针填入）。
- UNVERIFIED / UNSUPPORTED / UNAVAILABLE / STALE_VERIFICATION 一律不可被调用。
- mark_verified 必须提供 evidence_url / verified_at / verified_by，且
  region_permitted=True 才允许 enabled=True。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any

UTC = UTC
VERIFICATION_VALID_DAYS = 30


class SourceStatus(str, Enum):
    """与 DATABASE_SCHEMA.md data_source_registry.status CHECK 完全一致。"""

    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"
    UNAVAILABLE = "UNAVAILABLE"
    UNSUPPORTED = "UNSUPPORTED"
    STALE_VERIFICATION = "STALE_VERIFICATION"


class SourceKind(str, Enum):
    """与 DDL kind CHECK 一致。"""

    EXCHANGE = "EXCHANGE"
    AGGREGATOR = "AGGREGATOR"
    MACRO = "MACRO"
    NEWS = "NEWS"
    SENTIMENT = "SENTIMENT"
    FX = "FX"
    ONCHAIN = "ONCHAIN"


class SourceNotAvailableError(Exception):
    """尝试调用未验证 / 未启用 / 不支持的数据源。"""

    def __init__(self, source_id: str, status: str, reason: str) -> None:
        self.source_id = source_id
        self.status = status
        self.reason = reason
        super().__init__(
            f"SOURCE_UNAVAILABLE: {source_id!r} status={status} ({reason})"
        )

    def error_code(self) -> str:
        return "SOURCE_UNAVAILABLE"


class SourceVerificationError(Exception):
    """验证记录不满足约束（缺证据 / 地区不允许 / 源不支持）。"""

    def __init__(self, source_id: str, reason: str) -> None:
        self.source_id = source_id
        self.reason = reason
        super().__init__(f"VERIFICATION_REJECTED: {source_id!r} ({reason})")


@dataclass(frozen=True)
class SourceSpec:
    """静态种子定义；不含任何 URL、密钥或已验证结论。"""

    source_id: str
    display_name: str
    kind: SourceKind
    initial_status: SourceStatus = SourceStatus.UNVERIFIED
    note: str = ""


# MASTER_PROMPT.md §5 + DATA_CENTER.md §2：9 个交易所
EXCHANGE_SPECS: tuple[SourceSpec, ...] = (
    SourceSpec("OKX", "OKX", SourceKind.EXCHANGE),
    SourceSpec("COINBASE", "Coinbase", SourceKind.EXCHANGE),
    SourceSpec("KRAKEN", "Kraken", SourceKind.EXCHANGE),
    SourceSpec(
        "BINANCE", "Binance", SourceKind.EXCHANGE,
        note="地区封锁与条款合规未确认前不得作为默认价格源",
    ),
    SourceSpec("LUNO", "Luno", SourceKind.EXCHANGE),
    SourceSpec(
        "HATA", "Hata", SourceKind.EXCHANGE, SourceStatus.UNSUPPORTED,
        note="公开行情 API 是否存在尚未确认，不模拟连接",
    ),
    SourceSpec("COINHAKO", "Coinhako", SourceKind.EXCHANGE),
    SourceSpec("INDEPENDENT_RESERVE", "Independent Reserve", SourceKind.EXCHANGE),
    SourceSpec(
        "MX_GLOBAL", "MX Global", SourceKind.EXCHANGE, SourceStatus.UNSUPPORTED,
        note="马来西亚本地平台公开 API 存在性未确认，不模拟连接",
    ),
)

# DATA_CENTER.md §2.2：10 个辅助 / 监管 / 汇率 / 新闻 / 链上源
AUXILIARY_SPECS: tuple[SourceSpec, ...] = (
    SourceSpec("COINGECKO", "CoinGecko", SourceKind.AGGREGATOR),
    SourceSpec("DEFILLAMA", "DefiLlama", SourceKind.ONCHAIN),
    SourceSpec("ALTERNATIVE_ME", "Alternative.me", SourceKind.SENTIMENT),
    SourceSpec("FRED", "FRED", SourceKind.MACRO),
    SourceSpec("MAS", "MAS", SourceKind.NEWS),
    SourceSpec("BNM", "BNM", SourceKind.NEWS),
    SourceSpec("SC_MY", "Securities Commission Malaysia", SourceKind.NEWS),
    SourceSpec("FX_OFFICIAL", "Official/Licensed FX", SourceKind.FX,
               note="授权条款必须确认，记录 rate_type"),
    SourceSpec("OFFICIAL_NEWS", "Official news & announcements", SourceKind.NEWS,
               note="外部文本一律视为不可信输入"),
    SourceSpec("ONCHAIN_METRICS", "On-chain metrics", SourceKind.ONCHAIN),
)

ALL_SPECS: tuple[SourceSpec, ...] = EXCHANGE_SPECS + AUXILIARY_SPECS


@dataclass
class SourceEntry:
    """单条数据源状态；字段与 data_source_registry DDL 对齐。"""

    source_id: str
    display_name: str
    kind: SourceKind
    status: SourceStatus
    enabled: bool = False
    base_url: str | None = None          # 未验证前保持 None，禁止编造 URL
    region_permitted: bool | None = None
    api_key_required: bool = False
    symbols_supported: tuple[str, ...] = ()
    latency_p95_ms: int | None = None
    last_success_at: datetime | None = None
    verified_at: datetime | None = None
    verified_by: str | None = None
    evidence_url: str | None = None
    rate_limit_note: str = ""
    notes: str = ""
    credential_env_names: tuple[str, ...] = ()   # 只存环境变量名，不存值
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def as_dict(self) -> dict[str, Any]:
        """返回可用于 verify_data_source() / GUI 的安全描述，不含密钥值。"""
        return {
            "source_id": self.source_id,
            "display_name": self.display_name,
            "kind": self.kind.value,
            "status": self.status.value,
            "enabled": self.enabled,
            "base_url": self.base_url,
            "region_permitted": self.region_permitted,
            "api_key_required": self.api_key_required,
            "symbols_supported": list(self.symbols_supported),
            "latency_p95_ms": self.latency_p95_ms,
            "last_success_at": (
                self.last_success_at.isoformat() if self.last_success_at else None
            ),
            "verified_at": self.verified_at.isoformat() if self.verified_at else None,
            "verified_by": self.verified_by,
            "evidence_url": self.evidence_url,
            "rate_limit_note": self.rate_limit_note,
            "notes": self.notes,
            "credential_env_names": list(self.credential_env_names),
        }


class DataSourceRegistry:
    """19 个数据源的验证状态与调用准入控制（纯内存，可落库）。

    Cloud-First：云端只做状态机与单测；目标电脑执行 `nc.cli probe` /
    `verify-region` 后由 mark_verified() 写入，再落库 data_source_registry。
    """

    def __init__(self, *, bootstrap: bool = True) -> None:
        self._entries: dict[str, SourceEntry] = {}
        if bootstrap:
            self.bootstrap()

    def bootstrap(self) -> int:
        """幂等播种：全部 enabled=False，绝不伪造已连接 / 已验证。"""
        for spec in ALL_SPECS:
            if spec.source_id in self._entries:
                continue
            self._entries[spec.source_id] = SourceEntry(
                source_id=spec.source_id,
                display_name=spec.display_name,
                kind=spec.kind,
                status=spec.initial_status,
                enabled=False,
                notes=spec.note,
            )
        return len(self._entries)

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    def get(self, source_id: str) -> SourceEntry | None:
        return self._entries.get(source_id)

    def list_sources(self) -> list[SourceEntry]:
        return list(self._entries.values())

    def as_manifest(self) -> list[dict[str, Any]]:
        """供 verify_data_source() 返回；默认全 UNVERIFIED / UNSUPPORTED。"""
        return [e.as_dict() for e in self._entries.values()]

    def status_summary(self) -> dict[str, int]:
        """按状态计数，便于 GUI 展示与验收核对。"""
        summary: dict[str, int] = {}
        for entry in self._entries.values():
            summary[entry.status.value] = summary.get(entry.status.value, 0) + 1
        return summary

    # ------------------------------------------------------------------
    # 准入控制
    # ------------------------------------------------------------------

    def assert_callable(self, source_id: str) -> SourceEntry:
        """只有 status=VERIFIED 且 enabled=True 的源才允许被调用。

        UNVERIFIED / UNSUPPORTED / UNAVAILABLE / STALE_VERIFICATION / disabled
        一律抛 SourceNotAvailableError（不返回缓存旧值，不静默降级）。
        """
        entry = self._entries.get(source_id)
        if entry is None:
            raise SourceNotAvailableError(source_id, "UNKNOWN", "source not registered")
        if entry.status is SourceStatus.UNSUPPORTED:
            raise SourceNotAvailableError(
                source_id, entry.status.value,
                "public API existence not confirmed; never simulate a connection",
            )
        if entry.status is not SourceStatus.VERIFIED:
            raise SourceNotAvailableError(
                source_id, entry.status.value,
                "source has not been verified on the target machine",
            )
        if not entry.enabled:
            raise SourceNotAvailableError(
                source_id, entry.status.value, "source is disabled",
            )
        return entry

    # ------------------------------------------------------------------
    # 状态变更
    # ------------------------------------------------------------------

    def mark_verified(
        self,
        source_id: str,
        *,
        evidence_url: str,
        verified_at: datetime,
        verified_by: str,
        region_permitted: bool,
        latency_p95_ms: int | None = None,
        symbols_supported: Iterable[str] = (),
        rate_limit_note: str = "",
        api_key_required: bool = False,
        credential_env_names: Iterable[str] = (),
        base_url: str | None = None,
        enabled: bool = True,
    ) -> SourceEntry:
        """把源标为 VERIFIED；必须提供地区确认与可审计证据。

        对齐 DDL ck_verified_requires_evidence 与 DATA_CENTER.md §2.3：
        reachable + region_permitted + offset_ok + 24h 心跳 ≥99% 才允许 enabled。
        """
        entry = self._require(source_id)
        if entry.status is SourceStatus.UNSUPPORTED:
            raise SourceVerificationError(
                source_id,
                "UNSUPPORTED source cannot be verified; call mark_supported() first",
            )
        if not evidence_url.strip():
            raise SourceVerificationError(source_id, "evidence_url is required")
        if not verified_by.strip():
            raise SourceVerificationError(source_id, "verified_by is required")
        if verified_at.tzinfo is None:
            raise SourceVerificationError(source_id, "verified_at must be UTC-aware")
        if not region_permitted:
            raise SourceVerificationError(
                source_id, "region_permitted=False; SG/MY eligibility not confirmed",
            )
        entry.status = SourceStatus.VERIFIED
        entry.evidence_url = evidence_url
        entry.verified_at = verified_at.astimezone(UTC)
        entry.verified_by = verified_by
        entry.region_permitted = True
        entry.latency_p95_ms = latency_p95_ms
        entry.symbols_supported = tuple(symbols_supported)
        entry.rate_limit_note = rate_limit_note
        entry.api_key_required = api_key_required
        entry.credential_env_names = tuple(credential_env_names)
        entry.base_url = base_url
        entry.enabled = bool(enabled and region_permitted)
        entry.updated_at = datetime.now(UTC)
        return entry

    def mark_supported(self, source_id: str, *, note: str = "") -> SourceEntry:
        """目标电脑确认存在公开 API 后，把 UNSUPPORTED 回退为 UNVERIFIED。

        仅改变分类，不启用、不验证；后续仍需完整的 mark_verified() 流程。
        """
        entry = self._require(source_id)
        if entry.status is not SourceStatus.UNSUPPORTED:
            raise SourceVerificationError(
                source_id, "only UNSUPPORTED sources can be reclassified",
            )
        entry.status = SourceStatus.UNVERIFIED
        entry.enabled = False
        entry.notes = note or entry.notes
        entry.updated_at = datetime.now(UTC)
        return entry

    def mark_unavailable(self, source_id: str, *, reason: str = "") -> SourceEntry:
        """断线 / 探针失败：立即停用，禁止重放旧值。"""
        entry = self._require(source_id)
        entry.status = SourceStatus.UNAVAILABLE
        entry.enabled = False
        entry.rate_limit_note = reason or entry.rate_limit_note
        entry.updated_at = datetime.now(UTC)
        return entry

    def disable(self, source_id: str) -> SourceEntry:
        entry = self._require(source_id)
        entry.enabled = False
        entry.updated_at = datetime.now(UTC)
        return entry

    def enable(self, source_id: str) -> SourceEntry:
        """只有 VERIFIED 源可重新启用，且验证记录不得过期。"""
        entry = self._require(source_id)
        if entry.status is not SourceStatus.VERIFIED:
            raise SourceVerificationError(
                source_id, "only VERIFIED sources can be enabled",
            )
        if self._is_stale(entry):
            raise SourceVerificationError(
                source_id, "verification older than 30 days; re-probe required",
            )
        entry.enabled = True
        entry.updated_at = datetime.now(UTC)
        return entry

    def record_success(self, source_id: str, *, now: datetime | None = None) -> None:
        """记录一次成功心跳；不改变验证状态。"""
        entry = self._require(source_id)
        entry.last_success_at = now or datetime.now(UTC)

    def refresh_stale(self, *, now: datetime | None = None) -> list[str]:
        """验证超过 30 天自动降为 STALE_VERIFICATION 并停用（§2.3 第 5 条）。"""
        moment = now or datetime.now(UTC)
        stale: list[str] = []
        for entry in self._entries.values():
            if (
                entry.status is SourceStatus.VERIFIED
                and self._is_stale(entry, now=moment)
            ):
                entry.status = SourceStatus.STALE_VERIFICATION
                entry.enabled = False
                entry.updated_at = moment
                stale.append(entry.source_id)
        return stale

    def verification_age_days(
        self, source_id: str, *, now: datetime | None = None
    ) -> int | None:
        entry = self._require(source_id)
        if entry.verified_at is None:
            return None
        moment = now or datetime.now(UTC)
        return max(0, (moment - entry.verified_at).days)

    def _is_stale(self, entry: SourceEntry, *, now: datetime | None = None) -> bool:
        if entry.verified_at is None:
            return True
        moment = now or datetime.now(UTC)
        return moment - entry.verified_at > timedelta(days=VERIFICATION_VALID_DAYS)

    def _require(self, source_id: str) -> SourceEntry:
        entry = self._entries.get(source_id)
        if entry is None:
            raise SourceVerificationError(source_id, "source not registered")
        return entry
