"use client";

// 统一空态：未接真实数据源时只允许显示 UNVERIFIED / NO DATA / EMPTY。

import { useI18n } from "@/lib/i18n";

export type EmptyVariant = "unverified" | "noData" | "empty";

const BADGE_KEYS = {
  unverified: "common.unverified",
  noData: "common.noData",
  empty: "common.empty",
} as const;

export function EmptyState({
  variant = "unverified",
  note,
}: {
  variant?: EmptyVariant;
  note?: string;
}) {
  const { t } = useI18n();
  return (
    <div className="flex min-h-[160px] flex-col items-center justify-center gap-3 rounded-lg border border-dashed bg-card/40 p-8 text-center">
      <span className="rounded border border-amber-500/40 px-2 py-1 font-mono text-xs font-semibold uppercase tracking-widest text-amber-600 dark:text-amber-400">
        {t(BADGE_KEYS[variant])}
      </span>
      <p className="max-w-2xl text-sm text-muted-foreground">
        {note ?? t("common.dataStatusBody")}
      </p>
    </div>
  );
}
