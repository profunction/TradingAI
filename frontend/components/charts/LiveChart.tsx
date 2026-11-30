"use client";

// 实时图表容器 —— 数据来自后端 /api/market/candles（CCXT 从交易所公开端点取回）。
//
// 这里只做三件事：选交易所/交易对/周期、拉数据、把真实 K 线交给 KLineChart。
// 拉取失败时清空 candles 并显示真实错误，绝不保留上一次的数据冒充新数据。

import { useCallback, useEffect, useState } from "react";

import { KLineChartTerminal } from "@/components/charts/KLineChartTerminal";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useI18n } from "@/lib/i18n";
import type { Candle } from "@/lib/types";

const EXCHANGES = ["binance", "okx", "kraken", "coinbase"] as const;
const SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"] as const;
const TIMEFRAMES = ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w"] as const;
const LIMIT = 500;
const QUOTE_POLL_MS = 10_000;

type CandlesResponse = {
  source: string;
  symbol: string;
  timeframe: string;
  count: number;
  candles: Candle[];
};

type Quote = {
  last: number | null;
  bid: number | null;
  ask: number | null;
  spread_bps: number | null;
  age_ms: number | null;
};

export function LiveChart() {
  const { t } = useI18n();
  const [exchange, setExchange] = useState<string>("binance");
  const [symbol, setSymbol] = useState<string>("BTC/USDT");
  const [timeframe, setTimeframe] = useState<string>("1h");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [meta, setMeta] = useState<{ source: string; count: number; at: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [loading, setLoading] = useState(false);

  const loadCandles = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ exchange, symbol, timeframe, limit: String(LIMIT) });
      const res = await fetch(`/api/market/candles?${params}`, { cache: "no-store" });
      const body = (await res.json().catch(() => null)) as
        | (CandlesResponse & { detail?: { message?: string } })
        | null;
      if (!res.ok || !body) {
        throw new Error(body?.detail?.message ?? `HTTP ${res.status}`);
      }
      setCandles(body.candles);
      setMeta({ source: body.source, count: body.count, at: Date.now() });
    } catch (cause) {
      // 失败就清空，绝不显示旧 K 线假装是刚拉到的
      setCandles([]);
      setMeta(null);
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setLoading(false);
    }
  }, [exchange, symbol, timeframe]);

  useEffect(() => {
    void loadCandles();
  }, [loadCandles]);

  // 报价单独轮询：K 线只在切换币种/周期时拉，报价要持续更新。
  useEffect(() => {
    let cancelled = false;
    const pull = async () => {
      try {
        const params = new URLSearchParams({ symbols: symbol, exchanges: exchange });
        const res = await fetch(`/api/market/tickers?${params}`, { cache: "no-store" });
        if (!res.ok) return;
        const body = (await res.json()) as { quotes?: Quote[] };
        if (!cancelled && body.quotes && body.quotes.length > 0) setQuote(body.quotes[0]);
      } catch {
        // 单次失败忽略，下一次继续；K 线错误会单独显示
      }
    };
    void pull();
    const timer = setInterval(() => void pull(), QUOTE_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [symbol, exchange]);

  const ageSeconds = quote?.age_ms === null || quote?.age_ms === undefined ? null : Math.round(quote.age_ms / 1000);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select value={exchange} onValueChange={setExchange}>
          <SelectTrigger aria-label="Exchange" className="w-[7.5rem]">
            <SelectValue>{exchange}</SelectValue>
          </SelectTrigger>
          <SelectContent>
            {EXCHANGES.map((id) => (
              <SelectItem key={id} value={id}>
                {id}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select value={symbol} onValueChange={setSymbol}>
          <SelectTrigger aria-label="Symbol" className="w-[8.5rem]">
            <SelectValue>{symbol}</SelectValue>
          </SelectTrigger>
          <SelectContent>
            {SYMBOLS.map((id) => (
              <SelectItem key={id} value={id}>
                {id}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <button
          type="button"
          onClick={() => void loadCandles()}
          disabled={loading}
          className="rounded border border-border px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:bg-accent disabled:opacity-50"
        >
          {loading ? t("market.loading") : t("market.refresh")}
        </button>

        <span className="font-mono text-xs text-muted-foreground">
          {quote?.last === null || quote?.last === undefined ? "—" : quote.last}
        </span>
        {ageSeconds !== null ? (
          <span className="rounded border border-border px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
            {t("market.age")} {ageSeconds}s
          </span>
        ) : null}
        {meta ? (
          <span className="font-mono text-[10px] text-muted-foreground">
            {meta.source} · {meta.count} {t("market.bars")}
          </span>
        ) : null}
      </div>

      {error ? (
        <div className="rounded-md border border-destructive/40 bg-destructive/5 p-2">
          <p className="font-mono text-xs text-destructive">{error}</p>
        </div>
      ) : null}

      <KLineChartTerminal
        candles={candles}
        symbol={symbol}
        timeframes={[...TIMEFRAMES]}
        defaultTimeframe={timeframe}
        onTimeframeChange={setTimeframe}
      />
    </div>
  );
}
