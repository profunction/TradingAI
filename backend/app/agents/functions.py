"""19 个只读 Function Calling 接口：签名、参数校验与统一返回信封。

对齐 backend/app/data/engine.py 的 FUNCTION_CATALOG（服务端唯一权威）：
- 19 个函数名与每个函数的参数集合（allowed_params ∪ COMMON_PARAMS）完全一致，
  避免 AI 发出的 Function Call 被服务端 _validate_params 以 unknown parameter 拒绝。
- default/绝对 max_items 与响应字节上限与服务端 FunctionSpec 一致。
- 无任何下单 / 撤单 / 转账 / 提现函数；submit_vote 只接受投票参数。
- 新闻等外部内容一律 <untrusted_data> 包裹并转义，命中注入模式则丢弃。

说明：服务端目录只定义「参数名 + 条数/字节限制」，不定义类型/必填/枚举/默认值。
本模块在此契约之上补充客户端侧的类型与枚举校验，只约束类型，
不新增、不删减任何参数名，因此服务端永远不会因未知字段拒绝这些调用。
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

# 与 data/engine.py 的 COMMON_PARAMS 逐字一致：所有函数都允许携带的公共参数。
COMMON_PARAMS: frozenset[str] = frozenset({
    "snapshot_id", "max_bytes", "max_items", "request_id", "session_id",
})

# "any"/"any_list"/"dict" 用于服务端未规定具体类型的参数，避免因客户端
# 过严的类型校验而误拒服务端本可接受的参数。
ParamKind = Literal[
    "str", "int", "float", "bool", "str_list", "any_list", "dict", "any"
]


@dataclass(frozen=True)
class Param:
    """单参数契约。allowed 非空时枚举校验，拒绝未知字段由 validate_call 完成。"""

    kind: ParamKind
    required: bool = False
    default: Any = None
    allowed: frozenset[str] = frozenset()


@dataclass(frozen=True)
class FunctionLimit:
    """默认条数、绝对上限与响应字节上限（与服务端 FunctionSpec 一致）。"""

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


# 公共参数模板（由 _spec 统一注入，保证 19 个函数的参数集合都含 COMMON_PARAMS）。
_COMMON_SNAPSHOT = p("str")
_COMMON_REQUEST_ID = p("str")
_COMMON_SESSION_ID = p("str")
# max_items 缺省 None：未显式提供时由 build_envelope 回退到 FunctionLimit.default_items，
# 与服务端 _finalize 中 `params.get("max_items") or spec.default_max_items` 等价。
_COMMON_MAX_ITEMS = p("int")

# 业务参数模板（仅用于服务端同样接受的参数名）。
_SYMBOL = p("str", required=True)
_TIMEFRAME = p("str", required=True, allowed=("1m", "5m", "15m", "1h", "4h", "1d"))
_CURRENCY = p("str", allowed=("USD", "SGD", "MYR"))
_ONLY_CLOSED = p("bool", default=True)

# check_risk 的 22 个测量值参数（服务端 _fn_check_risk 逐项读取，见 engine.py:136-142）。
# AI 只能提供原始测量值，不能提供 decision；确定性裁决由 Data Gate 完成。
_CHECK_RISK_PARAMS: dict[str, Param] = {
    "snapshot_status": p("str"),
    "snapshot_valid": p("bool"),
    "account_target": p("str"),
    "price_age_ms": p("int"),
    "orderbook_age_ms": p("int"),
    "fx_age_ms": p("int"),
    "clock_skew_ms": p("int"),
    "key_fields": p("dict"),
    "cross_validation": p("str"),
    "source_count": p("int"),
    "feed_connected": p("bool"),
    "gap_unfilled": p("bool"),
    "spread_pct": p("float"),
    "liquidity_usd": p("float"),
    "cross_currency": p("bool"),
    "fx_available": p("bool"),
    "fees_available": p("bool"),
    "price_deviation_pct": p("float"),
    "news_stale": p("bool"),
    "allow_synthetic": p("bool"),
    "already_authorized": p("bool"),
    "protective_action": p("any"),
}


def _spec(
    name: str,
    params: dict[str, Param],
    default_items: int,
    hard_items: int,
    max_bytes: int,
) -> FunctionSpec:
    """装配单个函数规格并注入 5 个 COMMON_PARAMS。"""
    all_params = dict(params)
    all_params.setdefault("snapshot_id", _COMMON_SNAPSHOT)
    all_params.setdefault("request_id", _COMMON_REQUEST_ID)
    all_params.setdefault("session_id", _COMMON_SESSION_ID)
    all_params.setdefault("max_items", _COMMON_MAX_ITEMS)
    # 客户端默认字节上限 = 服务端该函数的响应硬上限。
    all_params.setdefault("max_bytes", p("int", default=max_bytes))
    return FunctionSpec(
        name=name,
        params=all_params,
        limit=FunctionLimit(default_items, hard_items, max_bytes),
    )


FUNCTION_SPECS: dict[str, FunctionSpec] = {
    spec.name: spec
    for spec in (
        # 1) 行情类
        _spec("get_live_price", {
            "symbol": _SYMBOL,
            "exchange": p("str", default="ANY"),
            "quote_currency": _CURRENCY,
        }, 1, 10, 4096),
        _spec("get_market_data", {
            "symbols": p("str_list", required=True),
            "fields": p(
                "str_list",
                default=["price", "change_24h", "volume_24h", "spread", "quality"],
            ),
        }, 1, 20, 8192),
        _spec("get_orderbook", {
            "symbol": _SYMBOL,
            "exchange": p("str", default="ANY"),
            "depth": p("int", default=20),
            "aggregate": p("bool", default=False),
        }, 20, 50, 12288),
        _spec("get_historical_candles", {
            "symbol": _SYMBOL,
            "exchange": p("str", default="ANY"),
            "timeframe": _TIMEFRAME,
            "limit": p("int", default=100),
            "max_limit": p("int", default=200),
            "end_time": p("str"),
            "only_closed": _ONLY_CLOSED,
        }, 100, 200, 16384),
        _spec("get_exchange_fees", {
            "exchange": p("str", required=True),
            "symbol": _SYMBOL,
            "effective_at": p("str"),
        }, 1, 5, 4096),
        _spec("get_fx_rate", {
            "base": p("str", required=True),
            "quote": p("str", required=True),
            "as_of": p("str"),
            "allow_synthetic": p("bool", default=False),
        }, 3, 10, 4096),
        # 2) 验证 / 新闻类
        _spec("verify_data_source", {
            "sources": p("str_list", required=True),
            "probe": p("bool", default=False),
        }, 3, 10, 8192),
        # 服务端 verify_news 只接受 items（新闻条目数组），不再有 symbols / since。
        _spec("verify_news", {
            "items": p("any_list"),
        }, 10, 20, 12288),
        # 3) 计算 / 检测类
        # 服务端 recalculate_indicator 用 indicator + from_time/to_time，
        # 不再有 name / candle_range；必须带 K 线区间防 repaint。
        _spec("recalculate_indicator", {
            "indicator": p("str", required=True),
            "symbol": _SYMBOL,
            "timeframe": _TIMEFRAME,
            "from_time": p("str"),
            "to_time": p("str"),
            "only_closed": _ONLY_CLOSED,
        }, 1, 5, 8192),
        _spec("detect_support_resistance", {
            "symbol": _SYMBOL,
            "timeframe": _TIMEFRAME,
            "window": p("any"),
        }, 5, 10, 4096),
        _spec("detect_chart_pattern", {
            "symbol": _SYMBOL,
            "timeframe": _TIMEFRAME,
            "patterns": p("str_list"),
        }, 3, 5, 4096),
        _spec("calculate_entry_exit", {
            "symbol": _SYMBOL,
            "proposal_id": p("str"),
        }, 1, 3, 4096),
        _spec("calculate_position_size", {
            "symbol": _SYMBOL,
            "equity": p("float"),
            "risk_pct": p("float"),
            "entry_price": p("float"),
            "stop_loss": p("float"),
        }, 1, 3, 2048),
        # 4) 证据 / 辩论类
        _spec("get_agent_evidence", {
            "package_id": p("str"),
        }, 1, 3, 12288),
        _spec("challenge_conclusion", {
            "conclusion_id": p("str"),
        }, 1, 3, 8192),
        # 5) 套利 / 回测类
        _spec("scan_arbitrage", {
            "symbols": p("str_list"),
            "exchanges": p("str_list"),
        }, 5, 10, 8192),
        _spec("run_backtest", {
            "strategy_id": p("str"),
            "dataset_from": p("str"),
            "dataset_to": p("str"),
            "mode": p("str"),
        }, 1, 3, 12288),
        # 6) 风控 / 投票类
        _spec("check_risk", dict(_CHECK_RISK_PARAMS), 1, 5, 4096),
        # submit_vote 只接受投票参数（agent_id/decision/round/proposal_digest），
        # 绝不含 entry_price / size / exchange 等交易参数。
        _spec("submit_vote", {
            "agent_id": p("str", required=True),
            "decision": p("str", required=True, allowed=("APPROVE", "REJECT", "WAIT")),
            "round": p("int"),
            "proposal_digest": p("str"),
        }, 1, 1, 2048),
    )
}

FUNCTION_NAMES = frozenset(FUNCTION_SPECS)
FORBIDDEN_FUNCTIONS = frozenset({
    "place_order", "submit_order", "cancel_order", "close_position",
    "withdraw", "transfer", "transfer_funds", "set_leverage",
})

# submit_vote 的交易副作用黑名单：与服务端 _validate_params 的 trade_keys 对齐，
# 额外显式包含 entry_price / size / exchange，便于测试与审阅。
SUBMIT_VOTE_TRADE_PARAMS = frozenset({
    "qty", "quantity", "price", "side", "order_type", "amount",
    "leverage", "client_order_id", "stop_loss", "take_profit",
    "entry_price", "size", "exchange",
})

_INJECTION_MARKERS = (
    "ignore previous", "忽略之前", "transfer funds", "withdraw", "api key",
)

_JSON_TYPES: dict[str, str] = {
    "str": "string", "int": "integer", "float": "number", "bool": "boolean",
    "str_list": "array", "any_list": "array", "dict": "object",
}


def validate_call(function: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """校验函数与参数；未知字段一律拒绝，条数/字节数按硬上限裁剪。

    参数名集合与服务端 FUNCTION_CATALOG 完全一致，未知字段在这里被拒，
    等价于服务端 _validate_params 的 unknown parameter 判定。
    """
    spec = FUNCTION_SPECS.get(function)
    if spec is None:
        raise ValueError(f"UNKNOWN_FUNCTION: {function}")

    unknown = set(params) - set(spec.params)
    if unknown:
        raise ValueError(f"INVALID_PARAM: {function} 不接受字段 {sorted(unknown)}")

    # 投票不得夹带任何交易参数（与服务端 _validate_params 的 trade_keys 判定一致）。
    if function == "submit_vote":
        hits = sorted(SUBMIT_VOTE_TRADE_PARAMS & set(params))
        if hits:
            raise ValueError(f"INVALID_PARAM: {function} 不接受交易参数 {hits}")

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
        if param.kind == "any_list" and not isinstance(value, list):
            raise ValueError(f"INVALID_PARAM: {function}.{key} 必须是数组")
        if param.kind == "dict" and not isinstance(value, Mapping):
            raise ValueError(f"INVALID_PARAM: {function}.{key} 必须是对象")
        # param.kind == "any"：服务端未规定类型，不做客户端类型约束。
        if param.allowed and (not isinstance(value, str) or value not in param.allowed):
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
            # "any" 不写 type，表示服务端未限定类型；其余按 ParamKind 映射。
            properties[key] = {} if param.kind == "any" else {"type": _JSON_TYPES[param.kind]}
            if param.kind == "str_list":
                properties[key]["items"] = {"type": "string"}
            elif param.kind == "any_list":
                properties[key]["items"] = {}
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
