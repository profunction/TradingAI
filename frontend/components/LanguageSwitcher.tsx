"use client";

import { LOCALES, useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const LABEL_KEYS = {
  en: "common.en",
  zh: "common.zh",
  ms: "common.ms",
} as const;

export function LanguageSwitcher() {
  const { locale, setLocale, t } = useI18n();
  return (
    <div className="flex items-center gap-1" role="group" aria-label={t("common.language")}>
      {LOCALES.map((code) => (
        <button
          key={code}
          type="button"
          onClick={() => setLocale(code)}
          aria-pressed={locale === code}
          className={cn(
            "rounded border px-2 py-1 text-xs transition-colors",
            locale === code
              ? "border-primary bg-primary text-primary-foreground"
              : "border-border text-muted-foreground hover:bg-accent",
          )}
        >
          {t(LABEL_KEYS[code])}
        </button>
      ))}
    </div>
  );
}
