"""19 个只读 Function Calling 接口：签名、参数校验与统一返回信封。

对齐 docs/DATA_CENTER.md §7：
- 无任何下单 / 撤单 / 转账 / 提现函数；submit_vote 只允许投票。
- 默认 max_bytes=8192，单次硬上限 32768，按 max_items 裁剪并报告 truncated。
- 新闻等外部内容一律 <untrusted_data> 包裹并转义，命中注入模式则丢弃。
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.app.agents.evidence import wrap_untrusted

DEFAULT_MAX_BYTES = 8 * 1024
GLOBAL_MAX_BYTES = 32 * 1024

ParamKind = Literal["str", "int", "float", "bool", "str_list"]


@dataclass(frozen=True)
class Param:
    """单参数契约。allowed 非空时枚举校验，拒绝未知字段由 validate_call 完成。"""

    kind: ParamKind
    required: bool = False
    default: Any = None
    allowed: frozenset[str] = frozenset()


@dataclass(frozen=True)
class FunctionLimit:
    """默认条数、绝对上限与响应字节上限。"""

    default_items: int
    hard_items: int
    max_bytes: int


@dataclass(frozen=True)
class FunctionSpec:
    name: str
    params: Mapping[str, Param]
    limit: FunctionLimit
    readonly: bool = True


class DataEnvelope(BaseModel):
    """所有数据查询的统一返回信封。"""

    schema_version: str = "1.0"
    query_id: str
    function: str
    request_id: str
    snapshot_id: str
    as_of_ts: str
    payload_digest: str
    data: list[Any]
    meta: dict[str, Any]
    limits: dict[str, Any]
    warnings: list[str] = Field(default_factory=list)


def p(
    kind: ParamKind,
    required: bool = False,
    default: Any = None,
    allowed: tuple[str, ...] = (),
) -> Param:
    """Param 构造糖，减少注册表噪音。"""
    return Param(kind=kind, required=required, default=default, allowed=frozenset(allowed))


_SNAPSHOT = p("str")
_MAX_BYTES = p("int", default=DEFAULT_MAX_BYTES)
_MAX_ITEMS = p("int", default=1)
_ONLY_CLOSED = p("bool", default=True)
_TIMEFRAME = p("str", required=True, allowed=("1m", "5m", "15m", "1h", "4h", "1d"))
_CANDLE_RANGE = p("str", required=True)
_SYMBOL = p("str", required=True)


def _spec(
    name: str,
    params: dict[str, Param],
    default_items: int,
    hard_items: int,
    max_bytes: int,
) -> FunctionSpec:
    all_params = dict(params)
    all_params.setdefault("max_bytes", _MAX_BYTES)
    return FunctionSpec(
        name=name,
        params=all_params,
        limit=FunctionLimit(default_items, hard_items, max_bytes),
    )


FUNCTION_SPECS: dict[str, FunctionSpec] = {
    spec.name: spec
    for spec in (
        _spec("get_live_price", {
            "symbol": _SYMBOL, "exchange": p("str", default="ANY"),
            "quote_currency": p("str", allowed=("USD", "SGD", "MYR")),
            "snapshot_id": _SNAPSHOT,
        }, 1, 10, 4096),
        _spec("get_market_data", {
            "symbols": p("str_list", required=True),
            "fields": p(
                "str_list", default=["price", "change_24h", "volume_24h", "spread", "quality"]
            ),
            "snapshot_id": _SNAPSHOT, "max_items": p("int", default=20),
        }, 1, 20, 8192),
        _spec("get_orderbook", {
            "symbol": _SYMBOL, "exchange": p("str", default="ANY"),
            "depth": p("int", default=20), "aggregate": p("bool", default=False),
            "snapshot_id": _SNAPSHOT,
        }, 20, 50, 12288),
        _spec("get_historical_candles", {
            "symbol": _SYMBOL, "exchange": p("str", default="ANY"),
            "timeframe": _TIMEFRAME, "limit": p("int", default=100),
            "max_limit": p("int", default=200), "end_time": p("str"),
            "only_closed": _ONLY_CLOSED, "snapshot_id": _SNAPSHOT,
        }, 100, 200, 16384),
        _spec("get_exchange_fees", {
            "exchange": p("str", required=True), "symbol": _SYMBOL,
            "effective_at": p("str"),
        }, 1, 5, 4096),
        _spec("get_fx_rate", {
            "base": p("str", required=True), "quote": p("str", required=True),
            "as_of": p("str"), "allow_synthetic": p("bool", default=False),
        }, 3, 10, 4096),
        _spec("verify_data_source", {
            "sources": p("str_list", required=True), "probe": p("bool", default=False),
            "snapshot_id": _SNAPSHOT, "max_items": p("int", default=3),
        }, 3, 10, 8192),
        _spec("verify_news", {
            "symbols": p("str_list"), "since": p("str"), "snapshot_id": _SNAPSHOT,
            "max_items": p("int", default=10),
        }, 10, 20, 12288),
        _spec("recalculate_indicator", {
            "name": p("str", required=True), "symbol": _SYMBOL,
            "timeframe": _TIMEFRAME, "candle_range": _CANDLE_RANGE,
            "only_closed": _ONLY_CLOSED, "snapshot_id": _SNAPSHOT,
            "max_items": p("int", default=1),
        }, 1, 5, 8192),
        _spec("detect_support_resistance", {
            "symbol": _SYMBOL, "timeframe": _TIMEFRAME, "candle_range": _CANDLE_RANGE,
            "only_closed": _ONLY_CLOSED, "snapshot_id": _SNAPSHOT,
            "max_items": p("int", default=5),
        }, 5, 10, 4096),
        _spec("detect_chart_pattern", {
            "symbol": _SYMBOL, "timeframe": _TIMEFRAME, "candle_range": _CANDLE_RANGE,
            "only_closed": _ONLY_CLOSED, "snapshot_id": _SNAPSHOT,
            "max_items": p("int", default=3),
        }, 3, 5, 4096),
        _spec("calculate_entry_exit", {
            "symbol": _SYMBOL, "strategy": p("str", required=True),
            "snapshot_id": _SNAPSHOT, "max_items": p("int", default=1),
        }, 1, 3, 4096),
        _spec("calculate_position_size", {
            "symbol": _SYMBOL, "risk_pct": p("float", required=True),
            "snapshot_id": _SNAPSHOT, "max_items": p("int", default=1),
        }, 1, 3, 2048),
        _spec("get_agent_evidence", {
            "query_id": p("str", required=True), "snapshot_id": _SNAPSHOT,
            "max_items": p("int", default=1),
        }, 1, 3, 12288),
        _spec("challenge_conclusion", {
            "conclusion": p("str", required=True), "snapshot_id": _SNAPSHOT,
            "max_items": p("int", default=1),
        }, 1, 3, 8192),
        _spec("scan_arbitrage", {
            "symbols": p("str_list"), "snapshot_id": _SNAPSHOT,
            "max_items": p("int", default=5),
        }, 5, 10, 8192),
        _spec("run_backtest", {
            "strategy": p("str", required=True), "from_ts": p("str", required=True),
            "to_ts": p("str", required=True), "snapshot_id": _SNAPSHOT,
            "max_items": p("int", default=1),
        }, 1, 3, 12288),
        _spec("check_risk", {
            "symbol": _SYMBOL, "snapshot_id": _SNAPSHOT,
            "max_items": p("int", default=1),
        }, 1, 5, 4096),
        # submit_vote 只允许投票；没有 entry_price / size / exchange 等交易参数。
        _spec("submit_vote", {
            "vote": p("str", required=True, allowed=("APPROVE", "REJECT", "WAIT")),
            "proposal_version": p("int", required=True),
            "rationale": p("str", required=True),
            "dissent": p("str"),
            "snapshot_id": _SNAPSHOT,
        }, 1, 1, 2048),
    )
}

FUNCTION_NAMES = frozenset(FUNCTION_SPECS)
FORBIDDEN_FUNCTIONS = frozenset({
    "place_order", "submit_order", "cancel_order", "close_position",
    "withdraw", "transfer", "transfer_funds", "set_leverage",
})

_INJECTION_MARKERS = (
    "ignore previous", "忽略之前", "transfer funds", "withdraw", "api key",
)


def validate_call(function: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """校验函数与参数；未知字段一律拒绝，条数/字节数按硬上限裁剪。"""
    spec = FUNCTION_SPECS.get(function)
    if spec is None:
        raise ValueError(f"UNKNOWN_FUNCTION: {function}")

    unknown = set(params) - set(spec.params)
    if unknown:
        raise ValueError(f"INVALID_PARAM: {function} 不接受字段 {sorted(unknown)}")

    normalized: dict[str, Any] = {}
    for key, param in spec.params.items():
        value = params[key] if key in params else param.default
        if value is None:
            if param.required:
                raise ValueError(f"INVALID_PARAM: {function}.{key} 必填")
            continue
        if param.kind == "str" and not isinstance(value, str):
            raise ValueError(f"INVALID_PARAM: {function}.{key} 必须是字符串")
        if param.kind == "int" and (isinstance(value, bool) or not isinstance(value, int)):
            raise ValueError(f"INVALID_PARAM: {function}.{key} 必须是整数")
        if param.kind == "float" and (
            isinstance(value, bool) or not isinstance(value, (int, float))
        ):
            raise ValueError(f"INVALID_PARAM: {function}.{key} 必须是数字")
        if param.kind == "bool" and not isinstance(value, bool):
            raise ValueError(f"INVALID_PARAM: {function}.{key} 必须是布尔值")
        if param.kind == "str_list" and (
            not isinstance(value, list) or not all(isinstance(item, str) for item in value)
        ):
            raise ValueError(f"INVALID_PARAM: {function}.{key} 必须是字符串数组")
        if param.allowed and value not in param.allowed:
            raise ValueError(f"INVALID_PARAM: {function}.{key} 不在允许值内")
        normalized[key] = value

    for key in ("max_items", "limit", "depth", "max_limit"):
        if key in normalized:
            normalized[key] = max(1, min(normalized[key], spec.limit.hard_items))

    normalized["max_bytes"] = max(
        1,
        min(normalized.get("max_bytes", DEFAULT_MAX_BYTES), spec.limit.max_bytes, GLOBAL_MAX_BYTES),
    )
    return normalized


def _sanitize_news(items: Sequence[Any], warnings: list[str]) -> list[Any]:
    """丢弃命中注入模式的外部内容，其余用 <untrusted_data> 包裹。"""
    kept: list[Any] = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("content"), str):
            content = item["content"]
            if any(marker in content.lower() for marker in _INJECTION_MARKERS):
                warnings.append("prompt_injection_dropped")
                continue
            kept.append({**item, "content": wrap_untrusted(content)})
        else:
            kept.append(item)
    return kept


def build_envelope(
    function: str,
    params: Mapping[str, Any],
    data: Sequence[Any],
    *,
    snapshot_id: str,
    as_of_ts: str,
    data_age_ms: int | None,
    quality_status: str,
    request_id: str = "",
    source: str = "UNKNOWN",
    exchange: str = "ANY",
    symbol: str = "ANY",
    extra_warnings: Sequence[str] = (),
) -> DataEnvelope:
    """构造统一信封：裁剪到 max_items / max_bytes，并记录截断与缺失字段。"""
    normalized = validate_call(function, params)
    spec = FUNCTION_SPECS[function]
    warnings = list(extra_warnings)

    if not snapshot_id:
        warnings.append("missing_snapshot_id")
    if not as_of_ts:
        warnings.append("missing_as_of_ts")
    if data_age_ms is None:
        warnings.append("missing_data_age_ms")
    if not quality_status:
        warnings.append("missing_quality_status")

    items = list(data)
    if function == "verify_news":
        items = _sanitize_news(items, warnings)

    max_items = normalized.get(
        "max_items", normalized.get("limit", normalized.get("depth", spec.limit.default_items))
    )
    omitted = max(0, len(items) - max_items)
    items = items[:max_items]
    max_bytes = normalized["max_bytes"]

    payload = json.dumps(
        items, separators=(",", ":"), sort_keys=True, ensure_ascii=False
    ).encode("utf-8")
    while len(payload) > max_bytes and items:
        items.pop()
        omitted += 1
        payload = json.dumps(
            items, separators=(",", ":"), sort_keys=True, ensure_ascii=False
        ).encode("utf-8")

    truncated = omitted > 0
    seed = f"{function}|{request_id}|{snapshot_id}|{as_of_ts}".encode("utf-8")
    return DataEnvelope(
        query_id=f"QRY-{hashlib.sha256(seed).hexdigest()[:16]}",
        function=function,
        request_id=request_id,
        snapshot_id=snapshot_id,
        as_of_ts=as_of_ts,
        payload_digest=f"sha256:{hashlib.sha256(payload).hexdigest()}",
        data=items,
        meta={
            "source": source,
            "exchange": exchange,
            "symbol": symbol,
            "timestamp": as_of_ts,
            "data_age_ms": data_age_ms,
            "quality_status": quality_status,
            "quality_flags": [],
        },
        limits={
            "max_bytes": max_bytes,
            "returned_bytes": len(payload),
            "truncated": truncated,
            "omitted_count": omitted,
        },
        warnings=warnings,
    )


def to_openai_tools() -> list[dict[str, Any]]:
    """导出 JSON Schema 工具定义；additionalProperties=false 拒绝未知字段。"""
    tools: list[dict[str, Any]] = []
    for name, spec in FUNCTION_SPECS.items():
        properties: dict[str, Any] = {}
        required: list[str] = []
        for key, param in spec.params.items():
            json_type = {
                "str": "string", "int": "integer", "float": "number",
                "bool": "boolean", "str_list": "array",
            }[param.kind]
            properties[key] = {"type": json_type}
            if param.kind == "str_list":
                properties[key]["items"] = {"type": "string"}
            if param.allowed:
                properties[key]["enum"] = sorted(param.allowed)
            if param.required:
                required.append(key)
        tools.append({
            "type": "function",
            "function": {
                "name": name,
                "description": f"只读数据查询 {name}；不包含任何下单副作用。",
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                    "additionalProperties": False,
                },
            },
        })
    return tools
