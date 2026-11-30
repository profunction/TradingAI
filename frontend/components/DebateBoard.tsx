"use client";

// AI Debate and Voting：逐轮展示立场、证据、投票、反对意见与审批版本/方案摘要。
// 全部来自 props，空数组显示 NO DATA，绝不硬编码任何投票、5/5 结论或 approval_version。

import { EmptyState } from "./EmptyState";
import { useI18n } from "@/lib/i18n";
import type { DebateRecord } from "@/lib/types";

function asText(value: string | number | null | undefined, fallback: string): string {
  if (value === null || value === undefined || value === "") return fallback;
  return String(value);
}

export function DebateBoard({ records }: { records: DebateRecord[] }) {
  const { t } = useI18n();
  const na = t("common.na");

  if (records.length === 0) {
    return (
      <section className="space-y-3" aria-label={t("debate.records")}>
        <h2 className="text-sm font-medium">{t("debate.records")}</h2>
        <EmptyState variant="noData" note={t("debate.empty")} />
      </section>
    );
  }

  const columns: { key: string; field: keyof DebateRecord }[] = [
    { key: "debate.round", field: "round" },
    { key: "debate.agent", field: "agentId" },
    { key: "debate.position", field: "position" },
    { key: "debate.evidence", field: "evidence" },
    { key: "debate.vote", field: "vote" },
    { key: "debate.dissent", field: "dissent" },
    { key: "debate.approvalVersion", field: "approvalVersion" },
    { key: "debate.proposalHash", field: "proposalHash" },
  ];

  return (
    <section className="space-y-3" aria-label={t("debate.records")}>
      <h2 className="text-sm font-medium">
        {t("debate.records")} ({records.length})
      </h2>
      <div className="overflow-x-auto rounded-lg border bg-card">
        <table className="w-full min-w-[720px] border-collapse text-left text-xs">
          <thead className="bg-muted/50 text-[11px] uppercase tracking-wider text-muted-foreground">
            <tr>
              {columns.map((column) => (
                <th key={column.field} className="whitespace-nowrap px-3 py-2 font-medium">
                  {t(column.key)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {records.map((record, index) => (
              <tr key={`${record.round}-${record.agentId}-${index}`} className="border-t">
                {columns.map((column) => (
                  <td key={column.field} className="max-w-[220px] break-words px-3 py-2 align-top">
                    {asText(record[column.field], na)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
