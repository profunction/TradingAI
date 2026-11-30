"use client";

import { useI18n } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";

export function ThemeSwitcher() {
  const { theme, toggleTheme } = useTheme();
  const { t } = useI18n();
  const label = theme === "dark" ? t("common.dark") : t("common.light");
  return (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label={`${t("common.theme")}: ${label}`}
      className="rounded border px-2 py-1 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground"
    >
      {label}
    </button>
  );
}
