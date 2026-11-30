import type { Metadata } from "next";
import "./globals.css";

import { Providers } from "@/components/Providers";
import { THEME_INIT_SCRIPT } from "@/lib/theme-init";

export const metadata: Metadata = {
  title: "Nightbrew AI Trading Terminal",
  description:
    "Professional AI trading terminal — Phase 1 skeleton. No verified market data is displayed and no fabricated figures are used.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    // suppressHydrationWarning：THEME_INIT_SCRIPT 会在 hydration 前写入 html.dark class。
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="min-h-screen bg-background text-foreground antialiased">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
