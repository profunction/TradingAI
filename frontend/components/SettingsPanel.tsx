"use client";

// Settings：外观/语言切换器是真实可用的（写入 localStorage）；
// 安全区只展示约束说明，不提供任何「解锁 Live / 填密钥」的假控件，也不读取密钥。

import { LanguageSwitcher } from "./LanguageSwitcher";
import { ThemeSwitcher } from "./ThemeSwitcher";
import { useI18n } from "@/lib/i18n";

export function SettingsPanel() {
  const { t } = useI18n();
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="space-y-3 rounded-lg border bg-card/40 p-5">
        <h2 className="text-sm font-medium">{t("settings.appearance")}</h2>
        <p className="text-xs text-muted-foreground">{t("settings.themeHint")}</p>
        <ThemeSwitcher />
      </section>

      <section className="space-y-3 rounded-lg border bg-card/40 p-5">
        <h2 className="text-sm font-medium">{t("settings.language")}</h2>
        <p className="text-xs text-muted-foreground">{t("settings.languageHint")}</p>
        <LanguageSwitcher />
      </section>

      <section className="space-y-3 rounded-lg border bg-card/40 p-5 lg:col-span-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium">{t("settings.security")}</h2>
          <span className="rounded border border-red-500/40 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-widest text-red-600 dark:text-red-400">
            {t("common.locked")}
          </span>
        </div>
        <ul className="space-y-2 text-sm text-muted-foreground">
          <li>{t("settings.liveLocked")}</li>
          <li className="font-medium text-foreground">{t("settings.keyTitle")}</li>
          <li>{t("settings.keyBody")}</li>
        </ul>
      </section>
    </div>
  );
}
