"use client";

// Free Mode（免费模式）运行面板：装配状态 + 六阶段研究会话实时轮询。
//
// 全部视图都由开源项目驱动，本文件只做「取数 + 组装」：
//   · 阶段流程   → React Flow (@xyflow/react, MIT)      components/research/StageFlow.tsx
//   · 阶段耗时   → Recharts (MIT)                        components/research/StageMetricsChart.tsx
//   · 两张数据表 → TanStack Table v8 (MIT)               components/ui/data-table.tsx
//   · 记录全文   → Radix Dialog + react-markdown (MIT)   components/ui/dialog.tsx
//   · 会话完成提醒 → Sonner (MIT)
//
// 只显示后端真实返回的数据；启动/轮询失败如实显示，绝不硬编码 AI 结论或投票。
// Hybrid Mode 保持锁定展示：需 5 个付费 API Key + 用户授权，当前未配置。

import type { ColumnDef } from "@tanstack/react-table";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { toast } from "sonner";

import { DataTable } from "@/components/ui/data-table";
import { Dialog, DialogBody, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { EmptyState } from "./EmptyState";
import { useI18n } from "@/lib/i18n";

// React Flow（~100 kB）与 Recharts（~100 kB）只在会话展开后才需要，静态引入会把
// /research 首屏顶到 372 kB。改成 ssr:false 的按需加载：骨架先占位，图到即替换。
// 二者都依赖真实 DOM 尺寸，本来也无法在 SSR 阶段出图。
const StageFlow = dynamic(
  () => import("@/components/research/StageFlow").then((mod) => mod.StageFlow),
  {
    ssr: false,
    loading: () => <div className="h-[250px] rounded-lg border bg-card/40" />,
  },
);

const StageMetricsChart = dynamic(
  () => import("@/components/research/StageMetricsChart").then((mod) => mod.StageMetricsChart),
  {
    ssr: false,
    loading: () => <div className="h-[220px] rounded-lg border bg-card/40" />,
  },
);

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
  api_calls?: number;
  actual_cost_sgd?: number;
  started_at?: string | null;
  finished_at?: string | null;
  dissent_count?: number;
  summary: string;
};

type VoteRow = {
  agent_id: string;
  decision: string;
  approval_version: number;
  proposal_hash: string;
  rationale: string;
};

type SessionSummary = {
  session_id: string;
  status: string;
  stage_label: string;
  records: number;
  votes: number;
  started_at: string;
  verdict: string | null;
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

const TERMINAL = new Set(["COMPLETED", "FAILED", "BLOCKED", "WAIT"]);

/** summary 常是模型直接吐出的 JSON，按纯文本渲染会糊成一团；包进 ```json 让 markdown 好好排。 */
function asMarkdown(text: string): string {
  const trimmed = text.trim();
  if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
    return `\`\`\`json\n${trimmed}\n\`\`\``;
  }
  return trimmed;
}

function durationSeconds(row: RecordRow): number | null {
  if (!row.started_at || !row.finished_at) return null;
  return Math.round(
    (new Date(row.finished_at).getTime() - new Date(row.started_at).getTime()) / 1000,
  );
}

export function FreeModePanel() {
  const { t } = useI18n();
  const [assembly, setAssembly] = useState<AssemblyPayload | null>(null);
  const [assemblyError, setAssemblyError] = useState<string | null>(null);
  const [status, setStatus] = useState<StatusPayload | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [detail, setDetail] = useState<RecordRow | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const sessionIdRef = useRef<string | null>(null);
  const notifiedRef = useRef<string | null>(null);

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

  // 挂载时拉一次历史会话并自动展开最近一条：刷新页面不该让刚跑完的记录消失。
  // 会话由后端从 var/sessions/*.json 回放，不是前端编造。
  const loadSessions = useCallback(async () => {
    try {
      const res = await fetch("/api/research/free/sessions", { cache: "no-store" });
      if (!res.ok) return;
      const data = (await res.json()) as { sessions: SessionSummary[] };
      setSessions(data.sessions);
      if (!sessionIdRef.current && data.sessions.length > 0) {
        const latest = data.sessions[0];
        sessionIdRef.current = latest.session_id;
        notifiedRef.current = latest.session_id;
        await poll(latest.session_id);
      }
    } catch {
      // 历史会话不可用不影响启动新会话
    }
  }, [poll]);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  // 会话进入终态时给一次桌面通知（Sonner），同一会话只提醒一次。
  useEffect(() => {
    if (!status || !TERMINAL.has(status.status)) return;
    if (notifiedRef.current === status.session_id) return;
    notifiedRef.current = status.session_id;
    const verdict = status.result?.status ?? status.status;
    if (status.status === "COMPLETED") {
      toast.success(`${status.session_id} · ${verdict}`, {
        description: `${status.records.length} ${t("research.free.records")} · ${status.votes.length} ${t("research.free.decision")}`,
      });
    } else {
      toast.error(`${status.session_id} · ${status.status}`, {
        description: status.error ?? t("research.free.finalResult"),
      });
    }
  }, [status, t]);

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
      notifiedRef.current = null;
      setStatus(null);
      toast.info(data.session_id, { description: t("research.free.running") });
      await poll(data.session_id);
    } catch (err) {
      setStartError(err instanceof Error ? err.message : String(err));
    }
  }

  const running = status !== null && !TERMINAL.has(status.status);

  const agentColumns = useMemo<ColumnDef<AgentInfo, unknown>[]>(
    () => [
      {
        accessorKey: "agent_id",
        header: t("research.free.agent"),
        cell: (ctx) => <span className="font-mono">{ctx.row.original.agent_id}</span>,
      },
      {
        accessorKey: "model_id",
        header: t("research.free.model"),
        cell: (ctx) => (
          <span className="font-mono text-muted-foreground">{ctx.row.original.model_id}</span>
        ),
      },
      {
        accessorKey: "role",
        header: "Role",
        enableSorting: false,
        cell: (ctx) => <span className="text-muted-foreground">{ctx.row.original.role}</span>,
      },
    ],
    [t],
  );

  const recordColumns = useMemo<ColumnDef<RecordRow, unknown>[]>(
    () => [
      {
        accessorKey: "agent_id",
        header: t("research.free.agent"),
        cell: (ctx) => <span className="whitespace-nowrap font-mono">{ctx.row.original.agent_id}</span>,
      },
      {
        id: "stage",
        header: "Stage",
        accessorFn: (row) => t(`research.flow.${row.stage}`),
        cell: (ctx) => (
          <span className="whitespace-nowrap">{t(`research.flow.${ctx.row.original.stage}`)}</span>
        ),
      },
      {
        id: "seconds",
        header: t("research.metrics.seconds"),
        accessorFn: (row) => durationSeconds(row) ?? -1,
        cell: (ctx) => {
          const secs = durationSeconds(ctx.row.original);
          return (
            <span className="whitespace-nowrap font-mono text-muted-foreground">
              {secs === null ? "—" : `${secs}s`}
            </span>
          );
        },
      },
      {
        id: "tokens",
        header: t("research.free.tokensInOut"),
        accessorFn: (row) => row.output_tokens,
        cell: (ctx) => (
          <span className="whitespace-nowrap font-mono text-muted-foreground">
            {ctx.row.original.input_tokens} / {ctx.row.original.output_tokens}
          </span>
        ),
      },
      {
        id: "summary",
        header: t("research.free.summary"),
        enableSorting: false,
        cell: (ctx) => (
          <button
            type="button"
            onClick={() => setDetail(ctx.row.original)}
            className="line-clamp-2 max-w-[26rem] text-left text-muted-foreground transition-colors hover:text-foreground"
            title={t("research.record.open")}
          >
            {ctx.row.original.summary.slice(0, 160) || "—"}
          </button>
        ),
      },
    ],
    [t],
  );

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
        <article className="space-y-2 rounded-lg border bg-card p-4">
          <header className="flex flex-wrap items-baseline justify-between gap-2 border-b pb-2">
            <p className="text-sm font-semibold">{t("research.free.assembly")}</p>
            <p className="text-xs text-muted-foreground">
              {assembly.distinct_families} {t("research.free.families")} ·{" "}
              {t("research.free.sequential")} · {t("research.free.cost")}: {assembly.cost}
            </p>
          </header>
          <DataTable columns={agentColumns} data={assembly.assembled} rowKey={(row) => row.agent_id} />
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
          <header className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
            <p className="font-mono text-sm font-semibold">{status.session_id}</p>
            <div className="flex flex-wrap items-center gap-2">
              {sessions.length > 0 ? (
                <Select
                  value={status.session_id}
                  onValueChange={(id) => {
                    sessionIdRef.current = id;
                    notifiedRef.current = id;
                    void poll(id);
                  }}
                >
                  <SelectTrigger aria-label={t("research.sessions.title")} className="w-[15rem]">
                    <SelectValue>{status.session_id}</SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    {sessions.map((item) => (
                      <SelectItem key={item.session_id} value={item.session_id}>
                        {item.session_id} · {item.status} · {item.records}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              ) : null}
              <p className="text-xs text-muted-foreground">
                {status.data_mode} · {t("research.free.rounds")}: {status.rounds}/{status.max_rounds}
              </p>
            </div>
          </header>

          {/* 六阶段流程：React Flow 画布，边随进度点亮。 */}
          <StageFlow
            stagesDone={status.stages_done}
            currentStage={status.current_stage}
            isRunning={!TERMINAL.has(status.status)}
            records={status.records}
          />

          {/* 阶段耗时 / token 分布：Recharts 双轴图。 */}
          <StageMetricsChart records={status.records} />

          {status.error ? <p className="text-xs text-destructive">{status.error}</p> : null}

          {status.records.length > 0 ? (
            <div className="space-y-2">
              <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                {t("research.free.records")} ({status.records.length})
              </p>
              <DataTable
                columns={recordColumns}
                data={status.records}
                searchPlaceholder={t("research.record.search")}
                maxHeight={420}
                initialSorting={[{ id: "seconds", desc: true }]}
                rowKey={(row, index) => `${row.agent_id}-${row.stage}-${index}`}
              />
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

      <Dialog open={detail !== null} onOpenChange={(open) => (open ? null : setDetail(null))}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("research.record.title")}</DialogTitle>
            <p className="font-mono text-[11px] text-muted-foreground">
              {detail?.agent_id} · {detail?.model_id} ·{" "}
              {detail ? t(`research.flow.${detail.stage}`) : ""} ·{" "}
              {detail ? `${detail.output_tokens} tok` : ""}
            </p>
          </DialogHeader>
          <DialogBody>
            <div className="text-xs leading-relaxed text-foreground [&_code]:rounded [&_code]:bg-muted [&_code]:px-1 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[11px] [&_h1]:mb-1 [&_h1]:text-sm [&_h2]:mb-1 [&_h2]:text-sm [&_h3]:mb-1 [&_h3]:text-xs [&_h3]:font-semibold [&_li]:my-0.5 [&_ol]:my-1.5 [&_ol]:list-decimal [&_ol]:pl-5 [&_p]:my-1.5 [&_pre]:my-2 [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-muted [&_pre]:p-2 [&_strong]:font-semibold [&_table]:my-2 [&_td]:border [&_td]:px-1.5 [&_td]:py-0.5 [&_th]:border [&_th]:px-1.5 [&_th]:py-0.5 [&_ul]:my-1.5 [&_ul]:list-disc [&_ul]:pl-5">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {asMarkdown(detail?.summary ?? "")}
              </ReactMarkdown>
            </div>
          </DialogBody>
        </DialogContent>
      </Dialog>
    </section>
  );
}
