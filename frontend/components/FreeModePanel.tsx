"use client";

// Free Mode（免费模式）运行面板：装配状态 + 六阶段研究会话实时轮询。
// 只显示后端真实返回的数据；启动/轮询失败如实显示，绝不硬编码 AI 结论或投票。
// Hybrid Mode 保持锁定展示：需 5 个付费 API Key + 用户授权，当前未配置。

import { useCallback, useEffect, useRef, useState } from "react";
import { EmptyState } from "./EmptyState";
import { useI18n } from "@/lib/i18n";

type AgentInfo = {
  agent_id: string;
  model_id: string;
  role: string;
};

type AssemblyPayload = {
  mode: string;
  assembled: AgentInfo[];
  distinct_families: number;
  cost: string;
  sequential_loading: boolean;
};

type RecordRow = {
  agent_id: string;
  model_id: string;
  stage: string;
  input_tokens: number;
  output_tokens: number;
  summary: string;
};

type VoteRow = {
  agent_id: string;
  decision: string;
  approval_version: number;
  proposal_hash: string;
  rationale: string;
};

type StatusPayload = {
  session_id: string;
  status: string;
  data_mode: string;
  current_stage: string;
  stages_done: string[];
  rounds: number;
  max_rounds: number;
  records: RecordRow[];
  votes: VoteRow[];
  result: { status: string; reasons: string[] } | null;
  error: string | null;
  disclaimer: string;
};

const STAGE_ORDER = [
  "data_gate",
  "independent_analysis",
  "peer_review",
  "cross_verification",
  "debate",
  "revision",
  "final_vote",
] as const;

const TERMINAL = new Set(["COMPLETED", "FAILED", "BLOCKED", "WAIT"]);

export function FreeModePanel() {
  const { t } = useI18n();
  const [assembly, setAssembly] = useState<AssemblyPayload | null>(null);
  const [assemblyError, setAssemblyError] = useState<string | null>(null);
  const [status, setStatus] = useState<StatusPayload | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const sessionIdRef = useRef<string | null>(null);

  const loadAssembly = useCallback(async () => {
    try {
      const res = await fetch("/api/research/free/agents", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setAssembly((await res.json()) as AssemblyPayload);
      setAssemblyError(null);
    } catch (err) {
      setAssemblyError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void loadAssembly();
  }, [loadAssembly]);

  const poll = useCallback(async (sessionId: string) => {
    try {
      const res = await fetch(`/api/research/free/status/${sessionId}`, {
        cache: "no-store",
      });
      if (res.ok) setStatus((await res.json()) as StatusPayload);
    } catch {
      // 单次轮询失败忽略，下一轮重试；连续失败由 status.error 如实呈现。
    }
  }, []);

  useEffect(() => {
    const sessionId = sessionIdRef.current;
    if (!sessionId || !status || TERMINAL.has(status.status)) return;
    const timer = setTimeout(() => {
      void poll(sessionId);
    }, 4000);
    return () => clearTimeout(timer);
  }, [status, poll]);

  async function startSession() {
    setStartError(null);
    try {
      const res = await fetch("/api/research/free/run", { method: "POST" });
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: { message?: string } } | null;
        throw new Error(body?.detail?.message ?? `HTTP ${res.status}`);
      }
      const data = (await res.json()) as { session_id: string };
      sessionIdRef.current = data.session_id;
      setStatus(null);
      await poll(data.session_id);
    } catch (err) {
      setStartError(err instanceof Error ? err.message : String(err));
    }
  }

  const running = status !== null && !TERMINAL.has(status.status);

  return (
    <section className="space-y-4" aria-label={t("research.free.modeTitle")}>
      <h2 className="text-sm font-medium">{t("research.free.modeTitle")}</h2>

      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-full border border-emerald-500/40 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-600 dark:text-emerald-400">
          {t("research.free.free")}
        </span>
        <span className="rounded-full border bg-muted px-3 py-1 text-xs text-muted-foreground">
          🔒 {t("research.free.hybrid")} · {t("research.free.hybridNote")}
        </span>
      </div>

      <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-700 dark:text-amber-400">
        {t("research.free.dataMode")}: {t("research.free.testSynthetic")}
      </div>

      {assemblyError ? (
        <EmptyState variant="unverified" note={`${t("research.free.loadFailed")} (${assemblyError})`} />
      ) : assembly ? (
        <article className="rounded-lg border bg-card p-4">
          <header className="flex flex-wrap items-baseline justify-between gap-2 border-b pb-3">
            <p className="text-sm font-semibold">{t("research.free.assembly")}</p>
            <p className="text-xs text-muted-foreground">
              {assembly.distinct_families} {t("research.free.families")} ·{" "}
              {t("research.free.sequential")} · {t("research.free.cost")}: {assembly.cost}
            </p>
          </header>
          <table className="mt-3 w-full text-xs">
            <thead>
              <tr className="text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                <th className="py-1.5 pr-4">{t("research.free.agent")}</th>
                <th className="py-1.5 pr-4">{t("research.free.model")}</th>
                <th className="py-1.5">Role</th>
              </tr>
            </thead>
            <tbody>
              {assembly.assembled.map((agent) => (
                <tr key={agent.agent_id} className="border-t">
                  <td className="py-1.5 pr-4 font-mono">{agent.agent_id}</td>
                  <td className="py-1.5 pr-4 font-mono">{agent.model_id}</td>
                  <td className="py-1.5 text-muted-foreground">{agent.role}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </article>
      ) : null}

      <div className="space-y-2">
        <button
          type="button"
          onClick={() => void startSession()}
          disabled={running}
          className="rounded-md border bg-primary px-4 py-2 text-xs font-medium text-primary-foreground disabled:opacity-50"
        >
          {running ? t("research.free.running") : t("research.free.start")}
        </button>
        {startError ? (
          <p className="text-xs text-destructive">
            {t("research.free.startFailed")}: {startError}
          </p>
        ) : null}
      </div>

      {status ? (
        <article className="space-y-4 rounded-lg border bg-card p-4">
          <header className="flex flex-wrap items-baseline justify-between gap-2 border-b pb-3">
            <p className="font-mono text-sm font-semibold">{status.session_id}</p>
            <p className="text-xs text-muted-foreground">
              {t("research.free.session")} · {status.data_mode} ·{" "}
              {t("research.free.rounds")}: {status.rounds}/{status.max_rounds}
            </p>
          </header>

          <ol className="flex flex-wrap gap-2 text-xs">
            {STAGE_ORDER.map((stage) => {
              const done = status.stages_done.includes(stage);
              const active = !TERMINAL.has(status.status) && status.current_stage === stage;
              return (
                <li
                  key={stage}
                  className={`rounded-full border px-2.5 py-1 font-mono ${
                    done
                      ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                      : active
                        ? "border-primary bg-primary/10 text-primary"
                        : "text-muted-foreground"
                  }`}
                >
                  {done ? "✓ " : active ? "▶ " : "· "}
                  {stage}
                </li>
              );
            })}
          </ol>

          {status.error ? (
            <p className="text-xs text-destructive">{status.error}</p>
          ) : null}

          {status.records.length > 0 ? (
            <div className="space-y-2">
              <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                {t("research.free.records")} ({status.records.length})
              </p>
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                    <th className="py-1 pr-3">{t("research.free.agent")}</th>
                    <th className="py-1 pr-3">{t("research.free.model")}</th>
                    <th className="py-1 pr-3">Stage</th>
                    <th className="py-1 pr-3">{t("research.free.tokensInOut")}</th>
                    <th className="py-1">{t("research.free.summary")}</th>
                  </tr>
                </thead>
                <tbody>
                  {status.records.map((record, index) => (
                    <tr key={`${record.agent_id}-${record.stage}-${index}`} className="border-t align-top">
                      <td className="py-1.5 pr-3 font-mono">{record.agent_id}</td>
                      <td className="py-1.5 pr-3 font-mono text-muted-foreground">{record.model_id}</td>
                      <td className="py-1.5 pr-3 font-mono">{record.stage}</td>
                      <td className="py-1.5 pr-3 whitespace-nowrap">
                        {record.input_tokens} / {record.output_tokens}
                      </td>
                      <td className="py-1.5 text-muted-foreground">
                        {record.summary.slice(0, 120)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {status.votes.length > 0 ? (
            <div className="space-y-2">
              <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                {t("research.free.decision")}
              </p>
              <div className="flex flex-wrap gap-2 text-xs">
                {status.votes.map((vote) => (
                  <span
                    key={vote.agent_id}
                    className="rounded-full border px-2.5 py-1 font-mono"
                  >
                    {vote.agent_id}: {vote.decision} · v{vote.approval_version} ·{" "}
                    {vote.proposal_hash.slice(0, 14)}
                  </span>
                ))}
              </div>
            </div>
          ) : null}

          {status.result ? (
            <div className="rounded-md border p-3 text-xs">
              <p className="font-medium">
                {t("research.free.finalResult")}:{" "}
                <span className="font-mono">{status.result.status}</span>
              </p>
              {status.result.reasons.length > 0 ? (
                <p className="mt-1 text-muted-foreground">
                  {status.result.reasons.join(" · ")}
                </p>
              ) : null}
              <p className="mt-2 text-muted-foreground">{status.disclaimer}</p>
            </div>
          ) : null}
        </article>
      ) : null}
    </section>
  );
}
