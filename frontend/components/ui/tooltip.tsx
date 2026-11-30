"use client";

// 无障碍 tooltip —— 基于 Radix UI Tooltip（MIT）。
//
// 为什么引入：绘图工具按钮原本只有短标签（「斐波那契」），新用户无法知道它画的是
// 回撤位还是扩展位。原生 title 属性有 1s 延迟、不可键盘聚焦、样式无法统一。
// Radix 提供键盘聚焦 + aria-describedby + 碰撞检测，样式仍走本项目 CSS 变量，
// 不引入任何第二套视觉语言。

import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import * as React from "react";

import { cn } from "@/lib/utils";

const TooltipProvider = TooltipPrimitive.Provider;
const Tooltip = TooltipPrimitive.Root;
const TooltipTrigger = TooltipPrimitive.Trigger;

const TooltipContent = React.forwardRef<
  React.ElementRef<typeof TooltipPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof TooltipPrimitive.Content>
>(({ className, sideOffset = 6, ...props }, ref) => (
  <TooltipPrimitive.Portal>
    <TooltipPrimitive.Content
      ref={ref}
      sideOffset={sideOffset}
      className={cn(
        "z-50 max-w-[16rem] rounded-md border bg-card px-2.5 py-1.5 text-[11px] leading-snug text-card-foreground shadow-md",
        className,
      )}
      {...props}
    />
  </TooltipPrimitive.Portal>
));
TooltipContent.displayName = TooltipPrimitive.Content.displayName;

export { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger };
