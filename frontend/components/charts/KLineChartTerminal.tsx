"use client";

// 专业 K 线终端 —— 基于 KLineChart 10（Apache-2.0，零依赖，4.3k★）。
//
// 选型依据（docs/OPEN_SOURCE_RESEARCH.md §1）：
//   KLineChart 原生提供绘图工具（趋势线 / 水平线 / 射线 / 线段 / 平行通道 / 斐波那契）
//   与 20+ 内置指标。lightweight-charts 只是 canvas 渲染库，无法表达任意两点斜线，
//   规范 §15 要求的 Drawing Tools / Fibonacci Retracement 在它上面做不到，只能拿价位线近似。
//
// 硬约束：
//   1. KLineChart 是纯浏览器库（模块顶层访问 window），必须动态 import 且只在 useEffect
//      内 init，否则 Next.js SSR 会抛 `window is not defined`。
//   2. 只渲染调用方传入的真实 K 线。candles 为空时不创建图表，只显示 NO DATA / UNVERIFIED，
//      绝不本地生成 K 线。
//   3. 指标由 KLineChart 基于已收盘 K 线计算，不在前端补未来数据。
//   4. 切换周期 / 指标 / 主题会重建图表实例，已绘制的图形随之重置（不同周期坐标本就不同）。

import { useEffect, useRef, useState } from "react";
import type { Chart as KLineChartInstance, KLineData, Period } from "klinecharts";

import { useI18n } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";
import type { Candle, ChartLevel, ChartMarker, ChartPattern, LevelKind } from "@/lib/types";

/** 主图可叠加指标：KLineChart 官方仅这 6 个支持 candle_pane。 */
const MAIN_INDICATORS = ["MA", "EMA", "BOLL", "SAR", "BBI", "SMA"] as const;
/** 独立副图指标：均只依赖 OHLCV（EMV / AVP 额外依赖 turnover，故不列入）。 */
const SUB_INDICATORS = ["VOL", "MACD", "RSI", "KDJ", "DMI", "CCI", "WR"] as const;

type MainIndicator = (typeof MAIN_INDICATORS)[number];
type SubIndicator = (typeof SUB_INDICATORS)[number];

/** 官方内置 overlay 共 16 种，这里取交易分析最常用的 8 种。 */
const DRAWING_TOOLS = [
  { name: "horizontalStraightLine", labelKey: "chart.drawHLine" },
  { name: "verticalStraightLine", labelKey: "chart.drawVLine" },
  { name: "straightLine", labelKey: "chart.drawTrendLine" },
  { name: "rayLine", labelKey: "chart.drawRay" },
  { name: "segment", labelKey: "chart.drawSegment" },
  { name: "priceLine", labelKey: "chart.drawPriceLine" },
  { name: "priceChannelLine", labelKey: "chart.drawChannel" },
  { name: "fibonacciLine", labelKey: "chart.drawFibonacci" },
] as const;

const LEVEL_COLORS: Record<LevelKind, string> = {
  support: "#3b82f6",
  resistance: "#f59e0b",
  trend: "#8b5cf6",
  fibonacci: "#d946ef",
  entry: "#22c55e",
  take_profit: "#14b8a6",
  stop_loss: "#ef4444",
  trailing_stop: "#ec4899",
  exit: "#6b7280",
};

const TIMEFRAME_TO_PERIOD: Record<string, Period> = {
  "1m": { type: "minute", span: 1 },
  "5m": { type: "minute", span: 5 },
  "15m": { type: "minute", span: 15 },
  "30m": { type: "minute", span: 30 },
  "1h": { type: "hour", span: 1 },
  "4h": { type: "hour", span: 4 },
  "1d": { type: "day", span: 1 },
  "1w": { type: "week", span: 1 },
};

/** Candle.time 是秒（lightweight-charts 约定），KLineChart 内部用毫秒。 */
function toKLineData(candles: Candle[]): KLineData[] {
  return candles.map((candle) => ({
    timestamp: candle.time * 1000,
    open: candle.open,
    high: candle.high,
    low: candle.low,
    close: candle.close,
    volume: candle.volume,
  }));
}

export interface KLineChartTerminalProps {
  /** 仅接受真实数据源提供的 K 线；空数组表示未接入 / 未验证。 */
  candles: Candle[];
  symbol?: string;
  timeframes?: string[];
  defaultTimeframe?: string;
  onTimeframeChange?: (timeframe: string) => void;
  levels?: ChartLevel[];
  markers?: ChartMarker[];
  patterns?: ChartPattern[];
  riskReward?: number | null;
  entryZone?: { upper: number; lower: number } | null;
  height?: number;
}

export function KLineChartTerminal({
  candles,
  symbol = "UNVERIFIED",
  timeframes = ["1m", "5m", "15m", "1h", "4h", "1d"],
  defaultTimeframe = "1h",
  onTimeframeChange,
  levels = [],
  markers = [],
  patterns = [],
  riskReward = null,
  entryZone = null,
  height = 480,
}: KLineChartTerminalProps) {
  const { t, locale } = useI18n();
  const { theme } = useTheme();

  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<KLineChartInstance | null>(null);
  // 用 ref 读取绘制要素，避免父组件每次渲染的新数组引用导致图表被反复重建。
  const levelsRef = useRef(levels);
  const markersRef = useRef(markers);
  const entryZoneRef = useRef(entryZone);
  levelsRef.current = levels;
  markersRef.current = markers;
  entryZoneRef.current = entryZone;

  const [timeframe, setTimeframe] = useState(defaultTimeframe);
  const [mainActive, setMainActive] = useState<MainIndicator[]>(["MA"]);
  const [subActive, setSubActive] = useState<SubIndicator[]>(["VOL", "MACD"]);
  const [activeTool, setActiveTool] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const hasData = candles.length > 0;
  // 数组状态在依赖里用稳定字符串表示，避免引用变化触发重建。
  const mainKey = mainActive.join(",");
  const subKey = subActive.join(",");

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let cancelled = false;
    let dispose: ((target: HTMLElement) => void) | null = null;

    void (async () => {
      try {
        const kc = await import("klinecharts");
        if (cancelled) return;
        dispose = kc.dispose;

        const chart = kc.init(container, {
          locale: locale === "zh" ? "zh-CN" : locale === "ms" ? "ms-MY" : "en-US",
          timezone: "Asia/Singapore",
          styles: theme === "dark" ? "dark" : "light",
        });
        if (!chart) {
          setError("KLineChart init 返回 null（容器尺寸可能为 0）");
          return;
        }
        if (cancelled) {
          kc.dispose(container);
          return;
        }
        chartRef.current = chart;

        // 数据加载器必须先于 setSymbol / setPeriod 注册：这两个调用会触发 getBars。
        if (hasData) {
          const data = toKLineData(candles);
          chart.setDataLoader({
            getBars: ({ type, callback }) => {
              // 只交付真实数据；没有分页历史，明确告知 forward/backward 均已到头。
              callback(type === "init" ? data : [], { forward: false, backward: false });
            },
          });
        }

        chart.setSymbol({ ticker: symbol, pricePrecision: 2, volumePrecision: 4 });
        chart.setPeriod(TIMEFRAME_TO_PERIOD[timeframe] ?? { type: "hour", span: 1 });

        // 无数据时只渲染空坐标系（网格 + 轴），绝不喂任何合成 K 线。
        if (!hasData) {
          setError(null);
          return;
        }

        for (const name of mainActive) {
          chart.createIndicator({ name, paneId: "candle_pane" }, true);
        }
        for (const name of subActive) {
          chart.createIndicator(name);
        }

        // 价位线：支撑 / 阻力 / 斐波那契 / 入场 / 止盈 / 止损 / 追踪止损 / 离场。
        const priceLevels: ChartLevel[] = [...levelsRef.current];
        const zone = entryZoneRef.current;
        if (zone) {
          priceLevels.push(
            { id: "entry-upper", price: zone.upper, kind: "entry", label: "upper" },
            { id: "entry-lower", price: zone.lower, kind: "entry", label: "lower" },
          );
        }
        for (const level of priceLevels) {
          chart.createOverlay({
            name: "priceLine",
            points: [{ value: level.price }],
            styles: { line: { color: LEVEL_COLORS[level.kind], size: 1 } },
          });
        }

        // BUY / SELL / EXIT 标记：贴在该时间点对应 K 线的收盘价上，价格取自真实 K 线。
        const closeBySecond = new Map<number, number>();
        for (const candle of candles) closeBySecond.set(candle.time, candle.close);
        for (const marker of markersRef.current) {
          const price = closeBySecond.get(marker.time);
          if (price === undefined) continue;
          chart.createOverlay({
            name: "simpleAnnotation",
            points: [{ timestamp: marker.time * 1000, value: price }],
            styles: {
              text: {
                color:
                  marker.kind === "buy"
                    ? "#26a69a"
                    : marker.kind === "sell"
                      ? "#ef5350"
                      : "#6b7280",
              },
            },
          });
        }

        setError(null);
      } catch (cause) {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "KLineChart 初始化失败");
        }
      }
    })();

    return () => {
      cancelled = true;
      chartRef.current = null;
      if (container && dispose) dispose(container);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [candles, hasData, locale, theme, symbol, timeframe, mainKey, subKey]);

  const toggleMain = (name: MainIndicator) => {
    setMainActive((current) =>
      current.includes(name) ? current.filter((item) => item !== name) : [...current, name],
    );
  };

  const toggleSub = (name: SubIndicator) => {
    setSubActive((current) =>
      current.includes(name) ? current.filter((item) => item !== name) : [...current, name],
    );
  };

  const startDrawing = (name: string) => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.createOverlay(name);
    setActiveTool(name);
  };

  const clearDrawings = () => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.removeOverlay();
    setActiveTool(null);
  };

  return (
    <section className="space-y-4" aria-label={t("nav.chart")}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            {t("chart.symbol")}
          </p>
          <p className="font-mono text-sm font-medium">{symbol}</p>
        </div>
        <div className="space-y-1">
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            {t("chart.timeframe")}
          </p>
          <div className="flex flex-wrap gap-1">
            {timeframes.map((value) => (
              <button
                key={value}
                type="button"
                disabled={!hasData}
                onClick={() => {
                  setTimeframe(value);
                  onTimeframeChange?.(value);
                }}
                aria-pressed={timeframe === value}
                className={cn(
                  "rounded border px-2 py-1 font-mono text-xs transition-colors disabled:cursor-not-allowed disabled:opacity-40",
                  timeframe === value
                    ? "border-primary bg-primary text-primary-foreground"
                    : "border-border text-muted-foreground hover:bg-accent",
                )}
              >
                {value}
              </button>
            ))}
          </div>
        </div>
        <div className="rounded border bg-card/40 px-3 py-2 text-xs text-muted-foreground">
          {t("chart.riskReward")}:{" "}
          <span className="font-mono font-semibold text-foreground">
            {riskReward === null ? t("common.na") : String(riskReward)}
          </span>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-2">
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            {t("chart.mainIndicators")}
          </p>
          <div className="flex flex-wrap gap-1">
            {MAIN_INDICATORS.map((name) => (
              <ToolButton
                key={name}
                label={name}
                active={mainActive.includes(name)}
                disabled={!hasData}
                onClick={() => toggleMain(name)}
              />
            ))}
          </div>
        </div>
        <div className="space-y-2">
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            {t("chart.oscillator")}
          </p>
          <div className="flex flex-wrap gap-1">
            {SUB_INDICATORS.map((name) => (
              <ToolButton
                key={name}
                label={name}
                active={subActive.includes(name)}
                disabled={!hasData}
                onClick={() => toggleSub(name)}
              />
            ))}
          </div>
        </div>
        <div className="space-y-2">
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            {t("chart.drawingTools")}
          </p>
          <div className="flex flex-wrap gap-1">
            {DRAWING_TOOLS.map((tool) => (
              <ToolButton
                key={tool.name}
                label={t(tool.labelKey)}
                active={activeTool === tool.name}
                disabled={!hasData}
                onClick={() => startDrawing(tool.name)}
              />
            ))}
            <button
              type="button"
              disabled={!hasData}
              onClick={clearDrawings}
              className="rounded border border-border px-2 py-1 text-xs text-muted-foreground transition-colors hover:bg-accent disabled:cursor-not-allowed disabled:opacity-40"
            >
              {t("chart.clearDrawing")}
            </button>
          </div>
        </div>
      </div>

      {error ? (
        <div className="rounded-lg border border-destructive/40 bg-destructive/5 p-3">
          <p className="font-mono text-xs text-destructive">{error}</p>
        </div>
      ) : null}

      {/* 图表始终渲染：无数据时展示真实空坐标系（网格 + 轴），不隐藏面板、不造假 K 线。 */}
      <div className="relative overflow-hidden rounded-lg border bg-card/40">
        <div ref={containerRef} style={{ height }} className="w-full" />
        {!hasData ? (
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-1">
            <p className="font-mono text-xs uppercase tracking-wider text-muted-foreground">
              {t("chart.noData")}
            </p>
            <p className="max-w-md px-6 text-center text-[11px] text-muted-foreground">
              {t("chart.dataSource")}
            </p>
          </div>
        ) : null}
      </div>

      <div className="space-y-2 rounded-lg border bg-card/40 p-4">
        <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
          {t("chart.patterns")}
        </p>
        {patterns.length > 0 ? (
          <ul className="space-y-1">
            {patterns.map((pattern) => (
              <li key={pattern.id} className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-medium">{pattern.name}</span>
                <span className="font-mono text-muted-foreground">
                  {pattern.start} – {pattern.end}
                </span>
                <span
                  className={cn(
                    "rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider",
                    pattern.verified
                      ? "border-emerald-500/40 text-emerald-600 dark:text-emerald-400"
                      : "border-amber-500/40 text-amber-600 dark:text-amber-400",
                  )}
                >
                  {pattern.verified ? t("common.verified") : t("common.unverified")}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="font-mono text-xs text-muted-foreground">{t("chart.patternsEmpty")}</p>
        )}
      </div>

      <p className="text-xs text-muted-foreground">{t("chart.hint")}</p>
      {!hasData && (
        <p className="font-mono text-xs text-muted-foreground">{t("chart.legendEmpty")}</p>
      )}
    </section>
  );
}

function ToolButton({
  label,
  active,
  disabled,
  onClick,
}: {
  label: string;
  active: boolean;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      aria-pressed={active}
      className={cn(
        "rounded border px-2 py-1 text-xs transition-colors disabled:cursor-not-allowed disabled:opacity-40",
        active
          ? "border-primary bg-primary text-primary-foreground"
          : "border-border text-muted-foreground hover:bg-accent",
      )}
    >
      {label}
    </button>
  );
}
