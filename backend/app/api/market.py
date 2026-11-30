"""真实行情 HTTP 层 —— 数据全部经 CCXT 从交易所公开端点取回。

三个端点都只读。任何失败都以 `errors[]` 原样返回，不填默认值、不复用旧值冒充新值。
价格未经任何加工，也不构成可成交价承诺；`age_ms` 直接暴露数据新鲜度供前端展示。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend.app.api import require_view
from backend.app.data import live_market
from backend.app.security.rbac import PermissionDenied

router = APIRouter()


def _role_or_403(role: str) -> None:
    try:
        require_view(role)
    except PermissionDenied as exc:
        raise HTTPException(
            status_code=403,
            detail={"error": "RBAC_DENIED", "message": str(exc)},
        ) from exc


def _market_error(exc: live_market.MarketDataError) -> HTTPException:
    status = 503 if exc.code in {"CCXT_NOT_INSTALLED"} else 400
    return HTTPException(
        status_code=status,
        detail={"error": exc.code, "message": exc.message},
    )


@router.get("/api/market/sources")
def market_sources(role: str = "viewer") -> dict:
    """声明本端点实际支持的交易所与周期；不宣称未接线的能力。"""
    _role_or_403(role)
    return {
        "exchanges": list(live_market.EXCHANGE_IDS),
        "timeframes": list(live_market.TIMEFRAMES),
        "max_limit": live_market.MAX_LIMIT,
        "credential_required": False,
        "note": "只访问公开行情端点；不读取账户、不下单。",
    }


@router.get("/api/market/tickers")
def market_tickers(
    symbols: str = Query("BTC/USDT,ETH/USDT", description="逗号分隔，最多 12 个"),
    exchanges: str | None = Query(None, description="逗号分隔；缺省为全部支持的交易所"),
    role: str = "viewer",
) -> dict:
    """并发拉取多个交易所的实时报价。

    返回体同时包含 `quotes` 与 `errors`：某个交易所失败时其余结果照常返回，
    前端必须把 `errors` 显示出来，不能只展示成功项。
    """
    _role_or_403(role)
    symbol_list = [item.strip() for item in symbols.split(",") if item.strip()]
    exchange_list = (
        [item.strip() for item in exchanges.split(",") if item.strip()] if exchanges else None
    )
    try:
        quotes, failures = live_market.fetch_tickers(symbol_list, exchange_list)
    except live_market.MarketDataError as exc:
        raise _market_error(exc) from exc

    return {
        "source": "ccxt",
        "credential_required": False,
        "quotes": quotes,
        "errors": failures,
    }


@router.get("/api/market/candles")
def market_candles(
    exchange: str = Query("binance"),
    symbol: str = Query("BTC/USDT"),
    timeframe: str = Query("1h"),
    limit: int = Query(live_market.DEFAULT_LIMIT, ge=1, le=live_market.MAX_LIMIT),
    role: str = "viewer",
) -> dict:
    """拉真实 K 线（含当前未收盘的那根）。`time` 为秒，与前端 Candle 约定一致。"""
    _role_or_403(role)
    try:
        bars = live_market.fetch_ohlcv(exchange, symbol, timeframe, limit)
    except live_market.MarketDataError as exc:
        raise _market_error(exc) from exc

    return {
        "source": f"ccxt:{exchange}",
        "exchange": exchange,
        "symbol": live_market.normalize_symbol(symbol, exchange),
        "timeframe": timeframe,
        "count": len(bars),
        "candles": bars,
    }
