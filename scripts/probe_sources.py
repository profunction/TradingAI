"""交易所 / 数据源地区可用性探针清单（Phase 6，骨架）。

设计约束：
- 本文件在 import 与 main() 中都不联网；只生成探测项清单和判定规则。
- 所有条目默认 status=UNVERIFIED、enabled=False；禁止因配置文件写了 URL 就标记已连接。
- 不填具体 API 路径的「猜测值」：候选端点只写能力描述，真实 URL 由目标电脑按官方文档确认后回填。
- 真实探针由目标电脑执行；本文件是契约与清单，结果必须由实测写入 data_source_registry。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class ProbeStatus(str, Enum):
    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"
    UNSUPPORTED = "UNSUPPORTED"
    UNAVAILABLE = "UNAVAILABLE"
    STALE_VERIFICATION = "STALE_VERIFICATION"


@dataclass(frozen=True)
class ProbeItem:
    """一个待验证的数据源。候选字段只描述能力，不是已验证的 API 地址。"""

    source_id: str
    name: str
    # exchange | market | macro | regulator | news | fx | onchain
    category: str
    # 官方时间接口（目标机按文档确认后回填）
    time_endpoint_candidate: str | None
    # WebSocket 行情订阅（无则 None）
    ws_candidate: str | None
    symbols_to_check: tuple[str, ...]
    rate_limit_check: bool = True
    region_permission_required: bool = True
    api_key_required: bool = False
    notes: str = ""
    status: ProbeStatus = ProbeStatus.UNVERIFIED
    enabled: bool = False


# MASTER_PROMPT §5 的 9 个交易所，全部默认关闭。
EXCHANGES: tuple[ProbeItem, ...] = (
    ProbeItem(
        source_id="OKX", name="OKX", category="exchange",
        time_endpoint_candidate="官方 REST /time（目标机按文档确认）",
        ws_candidate="官方 WS 行情频道（tickers / books）",
        symbols_to_check=("BTC-USDT", "BTC-SGD"),
        notes="需确认 SG/MY 服务资格、KYC/账户等级、SGD 交易对与限频",
    ),
    ProbeItem(
        source_id="Coinbase", name="Coinbase", category="exchange",
        time_endpoint_candidate="官方 REST /time（Exchange/Advanced Trade 以文档为准）",
        ws_candidate="官方 WS 行情频道",
        symbols_to_check=("BTC-USD", "BTC-SGD"),
        notes="Exchange 与 Advanced Trade 权限差异需确认",
    ),
    ProbeItem(
        source_id="Kraken", name="Kraken", category="exchange",
        time_endpoint_candidate="官方 REST Time 接口",
        ws_candidate="官方 WS v2 行情频道",
        symbols_to_check=("XBT/USD", "XBT/GBP"),
        notes="需确认 SG/MY 可用性、v1/v2 差异、SGD/MYR 交易对",
    ),
    ProbeItem(
        source_id="Binance", name="Binance", category="exchange",
        time_endpoint_candidate="官方 REST /api/v3/time",
        ws_candidate="官方 Spot WS",
        symbols_to_check=("BTCUSDT",),
        notes="地区封锁与条款合规必须先确认；未确认前保持 DISABLED，不得作为默认价格源",
    ),
    ProbeItem(
        source_id="Luno", name="Luno", category="exchange",
        time_endpoint_candidate="官方 REST 时间戳接口（以文档为准）",
        ws_candidate="官方 WS（若提供）",
        symbols_to_check=("XBTZAR", "XBTMYR"),
        notes="需确认 SG/MY 实体与账户限制、MYR 交易对",
    ),
    ProbeItem(
        source_id="Hata", name="Hata", category="exchange",
        time_endpoint_candidate=None,
        ws_candidate=None,
        symbols_to_check=(),
        notes="公开行情 API 是否存在尚未确认；若无则标记 UNSUPPORTED，禁止模拟连接",
    ),
    ProbeItem(
        source_id="Coinhako", name="Coinhako", category="exchange",
        time_endpoint_candidate="官方公开行情接口（以文档为准）",
        ws_candidate=None,
        symbols_to_check=("BTC/SGD",),
        notes="需确认 SG 资格、是否有公开行情 API、SGD 交易对",
    ),
    ProbeItem(
        source_id="Independent Reserve", name="Independent Reserve", category="exchange",
        time_endpoint_candidate="官方 REST 行情/时间戳接口（以文档为准）",
        ws_candidate=None,
        symbols_to_check=("BTC/AUD", "BTC/SGD"),
        notes="需确认 SG 访问资格、SGD 交易对与限频",
    ),
    ProbeItem(
        source_id="MX Global", name="MX Global", category="exchange",
        time_endpoint_candidate="官方接口（以文档为准）",
        ws_candidate=None,
        symbols_to_check=("BTC/MYR",),
        notes="马来西亚本地平台；若无公开 API 则 UNSUPPORTED，禁止模拟连接",
    ),
)

# 辅助数据源与监管/宏观信息源。
AUXILIARY_SOURCES: tuple[ProbeItem, ...] = (
    ProbeItem(
        source_id="CoinGecko", name="CoinGecko", category="market",
        time_endpoint_candidate="官方 REST v3 ping（以文档为准）",
        ws_candidate=None, symbols_to_check=("bitcoin",),
        region_permission_required=False,
        notes="免费额度与限频、地区可达、ToS、币种 ID 映射",
    ),
    ProbeItem(
        source_id="DefiLlama", name="DefiLlama", category="onchain",
        time_endpoint_candidate="官方 API 健康检查（以文档为准）",
        ws_candidate=None, symbols_to_check=(),
        region_permission_required=False,
        notes="字段稳定性、更新频率、地区可达",
    ),
    ProbeItem(
        source_id="Alternative.me", name="Alternative.me Fear & Greed", category="market",
        time_endpoint_candidate="官方 FNG 端点（以文档为准）",
        ws_candidate=None, symbols_to_check=(),
        region_permission_required=False,
        notes="更新频率、历史范围",
    ),
    ProbeItem(
        source_id="FRED", name="FRED", category="macro",
        time_endpoint_candidate="官方 API 端点（需 Key）",
        ws_candidate=None, symbols_to_check=("DGS10", "CPIAUCSL"),
        api_key_required=True, region_permission_required=False,
        notes="API Key 必须合法取得，禁止写进仓库",
    ),
    ProbeItem(
        source_id="MAS", name="Monetary Authority of Singapore", category="regulator",
        time_endpoint_candidate="官方公告页 / RSS（若提供）",
        ws_candidate=None, symbols_to_check=(),
        region_permission_required=False, api_key_required=False,
        notes="确认允许程序化读取；只作监管信息，不返回交易信号",
    ),
    ProbeItem(
        source_id="BNM", name="Bank Negara Malaysia", category="regulator",
        time_endpoint_candidate="官方公告 / 汇率页面（若提供）",
        ws_candidate=None, symbols_to_check=(),
        region_permission_required=False,
        notes="确认允许程序化读取，记录 rate_type",
    ),
    ProbeItem(
        source_id="Securities Commission Malaysia", name="Securities Commission Malaysia",
        category="regulator",
        time_endpoint_candidate="官方公告页 / RSS（若提供）",
        ws_candidate=None, symbols_to_check=(),
        region_permission_required=False,
        notes="确认允许程序化读取",
    ),
    ProbeItem(
        source_id="Official News", name="官方新闻与公告", category="news",
        time_endpoint_candidate="来源白名单（交易所/项目方官网）",
        ws_candidate=None, symbols_to_check=(),
        region_permission_required=False,
        notes="外部文本视为不可信内容，防 Prompt Injection",
    ),
    ProbeItem(
        source_id="FX Rate", name="SGD/MYR/USD 官方或合法授权汇率", category="fx",
        time_endpoint_candidate="官方/持牌来源（待确认）",
        ws_candidate=None, symbols_to_check=("USD/SGD", "USD/MYR"),
        region_permission_required=False,
        notes="授权条款必须确认；记录 rate_type（官方/中间价/成交参考）",
    ),
)

PROBE_RULES: tuple[str, ...] = (
    "所有条目默认 UNVERIFIED / enabled=false，禁止在 GUI 或架构图中显示为已连接。",
    "VERIFIED 必须同时满足：REST 时间接口可达、地区/账户资格确认、时钟偏移合格、"
    "24 小时 WS 心跳成功率 ≥99%、限频已观测、且 verified_by 非空。",
    "无任何公开 API 的来源标记 UNSUPPORTED；网络不通标记 UNAVAILABLE；"
    "验证超过 30 天自动降为 STALE_VERIFICATION。",
    "Hata / MX Global 等能力未确认的来源保持 UNVERIFIED/UNSUPPORTED，禁止用样例数据填补。",
    "AI 与策略只能读取 VERIFIED 且 enabled=true 的源；Data Gate 对过期/缺失数据直接 BLOCK。",
)


@dataclass
class ProbeObservation:
    """目标电脑实测结果；字段缺失一律按不通过处理。"""

    source_id: str
    reachable: bool = False
    region_permitted: bool = False
    offset_ok: bool = False
    heartbeat_24h_rate: float = 0.0
    ws_connected: bool = False
    rate_limit_observed: bool = False
    verified_by: str = ""
    checked_at: str = ""


def judge(item: ProbeItem, observation: ProbeObservation | None) -> ProbeStatus:
    """按确定性规则判定；不做任何网络请求，也不推断未提供的字段。"""
    if observation is None or observation.source_id != item.source_id:
        return ProbeStatus.UNVERIFIED
    if item.time_endpoint_candidate is None:
        return ProbeStatus.UNSUPPORTED
    if not observation.reachable:
        return ProbeStatus.UNAVAILABLE
    if not observation.region_permitted or not observation.offset_ok:
        return ProbeStatus.UNVERIFIED
    if observation.heartbeat_24h_rate < 0.99:
        return ProbeStatus.UNVERIFIED
    if item.ws_candidate and not observation.ws_connected:
        return ProbeStatus.UNVERIFIED
    if item.rate_limit_check and not observation.rate_limit_observed:
        return ProbeStatus.UNVERIFIED
    if not observation.verified_by:
        return ProbeStatus.UNVERIFIED
    return ProbeStatus.VERIFIED


def build_probe_manifest() -> list[dict[str, Any]]:
    """输出完整清单（默认状态），供目标电脑逐项验证。"""
    manifest: list[dict[str, Any]] = []
    for item in (*EXCHANGES, *AUXILIARY_SOURCES):
        payload = asdict(item)
        payload["status"] = ProbeStatus.UNVERIFIED.value
        payload["enabled"] = False
        manifest.append(payload)
    return manifest


def main() -> int:
    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "network_access": "NONE（本工具只输出清单，不联网）",
        "rules": list(PROBE_RULES),
        "sources": build_probe_manifest(),
        "note": "本清单不是验证结果；全部条目需目标电脑实测后写入 data_source_registry。",
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
