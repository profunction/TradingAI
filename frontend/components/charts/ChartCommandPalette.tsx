"use client";

// 终端命令面板（⌘K / Ctrl+K）—— cmdk（MIT）驱动。
//
// 这里只是把 cmdk 的 <Command> 套进一个 fixed 定位的浮层，不引入第二套模态实现：
// cmdk 已经处理模糊搜索、↑↓ 轮转、Enter 执行、分组高亮，浮层的焦点与 Esc 由本组件
// 用原生事件兜住。所有可执行项都来自终端真实状态，没有装饰性假命令。

import { useEffect, useMemo, useRef } from "react";

import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandShortcut,
} from "@/components/ui/command";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export interface PaletteAction {
  id: string;
  label: string;
  group: string;
  /** 右侧灰色提示，例如周期值或当前状态。 */
  hint?: string;
  /** 该项是否已启用（指标 / 工具用勾选语义）。 */
  active?: boolean;
  disabled?: boolean;
  run: () => void;
}

export interface ChartCommandPaletteProps {
  open: boolean;
  onClose: () => void;
  actions: PaletteAction[];
}

export function ChartCommandPalette({ open, onClose, actions }: ChartCommandPaletteProps) {
  const { t } = useI18n();
  const inputRef = useRef<HTMLInputElement | null>(null);

  // 分组顺序按 actions 中首次出现的顺序固定，避免每帧重排造成条目跳动。
  const groups = useMemo(() => {
    const order: string[] = [];
    const bucket = new Map<string, PaletteAction[]>();
    for (const action of actions) {
      if (!bucket.has(action.group)) {
        bucket.set(action.group, []);
        order.push(action.group);
      }
      bucket.get(action.group)!.push(action);
    }
    return order.map((name) => ({ name, items: bucket.get(name)! }));
  }, [actions]);

  useEffect(() => {
    if (!open) return;
    // 打开后把焦点交给搜索框，cmdk 会接管后续方向键。
    const timer = window.setTimeout(() => inputRef.current?.focus(), 0);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-[10vh]">
      <button
        type="button"
        aria-label={t("chart.paletteClose")}
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-black/50"
      />
      <div className="relative w-[min(38rem,100%)] overflow-hidden rounded-lg border bg-card shadow-2xl">
        <Command label={t("chart.paletteTitle")}>
          <CommandInput ref={inputRef} placeholder={t("chart.palettePlaceholder")} />
          <CommandList>
            <CommandEmpty>{t("chart.paletteEmpty")}</CommandEmpty>
            {groups.map((group) => (
              <CommandGroup key={group.name} heading={group.name}>
                {group.items.map((action) => (
                  <CommandItem
                    key={action.id}
                    value={action.id}
                    disabled={action.disabled}
                    onSelect={() => {
                      action.run();
                      onClose();
                    }}
                  >
                    <span className={cn(action.active && "font-medium text-foreground")}>
                      {action.label}
                    </span>
                    {action.hint ? <CommandShortcut>{action.hint}</CommandShortcut> : null}
                  </CommandItem>
                ))}
              </CommandGroup>
            ))}
          </CommandList>
        </Command>
        <div className="flex items-center justify-between border-t px-3 py-1.5 text-[10px] text-muted-foreground">
          <span className="font-mono">↑↓ · ↵ · Esc</span>
          <span>{t("chart.paletteHint")}</span>
        </div>
      </div>
    </div>
  );
}
