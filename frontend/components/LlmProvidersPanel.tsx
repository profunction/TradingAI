"use client";

// 付费 AI 就绪面板 + 真实花费 —— 数据来自 /api/llm/{providers,spend}（api_usage 表）。
//
// 关键设计：默认**不发任何网络请求**。要验证某个 provider 能不能用，必须点「探测」，
// 那才会真实调用一次（max_tokens=16）并记一笔账。这样列表本身不会偷偷烧钱。
// 4/5 配置时明确显示 Hybrid 锁定，不把「配置了 key」说成「可用」。

import type { ColumnDef } from "@tanstack/react-table";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { DataTable } from "@/components/ui/data-table";
import { useI18n } from "@/lib/i18n";

type Probe = {
  id: number;
  call_status: string;
  error_code: string | null;
  actual_cost: number | null;
  input_tokens: number;
  output_tokens: number;
  called_at: string | null;
};

type Slot = {
  slot: string;
  provider: string;
  key_env: string;
  key_configured: boolean;
  model_id: string;
  last_probe: Probe | null;
};

type ProvidersResponse = {
  required_for_hybrid: number;
  configured: number;
  hybrid_ready: boolean;
  note: string;
  slots: Slot[];
};

type Spend = { today_sgd: number; month_sgd: number; calls_today: number; calls_total: number };

export function LlmProvidersPanel() {
  const { t } = useI18n();
  const [data, setData] = useState<ProvidersResponse | null>(null);
  const [spend, setSpend] = useState<Spend | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [probing, setProbing] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [p, s] = await Promise.all([
        fetch("/api/llm/providers", { cache: "no-store" }),
        fetch("/api/llm/spend", { cache: "no-store" }),
      ]);
      if (!p.ok) throw new Error(`providers HTTP ${p.status}`);
      setData((await p.json()) as ProvidersResponse);
      if (s.ok) setSpend((await s.json()) as Spend);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const probe = useCallback(
    async (slot: string) => {
      setProbing(slot);
      try {
        const res = await fetch(`/api/llm/probe?slot=${encodeURIComponent(slot)}`, { method: "POST" });
        const body = (await res.json()) as { ok?: boolean; status?: string; error?: string; detail?: { message?: string } };
        if (!res.ok) {
          toast.error(`${slot} · ${body.detail?.message ?? res.status}`);
        } else if (body.ok) {
          toast.success(`${slot} · ${body.status}`);
        } else {
          toast.error(`${slot} · ${body.error}`);
        }
        await load();
      } catch (cause) {
        toast.error(cause instanceof Error ? cause.message : String(cause));
      } finally {
        setProbing(null);
      }
    },
    [load],
  );

  const columns = useMemo<ColumnDef<Slot, unknown>[]>(
    () => [
      {
        accessorKey: "slot",
        header: t("cost.slot"),
        cell: (ctx) => <span className="font-mono">{ctx.row.original.slot}</span>,
      },
      {
        accessorKey: "model_id",
        header: t("cost.model"),
        cell: (ctx) => <span className="font-mono text-muted-foreground">{ctx.row.original.model_id}</span>,
      },
      {
        id: "key",
        header: t("cost.key"),
        accessorFn: (row) => (row.key_configured ? 1 : 0),
        cell: (ctx) => (
          <span
            className={
              ctx.row.original.key_configured
                ? "font-mono text-emerald-600 dark:text-emerald-400"
                : "font-mono text-muted-foreground"
            }
          >
            {ctx.row.original.key_configured ? t("cost.keySet") : t("cost.keyMissing")}
          </span>
        ),
      },
      {
        id: "last",
        header: t("cost.lastProbe"),
        enableSorting: false,
        cell: (ctx) => {
          const last = ctx.row.original.last_probe;
          if (!last) return <span className="text-muted-foreground">{t("cost.never")}</span>;
          const failed = last.call_status !== "OK";
          return (
            <span className={`font-mono ${failed ? "text-destructive" : "text-emerald-600 dark:text-emerald-400"}`}>
              {failed ? last.error_code ?? "ERROR" : "OK"}
              {last.actual_cost !== null ? ` · $${last.actual_cost.toFixed(8)}` : ""}
            </span>
          );
        },
      },
      {
        id: "actions",
        header: "",
        enableSorting: false,
        cell: (ctx) => (
          <button
            type="button"
            disabled={!ctx.row.original.key_configured || probing !== null}
            onClick={() => void probe(ctx.row.original.slot)}
            className="rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground transition-colors hover:bg-accent disabled:cursor-not-allowed disabled:opacity-40"
          >
            {probing === ctx.row.original.slot ? t("cost.probing") : t("cost.probe")}
          </button>
        ),
      },
    ],
    [t, probing, probe],
  );

  return (
    <section className="space-y-4">
      {error ? (
        <div className="rounded-md border border-destructive/40 bg-destructive/5 p-2">
          <p className="font-mono text-xs text-destructive">{error}</p>
        </div>
      ) : null}

      {data ? (
        <>
          <div
            className={`rounded-lg border p-3 text-xs ${
              data.hybrid_ready
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
                : "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400"
            }`}
          >
            <p className="font-medium">
              {t("cost.configured")}: {data.configured} / {data.required_for_hybrid}
              {data.hybrid_ready ? ` · ${t("cost.hybridReady")}` : ` · ${t("cost.hybridLocked")}`}
            </p>
            <p className="mt-1 opacity-80">{data.note}</p>
          </div>

          {spend ? (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {[
                { label: t("cost.spendToday"), value: `S$${spend.today_sgd.toFixed(6)}` },
                { label: t("cost.spendMonth"), value: `S$${spend.month_sgd.toFixed(6)}` },
                { label: t("cost.callsToday"), value: String(spend.calls_today) },
                { label: t("cost.callsTotal"), value: String(spend.calls_total) },
              ].map((card) => (
                <div key={card.label} className="rounded border bg-card/40 p-2">
                  <p className="text-[10px] uppercase tracking-wider text-muted-foreground">{card.label}</p>
                  <p className="mt-0.5 font-mono text-sm font-semibold">{card.value}</p>
                </div>
              ))}
            </div>
          ) : null}

          <DataTable columns={columns} data={data.slots} rowKey={(row) => row.slot} />
        </>
      ) : null}
    </section>
  );
}
