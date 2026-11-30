"use client";

// 15 个页面共用的骨架：标题、数据状态空态、规划能力清单，再插入页内专属内容。

import { EmptyState } from "./EmptyState";
import { useI18n } from "@/lib/i18n";
import { PAGE_FEATURES } from "@/lib/nav";

export function PageShell({
  slug,
  children,
}: {
  slug: string;
  children?: React.ReactNode;
}) {
  const { t } = useI18n();
  const features = PAGE_FEATURES[slug] ?? [];

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="space-y-2 border-b pb-5">
        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
          {t("app.phase")}
        </p>
        <h1 className="text-2xl font-semibold tracking-tight">{t(`page.${slug}.title`)}</h1>
        <p className="text-sm text-muted-foreground">{t(`page.${slug}.desc`)}</p>
      </header>

      <section aria-label={t("common.dataStatus")} className="space-y-2">
        <h2 className="text-sm font-medium">{t("common.dataStatus")}</h2>
        <EmptyState variant="unverified" />
      </section>

      {features.length > 0 && (
        <section aria-label={t("common.planned")} className="space-y-3">
          <h2 className="text-sm font-medium">{t("common.planned")}</h2>
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {features.map((key) => (
              <li key={key} className="rounded-lg border bg-card p-4 text-sm text-muted-foreground">
                <p>{t(key)}</p>
                <p className="mt-2 inline-flex rounded bg-muted px-2 py-0.5 text-[10px] uppercase tracking-wider">
                  {t("common.pending")}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {children}
    </div>
  );
}
