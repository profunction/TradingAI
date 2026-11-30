"use client";

// System Health：点击后向真实后端 /health 发起一次请求，只展示真实响应（或真实失败）。
// 默认状态为 UNVERIFIED，绝不预填 "OK / DOWN / 就绪" 等模拟状态。
// 目标电脑上需由反向代理把 /health 转发到 FastAPI；本机骨架未接后端时会如实显示 UNREACHABLE。

import { useCallback, useState } from "react";
import { EmptyState } from "./EmptyState";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

type HealthState =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "ok"; payload: string }
  | { kind: "error"; message: string };

export function HealthPanel() {
  const { t } = useI18n();
  const [state, setState] = useState<HealthState>({ kind: "idle" });

  const check = useCallback(async () => {
    setState({ kind: "loading" });
    try {
      // 用 /api/health 而非 /health：本应用有 /health 页面路由，直接请求会被 Next 页面拦截。
      const response = await fetch("/api/health", { cache: "no-store" });
      const payload = await response.text();
      if (!response.ok) {
        setState({ kind: "error", message: `HTTP ${response.status}` });
        return;
      }
      // 只截断展示长度，不篡改、不补全响应内容。
      setState({ kind: "ok", payload: payload.slice(0, 4000) });
    } catch (error) {
      setState({
        kind: "error",
        message: error instanceof Error ? error.message : String(error),
      });
    }
  }, []);

  const badge: { key: string; tone: "amber" | "green" | "red" } = (() => {
    switch (state.kind) {
      case "idle":
        return { key: "common.unverified", tone: "amber" as const };
      case "loading":
        return { key: "health.checking", tone: "amber" as const };
      case "ok":
        return { key: "health.reachable", tone: "green" as const };
      case "error":
        return { key: "health.unreachable", tone: "red" as const };
      default:
        return { key: "common.unverified", tone: "amber" as const };
    }
  })();

  // 提前窄化联合类型，避免在 JSX 条件表达式里依赖复杂控制流推断。
  const detail: { label: string; body: string } | null =
    state.kind === "ok"
      ? { label: t("health.response"), body: state.payload }
      : state.kind === "error"
        ? { label: t("health.detail"), body: state.message }
        : null;

  return (
    <section className="space-y-3" aria-label={t("nav.health")}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-medium">{t("health.endpoint")}</h2>
        <button
          type="button"
          onClick={check}
          disabled={state.kind === "loading"}
          className="rounded border px-3 py-1 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground disabled:cursor-not-allowed disabled:opacity-50"
        >
          {t("health.refresh")}
        </button>
      </div>

      <p className="text-xs text-muted-foreground">{t("health.note")}</p>

      <div className="rounded-lg border bg-card">
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
          <span className="font-mono text-sm">/health</span>
          <span
            className={cn(
              "rounded border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-widest",
              badge.tone === "amber" && "border-amber-500/40 text-amber-600 dark:text-amber-400",
              badge.tone === "green" &&
                "border-emerald-500/40 text-emerald-600 dark:text-emerald-400",
              badge.tone === "red" && "border-red-500/40 text-red-600 dark:text-red-400",
            )}
          >
            {t(badge.key)}
          </span>
        </div>
        {detail && (
          <div className="border-t px-4 py-3">
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">
              {detail.label}
            </p>
            <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-3 font-mono text-xs text-foreground">
              {detail.body}
            </pre>
          </div>
        )}
      </div>

      {state.kind === "idle" && (
        <EmptyState variant="unverified" note={t("health.note")} />
      )}
    </section>
  );
}
