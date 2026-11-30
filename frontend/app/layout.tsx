import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Nightbrew AI Trading Terminal",
  description: "Phase 1 骨架：Overview Dashboard 占位页，尚无真实行情数据。",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN" suppressHydrationWarning>
      <body className="min-h-screen bg-background text-foreground antialiased">{children}</body>
    </html>
  );
}
