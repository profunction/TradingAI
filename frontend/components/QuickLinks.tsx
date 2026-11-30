"use client";

// 总览页的 15 页面快捷入口。数据来自静态路由表（真实存在），不是虚构行情。

import Link from "next/link";
import { NAV_ITEMS } from "@/lib/nav";
import { useI18n } from "@/lib/i18n";

export function QuickLinks() {
  const { t } = useI18n();
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-medium">{t("page.overview.links")}</h2>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {NAV_ITEMS.map((item) => (
          <Link
            key={item.slug}
            href={item.href}
            className="flex items-center justify-between gap-3 rounded-lg border bg-card/40 px-4 py-3 text-sm transition-colors hover:bg-accent hover:text-accent-foreground"
          >
            <span className="truncate">{t(item.labelKey)}</span>
            <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
              {item.href}
            </span>
          </Link>
        ))}
      </div>
    </section>
  );
}
