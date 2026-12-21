"""真实行情接入 —— CCXT 4.5.94（MIT，105 个交易所统一抽象）。

与 `data/adapters.py` 里 `CcxtAdapter` 骨架的区别：骨架刻意不联网（测试依赖这一点），
本模块是真正发 HTTP 请求的实现，只被 `/api/market/*` 端点调用。

硬约束：
- 只使用**公开行情端点**，不需要任何 API Key，也永远不会下单、查账户。
- 交易所与交易对走白名单校验，不接受任意字符串（防滥用与 SSRF 面）。
- 每个结果都带 `source` / `exchange` / `symbol` / `timestamp` / `received_at` / `age_ms`，
  时间戳来自交易所而非本地伪造。
- 拉取失败如实返回 `error`，绝不填默认价、不返回上一次的缓存冒充新数据。
- 客户端实例按交易所复用，保留 CCXT 内置的 rate limiter 状态（enableRateLimit）。

价格来自交易所公开 ticker，未经本项目任何加工；它**不构成**可成交价承诺。
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

# 白名单：只允许这些交易所在本端点被访问。
EXCHANGE_IDS: tuple[str, ...] = ("binance", "okx", "kraken", "coinbase")

TIMEFRAMES: tuple[str, ...] = ("1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w")

MAX_LIMIT = 1000
DEFAULT_LIMIT = 300
REQUEST_TIMEOUT_MS = 15_000

# Coinbase 的现货对是 BTC/USD，没有 USDT；其余三家默认 USDT。
_QUOTE_FALLBACK = {"coinbase": "USD"}

_CLIENTS: dict[str, Any] = {}
_CLIENT_LOCK = threading.Lock()


class MarketDataError(RuntimeError):
    """行情拉取失败；携带可展示的错误类别，绝不返回编造价格。"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class TickerQuote:
    exchange: str
    symbol: str
    last: float | None
    bid: float | None
    ask: float | None
    spread_bps: float | None
    base_volume: float | None
    quote_volume: float | None
    exchange_ts: int | None  # 毫秒，来自交易所
    received_at: int  # 毫秒，本地收包时刻
    age_ms: int | None
    source: str


@dataclass(frozen=True)
class CandleBar:
    exchange: str
    symbol: str
    timeframe: str
    time: int  # 秒（与前端 Candle.time 一致）
    open: float
    high: float
    low: float
    close: float
    volume: float
    source: str


def _client(exchange_id: str) -> Any:
    if exchange_id not in EXCHANGE_IDS:
        raise MarketDataError("EXCHANGE_NOT_ALLOWED", f"不支持的交易所：{exchange_id}")
    with _CLIENT_LOCK:
        existing = _CLIENTS.get(exchange_id)
        if existing is not None:
            return existing
        try:
            import ccxt
        except ImportError:
            raise MarketDataError(
                "CCXT_NOT_INSTALLED",
                "缺少 ccxt：请执行 pip install 'ccxt>=4.4'",
            ) from None
        factory = getattr(ccxt, exchange_id, None)
        if factory is None:
            raise MarketDataError("EXCHANGE_UNKNOWN", f"ccxt 无此交易所：{exchange_id}")
        instance = factory(
            {
                "enableRateLimit": True,  # 内置限速，避免触发交易所封禁
                "timeout": REQUEST_TIMEOUT_MS,
                # 只读：显式关闭不需要的能力，减少误用面
                "options": {"defaultType": "spot"},
            }
        )
        _CLIENTS[exchange_id] = instance
        return instance


def normalize_symbol(symbol: str, exchange_id: str) -> str:
    """把 BTCUSDT / btc-usdt / BTC/USDT 统一成 CCXT 的 BASE/QUOTE。"""
    raw = symbol.strip().upper().replace("-", "/").replace("_", "/")
    if "/" in raw:
        base, quote = raw.split("/", 1)
    elif raw.endswith("USDT"):
        base, quote = raw[: -len("USDT")], "USDT"
    elif raw.endswith("USD"):
        base, quote = raw[: -len("USD")], "USD"
    else:
        raise MarketDataError("SYMBOL_INVALID", f"无法解析交易对：{symbol}")
    if not base.isalnum() or not quote.isalnum() or len(base) > 12 or len(quote) > 6:
        raise MarketDataError("SYMBOL_INVALID", f"交易对不合法：{symbol}")
    # Coinbase 没有 USDT 现货，落回 USD
    if quote == "USDT" and exchange_id in _QUOTE_FALLBACK:
        quote = _QUOTE_FALLBACK[exchange_id]
    return f"{base}/{quote}"


def _spread_bps(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask < bid:
        return None
    return round((ask - bid) / ((ask + bid) / 2) * 10_000, 2)


def fetch_ticker(exchange_id: str, symbol: str) -> TickerQuote:
    client = _client(exchange_id)
    normalized = normalize_symbol(symbol, exchange_id)
    received = int(time.time() * 1000)
    try:
        raw = client.fetch_ticker(normalized)
    except Exception as exc:  # noqa: BLE001 - 网络/交易所错误必须如实透出
        raise MarketDataError(
            "TICKER_FETCH_FAILED", f"{exchange_id} {normalized}: {type(exc).__name__}: {exc}"
        ) from exc

    exchange_ts = raw.get("timestamp")
    age_ms = received - int(exchange_ts) if exchange_ts else None
    return TickerQuote(
        exchange=exchange_id,
        symbol=normalized,
        last=raw.get("last"),
        bid=raw.get("bid"),
        ask=raw.get("ask"),
        spread_bps=_spread_bps(raw.get("bid"), raw.get("ask")),
        base_volume=raw.get("baseVolume"),
        quote_volume=raw.get("quoteVolume"),
        exchange_ts=int(exchange_ts) if exchange_ts else None,
        received_at=received,
        age_ms=age_ms,
        source=f"ccxt:{exchange_id}",
    )


def fetch_tickers(
    symbols: list[str], exchanges: list[str] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """并发拉多个交易所 × 多个交易对，返回 (成功列表, 失败列表)。

    单个组合失败不影响其它组合；失败项带 code + message，前端如实显示。
    """
    targets = [e for e in (exchanges or list(EXCHANGE_IDS)) if e in EXCHANGE_IDS]
    if not targets:
        raise MarketDataError("EXCHANGE_NOT_ALLOWED", "没有任何合法交易所在请求列表里")
    if not symbols:
        raise MarketDataError("SYMBOL_REQUIRED", "至少需要一个交易对")
    if len(symbols) > 12:
        raise MarketDataError("SYMBOL_LIMIT", "单次最多 12 个交易对")

    quotes: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    jobs = [(exchange, symbol) for exchange in targets for symbol in symbols]

    with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
        futures = {pool.submit(fetch_ticker, ex, sym): (ex, sym) for ex, sym in jobs}
        for future in as_completed(futures):
            exchange, symbol = futures[future]
            try:
                quote = future.result()
            except MarketDataError as exc:
                failures.append(
                    {
                        "exchange": exchange,
                        "symbol": symbol,
                        "code": exc.code,
                        "message": exc.message,
                    }
                )
                continue
            except Exception as exc:  # noqa: BLE001
                failures.append(
                    {
                        "exchange": exchange,
                        "symbol": symbol,
                        "code": "UNEXPECTED",
                        "message": f"{type(exc).__name__}: {exc}",
                    }
                )
                continue
            quotes.append(
                {
                    "exchange": quote.exchange,
                    "symbol": quote.symbol,
                    "last": quote.last,
                    "bid": quote.bid,
                    "ask": quote.ask,
                    "spread_bps": quote.spread_bps,
                    "base_volume": quote.base_volume,
                    "quote_volume": quote.quote_volume,
                    "exchange_ts": quote.exchange_ts,
                    "received_at": quote.received_at,
                    "age_ms": quote.age_ms,
                    "source": quote.source,
                }
            )

    # 稳定排序，避免并发完成顺序导致前端表格乱跳
    quotes.sort(key=lambda item: (item["symbol"], item["exchange"]))
    failures.sort(key=lambda item: (item["exchange"], item["symbol"]))
    return quotes, failures


def fetch_ohlcv(
    exchange_id: str,
    symbol: str,
    timeframe: str = "1h",
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """拉真实 K 线。返回按时间升序的已收盘 + 当前未收盘 K 线。"""
    if timeframe not in TIMEFRAMES:
        raise MarketDataError("TIMEFRAME_NOT_ALLOWED", f"不支持的周期：{timeframe}")
    if not 1 <= limit <= MAX_LIMIT:
        raise MarketDataError("LIMIT_INVALID", f"limit 必须在 1..{MAX_LIMIT}")

    client = _client(exchange_id)
    normalized = normalize_symbol(symbol, exchange_id)
    try:
        rows = client.fetch_ohlcv(normalized, timeframe=timeframe, limit=limit)
    except Exception as exc:  # noqa: BLE001
        raise MarketDataError(
            "OHLCV_FETCH_FAILED",
            f"{exchange_id} {normalized} {timeframe}: {type(exc).__name__}: {exc}",
        ) from exc

    bars: list[dict[str, Any]] = []
    for row in rows:
        if len(row) < 6:
            continue
        ts, open_, high, low, close, volume = row[0], row[1], row[2], row[3], row[4], row[5]
        if None in (open_, high, low, close):
            continue
        bars.append(
            {
                # ccxt 给毫秒，前端 Candle.time 用秒
                "time": int(ts // 1000),
                "open": float(open_),
                "high": float(high),
                "low": float(low),
                "close": float(close),
                "volume": float(volume or 0.0),
            }
        )
    bars.sort(key=lambda bar: bar["time"])
    return bars
