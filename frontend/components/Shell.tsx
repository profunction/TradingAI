"use client";

// 统一终端外壳：侧边栏 + 顶栏 + 主内容 + 免责声明。

import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";
import { useI18n } from "@/lib/i18n";

export function Shell({ children }: { children: React.ReactNode }) {
  const { t } = useI18n();
  return (
    <div className="flex min-h-screen bg-background text-foreground">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main className="flex-1 overflow-y-auto px-6 py-8 lg:px-10">{children}</main>
        <footer className="border-t px-6 py-3 text-xs leading-relaxed text-muted-foreground lg:px-10">
          {t("common.disclaimer")}
        </footer>
      </div>
    </div>
  );
}
