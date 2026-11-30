"""统一数据模型与质量判定（Central Data Engine / M03，Phase 1）。

设计依据：docs/DATA_CENTER.md §3（8 强制字段与质量枚举）、§4.3 TTL、
§5.1 去重、§5.2 异常检测；docs/DATABASE_SCHEMA.md §3.1 的 CHECK 约束。

硬约束：
- 纯标准库实现，云端无需 pydantic / numpy / Redis 即可 import 与单测。
- 不联网、不伪造行情；无事件时间时 timestamp=None，禁止用本地时间冒充。
- 未验证数据源的记录默认 UNVERIFIED（第 11 态），不得进入授权链路。
- 时间戳一律 UTC；data_age_ms 需扣除时钟同步偏移。
"""

from __future__ import annotations

import hashlib
import json
import re
import statistics
import time
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

UTC = UTC

# 与 DATABASE_SCHEMA.md §3.1 market_ticks.quality_status CHECK 完全一致（10 态）。
DB_QUALITY_STATUSES: frozenset[str] = frozenset({
    "OK", "SYNTHETIC", "SINGLE_SOURCE", "STALE", "SUSPECT", "OUTLIER",
    "DIVERGENT", "MISSING", "MALFORMED", "UNAVAILABLE",
})

_SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,19}/[A-Z0-9][A-Z0-9._-]{0,19}$")


class QualityStatus(str, Enum):
    """11 态质量枚举。

    前 10 态与数据库 CHECK 一一对应，可写入时序表。第 11 态 UNVERIFIED 是
    「数据源尚未在目标电脑验证」的内存 / 源级默认态（DATA_CENTER.md §2），
    禁止直接入库，必须先经 registry 验证或显式降级为 UNAVAILABLE。
    """

    OK = "OK"                          # 通过全部校验，可授权
    SYNTHETIC = "SYNTHETIC"            # 汇率换算价，需规则显式允许
    SINGLE_SOURCE = "SINGLE_SOURCE"    # 仅单源，Demo 警告 / Live 否
    STALE = "STALE"                    # 超过 TTL
    SUSPECT = "SUSPECT"                # 单源异常命中，隔离待复核
    OUTLIER = "OUTLIER"                # 超出合理波动 / 偏离参考价
    DIVERGENT = "DIVERGENT"            # 多源差异超阈值
    MISSING = "MISSING"                # 应到达但未到达
    MALFORMED = "MALFORMED"            # 解析失败 / 字段缺失
    UNAVAILABLE = "UNAVAILABLE"        # 源未验证 / 断线 / 无权限
    UNVERIFIED = "UNVERIFIED"          # 第 11 态：源级默认，不可入库

    @property
    def persistable(self) -> bool:
        """是否允许直接写入时序表（DDL CHECK 内的 10 态）。"""
        return self.value in DB_QUALITY_STATUSES

    @property
    def authorizable(self) -> bool:
        """仅 OK 无条件可用于授权；SYNTHETIC / SINGLE_SOURCE 需规则显式放行。"""
        return self.value == "OK"

    def to_persistable(self) -> QualityStatus:
        """入库前把源级默认态映射为 DDL 允许的状态，不伪造质量。"""
        if self is QualityStatus.UNVERIFIED:
            return QualityStatus.UNAVAILABLE
        return self


# ---------------------------------------------------------------------------
# §4.3 快照 TTL：用于 SnapshotManager 计算 expires_at
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TTLRule:
    """快照内某类字段的有效期；ttl_ms=0 表示历史事实不因时间过期。"""

    ttl_ms: int
    description: str = ""


TTL_BY_CHANNEL: dict[str, TTLRule] = {
    "tick": TTLRule(10_000, "实时价格 10s（可配 5–30s）"),
    "price": TTLRule(10_000, "实时价格 10s"),
    "orderbook": TTLRule(5_000, "盘口 5s"),
    "candle_open": TTLRule(60_000, "未完成 K 线到收盘，此处按 1m 保守值"),
    "candle_closed": TTLRule(0, "已收盘 K 线为历史事实，永久有效"),
    "fx_rate": TTLRule(900_000, "FX 汇率 15min"),
    "fees": TTLRule(86_400_000, "手续费 24h"),
    "news": TTLRule(1_800_000, "新闻 30min"),
    "sentiment": TTLRule(86_400_000, "情绪指数 24h（日频）"),
    "macro": TTLRule(86_400_000, "宏观指标至下次发布，按 24h 保守值"),
    "onchain": TTLRule(300_000, "链上数据 5min"),
}


def ttl_ms_for(channel: str) -> int:
    """返回某数据类型的快照 TTL；未知类型按最严格的 5s 处理。"""
    rule = TTL_BY_CHANNEL.get(channel)
    return rule.ttl_ms if rule is not None else 5_000


# ---------------------------------------------------------------------------
# §6.1 Data Gate 新鲜度阈值（与 TTL 分离：WAIT 是软警告，BLOCK 是硬拒绝）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AgeThresholds:
    """age >= warn_ms → WAIT；age > block_ms → BLOCK。"""

    warn_ms: int
    block_ms: int
    description: str = ""


AGE_THRESHOLDS: dict[str, AgeThresholds] = {
    "tick": AgeThresholds(5_000, 10_000, "价格 5–10s WAIT，>10s BLOCK"),
    "price": AgeThresholds(5_000, 10_000, "价格 5–10s WAIT，>10s BLOCK"),
    "orderbook": AgeThresholds(3_000, 5_000, "盘口 3–5s WAIT，>5s BLOCK"),
    "fx_rate": AgeThresholds(900_000, 1_800_000, "FX 15–30min WAIT，>30min BLOCK"),
    "news": AgeThresholds(1_800_000, 3_600_000, "新闻轻度过期 WAIT"),
    "sentiment": AgeThresholds(86_400_000, 172_800_000, "情绪日频"),
    "onchain": AgeThresholds(300_000, 600_000, "链上 5–10min"),
}


class Freshness(str, Enum):
    """新鲜度判定结果，对应 Data Gate 的 ALLOW / WAIT / BLOCK 三档。"""

    FRESH = "FRESH"
    WARN = "WARN"
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"


def compute_data_age_ms(
    timestamp: datetime | None,
    now: datetime,
    clock_offset_ms: int = 0,
) -> int | None:
    """按 DATA_CENTER.md §3.1 计算数据年龄。

    max(0, now - timestamp - clock_offset_ms)；timestamp 为 NULL 时返回 None，
    绝不拿 received_time 或本地时钟冒充事件时间。
    """
    if timestamp is None:
        return None
    delta_ms = (now - timestamp).total_seconds() * 1000.0 - clock_offset_ms
    return max(0, int(round(delta_ms)))


def classify_freshness(channel: str, age_ms: int | None) -> Freshness:
    """按 §6.1 判定矩阵把数据年龄映射为 FRESH / WARN / EXPIRED。"""
    if age_ms is None:
        return Freshness.UNKNOWN
    rule = AGE_THRESHOLDS.get(channel)
    if rule is None:
        return Freshness.UNKNOWN
    if age_ms > rule.block_ms:
        return Freshness.EXPIRED
    if age_ms >= rule.warn_ms:
        return Freshness.WARN
    return Freshness.FRESH


# ---------------------------------------------------------------------------
# 规范化工具与 8 个强制字段
# ---------------------------------------------------------------------------

def _normalize(value: Any) -> Any:
    """把 Decimal / datetime / Enum / 集合转成 JSON 稳定表示，供 digest 使用。"""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (set, frozenset)):
        return [_normalize(v) for v in sorted(value, key=str)]
    if isinstance(value, (tuple, list)):
        return [_normalize(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): _normalize(v) for k, v in value.items()}
    return value


def canonical_json(payload: Mapping[str, Any]) -> str:
    """确定性 JSON：键排序、无多余空格、Decimal 走字符串，保证 digest 可复现。"""
    return json.dumps(
        _normalize(payload), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False,
    )


def sha256_hex(payload: Mapping[str, Any]) -> str:
    """返回 'sha256:<hex>' 形式的载荷摘要（DATA_CENTER.md §4.2 / §7.1）。"""
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    return "sha256:" + digest


def normalize_symbol(raw: str) -> str:
    """统一为 BASE/QUOTE 大写格式；非法符号抛 ValueError，不做静默猜测。"""
    symbol = raw.strip().upper().replace("_", "/")
    if not _SYMBOL_RE.match(symbol):
        raise ValueError(f"invalid canonical symbol: {raw!r}")
    return symbol


def normalize_exchange(raw: str) -> str:
    """交易所代码大写；非交易所源用 GLOBAL / SG / MY。"""
    return raw.strip().upper()


@dataclass
class CanonicalRecord:
    """Canonical Data Model：8 个强制字段 + 扩展字段。

    强制字段（DATA_CENTER.md §3.1）：source / exchange / symbol / timestamp /
    received_time / data_age_ms / quality_status / snapshot_id。
    """

    source: str
    exchange: str
    symbol: str
    timestamp: datetime | None
    received_time: datetime
    data_age_ms: int | None
    quality_status: QualityStatus
    snapshot_id: str

    # 扩展字段（§3.1 建议强制）
    channel: str = "tick"
    sequence: int | None = None
    timestamp_us: int | None = None
    dedup_key: str = ""
    payload_digest: str = ""
    quality_score: float = 1.0
    quality_flags: tuple[str, ...] = ()
    is_synthetic: bool = False
    clock_offset_ms: int = 0
    api_query_id: str | None = None
    price: Decimal | None = None
    bid: Decimal | None = None
    ask: Decimal | None = None
    volume_24h: Decimal | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def canonical_payload(self) -> dict[str, Any]:
        """返回用于 digest 的载荷；未提供 payload 时由已知字段构造。"""
        if self.payload:
            return dict(self.payload)
        return {
            "source": self.source, "exchange": self.exchange,
            "symbol": self.symbol, "channel": self.channel,
            "timestamp_us": self.timestamp_us, "sequence": self.sequence,
            "price": self.price, "bid": self.bid, "ask": self.ask,
            "volume_24h": self.volume_24h,
        }

    def ensure_digest(self) -> str:
        """基于当前 payload 重算并写入 payload_digest。

        每次都重算，避免「载荷已被修改但摘要仍沿用旧值」导致去重冲突
        漏判或审计失真；不得缓存陈旧摘要。
        """
        self.payload_digest = sha256_hex(self.canonical_payload())
        return self.payload_digest


def validate_mandatory_fields(rec: CanonicalRecord) -> tuple[str, ...]:
    """校验 8 个强制字段；返回违规码列表，空元组表示合法。

    注意：timestamp 允许为 NULL（§3.1 明确禁止用本地时间冒充），此时
    data_age_ms 必须为 None，否则视为伪造新鲜度。
    """
    problems: list[str] = []
    if not rec.source.strip():
        problems.append("SOURCE_EMPTY")
    if not rec.exchange.strip():
        problems.append("EXCHANGE_EMPTY")
    try:
        normalize_symbol(rec.symbol)
    except (ValueError, AttributeError):
        problems.append("SYMBOL_INVALID")
    if rec.received_time is None or rec.received_time.tzinfo is None:
        problems.append("RECEIVED_TIME_NOT_UTC")
    if rec.timestamp is not None and rec.timestamp.tzinfo is None:
        problems.append("TIMESTAMP_NOT_UTC")
    if rec.timestamp is None and rec.data_age_ms is not None:
        problems.append("AGE_WITHOUT_EVENT_TIME")
    if rec.data_age_ms is not None and rec.data_age_ms < 0:
        problems.append("DATA_AGE_NEGATIVE")
    if not isinstance(rec.quality_status, QualityStatus):
        problems.append("QUALITY_STATUS_INVALID")
    if not rec.snapshot_id.strip():
        problems.append("SNAPSHOT_ID_EMPTY")
    if rec.is_synthetic and rec.quality_status is QualityStatus.OK:
        problems.append("SYNTHETIC_NOT_LABELLED")
    return tuple(problems)


# ---------------------------------------------------------------------------
# §5.1 去重（Redis SETNX 的纯内存等价实现，目标电脑再接 REDIS_URL）
# ---------------------------------------------------------------------------

def dedup_key(rec: CanonicalRecord) -> str:
    """SHA256(exchange|symbol|channel|timestamp_us|sequence|source)。

    对齐 DATA_CENTER.md §5.1；WS 与 REST 同一事件只保留一条。
    """
    parts = "|".join((
        rec.exchange, rec.symbol, rec.channel,
        "" if rec.timestamp_us is None else str(rec.timestamp_us),
        "" if rec.sequence is None else str(rec.sequence),
        rec.source,
    ))
    return hashlib.sha256(parts.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DedupOutcome:
    """去重结果；conflict=True 表示同键不同载荷（保留先到者）。"""

    duplicate: bool
    conflict: bool
    dedup_key: str
    payload_digest: str


class DedupIndex:
    """SETNX 语义的内存去重索引，TTL 默认 300s。

    Cloud-First：云端只用内存做单测；目标电脑按 DATA_CENTER.md §1.1
    改接 Redis 7.2 的 `SETNX dedup:{key}`（不得使用 Redis 8 独有命令）。
    """

    def __init__(self, ttl_seconds: float = 300.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._seen: dict[str, tuple[float, str]] = {}
        self.duplicate_count = 0
        self.conflict_count = 0

    def _purge(self, now: float) -> None:
        for key in [k for k, (ts, _) in self._seen.items() if now - ts > self.ttl_seconds]:
            del self._seen[key]

    def check(self, rec: CanonicalRecord, *, now: float | None = None) -> DedupOutcome:
        """检查并登记一条记录；返回是否重复 / 冲突与摘要。"""
        stamp = time.time() if now is None else now
        self._purge(stamp)
        key = dedup_key(rec)
        digest = rec.ensure_digest()
        if key in self._seen:
            first_digest = self._seen[key][1]
            conflict = first_digest != digest
            self.duplicate_count += 1
            if conflict:
                self.conflict_count += 1
            return DedupOutcome(True, conflict, key, digest)
        self._seen[key] = (stamp, digest)
        return DedupOutcome(False, False, key, digest)

    def reset(self) -> None:
        """清空索引与计数，仅供测试 / 重连后使用。"""
        self._seen.clear()
        self.duplicate_count = 0
        self.conflict_count = 0


# ---------------------------------------------------------------------------
# §5.2 异常检测：滚动中位数 + MAD（双层检测的单源层）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AnomalyThresholds:
    """阈值按 symbol + volatility_regime 配置，禁止全局一刀切。"""

    window: int = 100
    min_samples: int = 20
    z_limit: float = 5.0
    roc_limit_pct: float = 1.0          # BTC 默认 1%/1s，山寨可放宽到 3
    deviation_limit_pct: float = 0.3    # 相对 5s TWAP 偏离
    future_tolerance_us: int = 250_000
    recovery_samples: int = 3          # 连续 3 个干净样本解除隔离
    escalate_samples: int = 3          # 连续 3 个异常样本升级 UNAVAILABLE


@dataclass(frozen=True)
class AnomalyVerdict:
    """单源异常检测结论；异常记录进入隔离区，不静默丢弃。"""

    status: QualityStatus
    flags: tuple[str, ...]
    z_score: float | None
    median: float | None
    quarantined: bool


class RollingMadDetector:
    """滚动窗口中位数 / MAD 异常检测。

    - 命中即 SUSPECT / OUTLIER，不丢弃，供 verify_data_source() 复核。
    - 连续 3 个通过样本自动解除；连续 3 个异常升级 UNAVAILABLE 触发重连。
    - 只做纯计算，不联网、不读取外部行情。
    """

    def __init__(self, thresholds: AnomalyThresholds | None = None) -> None:
        self.thresholds = thresholds or AnomalyThresholds()
        self._window: deque[float] = deque(maxlen=self.thresholds.window)
        self._prev_price: float | None = None
        self._clean_streak = 0
        self._bad_streak = 0
        self._quarantined = False

    def reset(self) -> None:
        self._window.clear()
        self._prev_price = None
        self._clean_streak = 0
        self._bad_streak = 0
        self._quarantined = False

    def evaluate(
        self,
        *,
        price: float | None,
        timestamp_us: int | None = None,
        now_us: int | None = None,
        bid: float | None = None,
        ask: float | None = None,
        volume: float | None = None,
        high: float | None = None,
        open_price: float | None = None,
        close: float | None = None,
        reference_twap: float | None = None,
        roc_limit_pct: float | None = None,
    ) -> AnomalyVerdict:
        """对单个样本做确定性检测，返回质量状态与命中标记。"""
        flags: list[str] = []
        th = self.thresholds
        valid_price = price is not None and price > 0

        if not valid_price:
            flags.append("INVALID_PRICE")
        if bid is not None and ask is not None and bid > ask:
            flags.append("INVALID_PRICE")
        if volume is not None and volume < 0:
            flags.append("OHLC_VIOLATION")
        if high is not None and any(
            v is not None for v in (open_price, close)
        ):
            ceiling = max(v for v in (open_price, close) if v is not None)
            if high < ceiling:
                flags.append("OHLC_VIOLATION")
        if timestamp_us is not None and now_us is not None:
            if timestamp_us > now_us + th.future_tolerance_us:
                flags.append("FUTURE_TIMESTAMP")

        z_score: float | None = None
        median: float | None = None
        if valid_price:
            samples = list(self._window)
            if len(samples) >= th.min_samples:
                median = statistics.median(samples)
                mad = statistics.median([abs(x - median) for x in samples])
                sigma = 1.4826 * mad
                z_score = abs(price - median) / max(sigma, 1e-12)
                if z_score > th.z_limit:
                    flags.append("MAD_OUTLIER")
            if self._prev_price and self._prev_price > 0:
                roc_pct = abs(price / self._prev_price - 1.0) * 100.0
                limit = roc_limit_pct if roc_limit_pct is not None else th.roc_limit_pct
                if roc_pct > limit:
                    flags.append("ROC_SPIKE")
            if reference_twap and reference_twap > 0:
                dev_pct = abs(price - reference_twap) / reference_twap * 100.0
                if dev_pct > th.deviation_limit_pct:
                    flags.append("TWAP_DEVIATION")
            self._window.append(price)
            self._prev_price = price

        if flags:
            self._bad_streak += 1
            self._clean_streak = 0
            self._quarantined = True
        else:
            self._clean_streak += 1
            self._bad_streak = 0
            if self._quarantined and self._clean_streak >= th.recovery_samples:
                self._quarantined = False

        if flags:
            hard = any(f in ("INVALID_PRICE", "OHLC_VIOLATION") for f in flags)
            statistical = any(
                f in ("MAD_OUTLIER", "ROC_SPIKE", "TWAP_DEVIATION") for f in flags
            )
            status = QualityStatus.OUTLIER if (hard or statistical) else QualityStatus.SUSPECT
            if self._bad_streak >= th.escalate_samples:
                status = QualityStatus.UNAVAILABLE
        elif self._quarantined:
            status = QualityStatus.SUSPECT
        else:
            status = QualityStatus.OK

        return AnomalyVerdict(
            status=status,
            flags=tuple(sorted(set(flags))),
            z_score=z_score,
            median=median,
            quarantined=self._quarantined,
        )


def cross_validate(
    candidates: Iterable[tuple[str, float]],
    *,
    tolerance_pct: float = 0.3,
) -> tuple[float | None, dict[str, str], bool]:
    """§5.6 多源交叉验证的确定性最小实现。

    candidates 为 (source_id, price)；返回 (加权中位数参考价,
    各源质量映射, 是否达到 >=2 独立源一致)。分歧超阈值标 DIVERGENT。
    纯计算，不代表任何真实行情。
    """
    entries = [(src, float(p)) for src, p in candidates if p is not None and p > 0]
    if not entries:
        return None, {}, False
    prices = [p for _, p in entries]
    reference = statistics.median(prices)
    verdict: dict[str, str] = {}
    agreeing = 0
    for src, price in entries:
        dev_pct = abs(price - reference) / reference * 100.0 if reference else 0.0
        if dev_pct > tolerance_pct:
            verdict[src] = QualityStatus.DIVERGENT.value
        else:
            verdict[src] = QualityStatus.OK.value
            agreeing += 1
    return reference, verdict, agreeing >= 2
