"use client";

// AI Research Room（MASTER_PROMPT §13）：每个 Agent 的状态/阶段/独立分析/互审/
// 支持与反对意见/数据验证/讨论轮数/投票/结论/Token/费用/耗时。
// 全部来自 props（未来接 API）。空数组时显示 UNVERIFIED，绝不硬编码任何 AI 结论或投票。

import { EmptyState } from "./EmptyState";
import { useI18n } from "@/lib/i18n";
import type { AgentResearch } from "@/lib/types";

function asText(value: string | number | null | undefined, fallback: string): string {
  if (value === null || value === undefined || value === "") return fallback;
  return String(value);
}

function listAsText(values: string[] | undefined, fallback: string): string {
  if (!values || values.length === 0) return fallback;
  return values.join(" · ");
}

export function ResearchBoard({ agents }: { agents: AgentResearch[] }) {
  const { t } = useI18n();
  const na = t("common.na");

  if (agents.length === 0) {
    return (
      <section className="space-y-3" aria-label={t("research.agents")}>
        <h2 className="text-sm font-medium">{t("research.agents")}</h2>
        <EmptyState variant="unverified" note={t("research.empty")} />
      </section>
    );
  }

  return (
    <section className="space-y-3" aria-label={t("research.agents")}>
      <h2 className="text-sm font-medium">
        {t("research.agents")} ({agents.length})
      </h2>
      <div className="grid gap-4 lg:grid-cols-2">
        {agents.map((agent) => {
          const rows: { labelKey: string; value: string }[] = [
            { labelKey: "research.status", value: asText(agent.status, na) },
            { labelKey: "research.stage", value: asText(agent.stage, na) },
            {
              labelKey: "research.independent",
              value: asText(agent.independentAnalysis, na),
            },
            { labelKey: "research.peerReview", value: asText(agent.peerReview, na) },
            { labelKey: "research.crossVerify", value: asText(agent.crossVerification, na) },
            {
              labelKey: "research.support",
              value: listAsText(agent.supportEvidence, na),
            },
            {
              labelKey: "research.dissent",
              value: listAsText(agent.dissentEvidence, na),
            },
            { labelKey: "research.dataValidation", value: asText(agent.dataValidation, na) },
            { labelKey: "research.rounds", value: asText(agent.debateRounds, na) },
            { labelKey: "research.votes", value: asText(agent.vote, na) },
            { labelKey: "research.conclusion", value: asText(agent.finalConclusion, na) },
            {
              labelKey: "research.tokens",
              value: `${asText(agent.inputTokens, na)} / ${asText(agent.outputTokens, na)}`,
            },
            { labelKey: "research.cost", value: asText(agent.apiCost, na) },
            { labelKey: "research.latency", value: asText(agent.latencyMs, na) },
          ];
          return (
            <article key={agent.agentId} className="rounded-lg border bg-card p-4">
              <header className="flex flex-wrap items-baseline justify-between gap-2 border-b pb-3">
                <p className="font-mono text-sm font-semibold">{agent.agentId}</p>
                <p className="text-xs text-muted-foreground">
                  {agent.modelId} · {agent.role}
                </p>
              </header>
              <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                {rows.map((row) => (
                  <div key={row.labelKey} className="min-w-0">
                    <dt className="text-[11px] uppercase tracking-wider text-muted-foreground">
                      {t(row.labelKey)}
                    </dt>
                    <dd className="mt-1 break-words text-xs text-foreground">{row.value}</dd>
                  </div>
                ))}
              </dl>
            </article>
          );
        })}
      </div>
    </section>
  );
}
