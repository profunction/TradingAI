"use client";

// 全局通知 —— Sonner（MIT）。
//
// 会话跑完时不该要求用户盯着页面等：Sonner 提供可堆叠的 toast、关闭按钮与自动消失，
// 样式跟随本项目主题（深/浅色），不用另写一套 alert 组件。

import { Toaster as SonnerToaster } from "sonner";

import { useTheme } from "@/lib/theme";

export function Toaster() {
  const { theme } = useTheme();
  return (
    <SonnerToaster
      theme={theme === "dark" ? "dark" : "light"}
      position="bottom-right"
      closeButton
      richColors
      duration={6000}
    />
  );
}
