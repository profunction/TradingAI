"use client";

import { LanguageSwitcher } from "./LanguageSwitcher";
import { ThemeSwitcher } from "./ThemeSwitcher";
import { useI18n } from "@/lib/i18n";

export function Topbar() {
  const { t } = useI18n();
  return (
    <header className="flex flex-wrap items-center justify-between gap-3 border-b px-6 py-3 lg:px-10">
      <div className="min-w-0">
        <p className="truncate text-sm font-semibold">{t("app.name")}</p>
        <p className="truncate text-xs text-muted-foreground">{t("app.tagline")}</p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <span className="rounded border border-amber-500/40 px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-amber-600 dark:text-amber-400">
          {t("common.unverified")}
        </span>
        <span className="hidden text-[10px] uppercase tracking-wider text-muted-foreground sm:inline">
          {t("app.phase")}
        </span>
        <ThemeSwitcher />
        <LanguageSwitcher />
      </div>
    </header>
  );
}
