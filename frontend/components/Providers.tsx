"use client";

// 根布局的客户端包装：主题 + 语言 + 终端外壳。

import { I18nProvider } from "@/lib/i18n";
import { ThemeProvider } from "@/lib/theme";
import { Shell } from "./Shell";
import { Toaster } from "./ui/toaster";

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider>
      <I18nProvider>
        <Shell>{children}</Shell>
        <Toaster />
      </I18nProvider>
    </ThemeProvider>
  );
}
