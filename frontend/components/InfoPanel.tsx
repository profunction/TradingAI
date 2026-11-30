"use client";

// 通用「能力说明 + 状态徽标」面板，供多个页面复用。
// 只展示路线图文案与 UNVERIFIED / LOCKED 状态，不渲染任何行情、收益或 PnL 数值。

import { useI18n } from "@/lib/i18n";

export function InfoPanel({
  titleKey,
  itemKeys,
  noteKey = "common.pending",
  locked = false,
}: {
  titleKey: string;
  itemKeys: string[];
  noteKey?: string;
  locked?: boolean;
}) {
  const { t } = useI18n();
  return (
    <section className="space-y-3 rounded-lg border bg-card/40 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-medium">{t(titleKey)}</h2>
        {locked ? (
          <span className="rounded border border-red-500/40 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-widest text-red-600 dark:text-red-400">
            {t("common.locked")}
          </span>
        ) : (
          <span className="rounded border border-amber-500/40 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-widest text-amber-600 dark:text-amber-400">
            {t("common.unverified")}
          </span>
        )}
      </div>
      <ul className="grid gap-2 sm:grid-cols-2">
        {itemKeys.map((key) => (
          <li key={key} className="flex items-start gap-2 text-sm text-muted-foreground">
            <span
              aria-hidden="true"
              className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-muted-foreground/60"
            />
            <span>{t(key)}</span>
          </li>
        ))}
      </ul>
      <p className="border-t pt-3 text-xs text-muted-foreground">{t(noteKey)}</p>
    </section>
  );
}
