"use client";

// 15 个页面的侧边导航；编号标识避免引入额外图标依赖风险。

import Link from "next/link";
import { usePathname } from "next/navigation";

import { NAV_ITEMS } from "@/lib/nav";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export function Sidebar() {
  const pathname = usePathname();
  const { t } = useI18n();

  return (
    <aside className="hidden w-64 shrink-0 flex-col border-r bg-card/40 md:flex">
      <div className="border-b px-5 py-5">
        <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
          {t("app.navTitle")}
        </p>
        <p className="mt-1 text-sm font-semibold leading-snug">{t("app.name")}</p>
        <p className="mt-2 inline-flex rounded border px-2 py-0.5 text-[10px] font-medium tracking-wide text-muted-foreground">
          {t("app.phase")}
        </p>
      </div>

      <nav aria-label={t("app.navTitle")} className="flex-1 overflow-y-auto px-3 py-4">
        <ul className="space-y-0.5">
          {NAV_ITEMS.map((item, index) => {
            const active = pathname === item.href;
            return (
              <li key={item.slug}>
                <Link
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
                    active
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:bg-accent hover:text-accent-foreground",
                  )}
                >
                  <span className="w-6 shrink-0 font-mono text-[10px] tabular-nums opacity-70">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <span className="truncate">{t(item.labelKey)}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="border-t px-5 py-4 text-[10px] uppercase tracking-wider text-muted-foreground">
        {t("common.unverified")}
      </div>
    </aside>
  );
}
