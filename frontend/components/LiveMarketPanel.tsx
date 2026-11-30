"use client";

// 实时行情总览 —— 数据来自 /api/market/tickers（CCXT 并发拉 4 家交易所的公开报价）。
//
// 同一交易对在不同交易所的价格差是真实存在的（套利空间就藏在这里），所以按
// 交易对 + 交易所两列交叉展示，不合并、不取平均。失败项单独列出，不隐藏。

import type { ColumnDef } from "@tanstack/react-table";
import { useCallback, useEffect, useMemo, useState } from "react";

import { DataTable } from "@/components/ui/data-table";
import { useI18n } from "@/lib/i18n";

const SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"];
const POLL_MS = 10_000;

type Quote = {
  exchange: string;
  symbol: string;
  last: number | null;
  bid: number | null;
  ask: number | null;
  spread_bps: number | null;
  quote_volume: number | null;
  age_ms: number | null;
  source: string;
};

type Failure = { exchange: string; symbol: string; code: string; message: string };

function fmt(value: number | null, digits = 2): string {
  if (value === null || value === undefined) return "—";
  if (Math.abs(value) >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}B`;
  if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
  return value.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function LiveMarketPanel() {
  const { t } = useI18n();
  const [quotes, setQuotes] = useState<Quote[]>([]);
  const [failures, setFailures] = useState<Failure[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams({ symbols: SYMBOLS.join(",") });
      const res = await fetch(`/api/market/tickers?${params}`, { cache: "no-store" });
      const body = (await res.json().catch(() => null)) as
        | { quotes?: Quote[]; errors?: Failure[]; detail?: { message?: string } }
        | null;
      if (!res.ok || !body) throw new Error(body?.detail?.message ?? `HTTP ${res.status}`);
      setQuotes(body.quotes ?? []);
      setFailures(body.errors ?? []);
      setUpdatedAt(Date.now());
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [load]);

  const columns = useMemo<ColumnDef<Quote, unknown>[]>(
    () => [
      {
        accessorKey: "symbol",
        header: t("market.symbol"),
        cell: (ctx) => <span className="font-mono">{ctx.row.original.symbol}</span>,
      },
      {
        accessorKey: "exchange",
        header: t("market.exchange"),
        cell: (ctx) => <span className="font-mono text-muted-foreground">{ctx.row.original.exchange}</span>,
      },
      {
        accessorKey: "last",
        header: t("market.last"),
        cell: (ctx) => (
          <span className="font-mono font-semibold">{fmt(ctx.row.original.last)}</span>
        ),
      },
      {
        accessorKey: "bid",
        header: "Bid",
        cell: (ctx) => <span className="font-mono text-muted-foreground">{fmt(ctx.row.original.bid)}</span>,
      },
      {
        accessorKey: "ask",
        header: "Ask",
        cell: (ctx) => <span className="font-mono text-muted-foreground">{fmt(ctx.row.original.ask)}</span>,
      },
      {
        id: "spread_bps",
        header: t("market.spread"),
        accessorFn: (row) => row.spread_bps ?? -1,
        cell: (ctx) => {
          const bps = ctx.row.original.spread_bps;
          return (
            <span className="font-mono text-muted-foreground">{bps === null ? "—" : `${bps} bps`}</span>
          );
        },
      },
      {
        id: "quote_volume",
        header: t("market.volume"),
        accessorFn: (row) => row.quote_volume ?? -1,
        cell: (ctx) => (
          <span className="font-mono text-muted-foreground">{fmt(ctx.row.original.quote_volume, 0)}</span>
        ),
      },
      {
        id: "age_ms",
        header: t("market.age"),
        accessorFn: (row) => row.age_ms ?? -1,
        cell: (ctx) => {
          const age = ctx.row.original.age_ms;
          return (
            <span className="font-mono text-muted-foreground">
              {age === null ? "—" : `${Math.round(age / 1000)}s`}
            </span>
          );
        },
      },
    ],
    [t],
  );

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">{t("market.note")}</p>
        <p className="font-mono text-[10px] text-muted-foreground">
          {updatedAt ? new Date(updatedAt).toLocaleTimeString() : "—"}
        </p>
      </div>

      {error ? (
        <div className="rounded-md border border-destructive/40 bg-destructive/5 p-2">
          <p className="font-mono text-xs text-destructive">{error}</p>
        </div>
      ) : null}

      <DataTable
        columns={columns}
        data={quotes}
        emptyLabel={t("market.empty")}
        initialSorting={[{ id: "symbol", desc: false }]}
        rowKey={(row, index) => `${row.exchange}-${row.symbol}-${index}`}
      />

      {failures.length > 0 ? (
        <div className="space-y-1 rounded-md border border-amber-500/40 bg-amber-500/10 p-2">
          <p className="text-[11px] font-medium text-amber-700 dark:text-amber-400">
            {t("market.failures")} ({failures.length})
          </p>
          {failures.map((item) => (
            <p key={`${item.exchange}-${item.symbol}`} className="font-mono text-[10px] text-amber-700 dark:text-amber-400">
              {item.exchange} {item.symbol} · {item.code}
            </p>
          ))}
        </div>
      ) : null}
    </section>
  );
}
