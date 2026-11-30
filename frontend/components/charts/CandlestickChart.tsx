"use client";

// 专业 K 线组件：TradingView Lightweight Charts（v4 API，Apache-2.0）。
// 只渲染调用方提供的真实 K 线；无数据时不创建图表，只显示 NO DATA / UNVERIFIED。
// 指标由 lib/indicators.ts 用「当前及之前」的 K 线计算，禁止未来数据 / repainting。
// 图表形态（Chart Pattern Detection）只展示外部检测器结果，本组件绝不本地生成。

import { useEffect, useMemo, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type UTCTimestamp,
} from "lightweight-charts";

import { EmptyState } from "@/components/EmptyState";
import { useI18n } from "@/lib/i18n";
import {
  atr,
  bollinger,
  ema,
  macd,
  rsi,
  sma,
  supertrend,
  vwap,
  type LinePoint,
} from "@/lib/indicators";
import { cn } from "@/lib/utils";
import type {
  Candle,
  ChartLevel,
  ChartMarker,
  ChartPattern,
  IndicatorKey,
  IndicatorToggles,
  LevelKind,
} from "@/lib/types";

const INDICATOR_LABEL_KEYS: Record<IndicatorKey, string> = {
  ema: "chart.ema",
  sma: "chart.sma",
  rsi: "chart.rsi",
  macd: "chart.macd",
  bollinger: "chart.bollinger",
  atr: "chart.atr",
  vwap: "chart.vwap",
  supertrend: "chart.supertrend",
};

const OVERLAY_KEYS: IndicatorKey[] = ["ema", "sma", "bollinger", "vwap", "supertrend"];
const OSCILLATOR_KEYS: IndicatorKey[] = ["rsi", "macd", "atr"];

const LEVEL_LABEL_KEYS: Record<LevelKind, string> = {
  support: "chart.support",
  resistance: "chart.resistance",
  trend: "chart.trend",
  fibonacci: "chart.fibonacci",
  entry: "chart.entryZone",
  take_profit: "chart.takeProfit",
  stop_loss: "chart.stopLoss",
  trailing_stop: "chart.trailingStop",
  exit: "chart.exit",
};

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

// 与 Lightweight Charts v4 的 SeriesMarkerPosition / SeriesMarkerShape 保持结构兼容，
// 但不直接 import 库内部类型名，避免 v4/v5 类型导出差异导致构建失败。
type MarkerPosition = "aboveBar" | "belowBar";
type MarkerShape = "arrowUp" | "arrowDown" | "circle";

export interface CandlestickChartProps {
  /** 仅接受真实数据源提供的 K 线；空数组表示未接入 / 未验证。 */
  candles: Candle[];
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

function toLineData(points: LinePoint[]) {
  return points.map((point) => ({ time: point.time as UTCTimestamp, value: point.value }));
}

export function CandlestickChart({
  candles,
  timeframes = ["1m", "5m", "15m", "1h", "4h", "1d"],
  defaultTimeframe = "1h",
  onTimeframeChange,
  levels = [],
  markers = [],
  patterns = [],
  riskReward = null,
  entryZone = null,
  height = 460,
}: CandlestickChartProps) {
  const { t } = useI18n();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [timeframe, setTimeframe] = useState(defaultTimeframe);
  const [toggles, setToggles] = useState<IndicatorToggles>({
    ema: false,
    sma: false,
    rsi: false,
    macd: false,
    bollinger: false,
    atr: false,
    vwap: false,
    supertrend: false,
  });

  const hasData = candles.length > 0;

  const computed = useMemo(() => {
    if (!hasData) return null;
    return {
      ema: ema(candles),
      sma: sma(candles),
      rsi: rsi(candles),
      macd: macd(candles),
      bollinger: bollinger(candles),
      atr: atr(candles),
      vwap: vwap(candles),
      supertrend: supertrend(candles),
    };
  }, [candles, hasData]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !hasData || !computed) return;

    const chart = createChart(container, {
      width: container.clientWidth,
      height,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: "#8892a4",
      },
      grid: {
        vertLines: { color: "rgba(128,128,128,0.10)" },
        horzLines: { color: "rgba(128,128,128,0.10)" },
      },
      crosshair: { mode: CrosshairMode.Normal },
      timeScale: { timeVisible: true, secondsVisible: false },
      rightPriceScale: { borderVisible: false },
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#26a69a",
      downColor: "#ef5350",
      wickUpColor: "#26a69a",
      wickDownColor: "#ef5350",
      borderVisible: false,
    });
    candleSeries.setData(
      candles.map((candle) => ({
        time: candle.time as UTCTimestamp,
        open: candle.open,
        high: candle.high,
        low: candle.low,
        close: candle.close,
      })),
    );

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    // 通过 series 自身的 priceScale() 设置边距，避免对自定义刻度 id 的查找差异。
    volumeSeries.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    volumeSeries.setData(
      candles.map((candle) => ({
        time: candle.time as UTCTimestamp,
        value: candle.volume,
        color: candle.close >= candle.open ? "rgba(38,166,154,0.45)" : "rgba(239,83,80,0.45)",
      })),
    );

    // 副图指标共用独立刻度 "osc"，与价格叠加层隔离，避免互相压缩。
    const addLine = (points: LinePoint[], color: string, isOscillator: boolean) => {
      if (points.length === 0) return;
      const series = chart.addLineSeries({
        color,
        priceLineVisible: false,
        lastValueVisible: false,
        priceScaleId: isOscillator ? "osc" : "right",
      });
      series.setData(toLineData(points));
      if (isOscillator) {
        series.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      }
    };

    if (toggles.ema) addLine(computed.ema, "#60a5fa", false);
    if (toggles.sma) addLine(computed.sma, "#a78bfa", false);
    if (toggles.vwap) addLine(computed.vwap, "#fbbf24", false);
    if (toggles.supertrend) addLine(computed.supertrend, "#34d399", false);
    if (toggles.bollinger) {
      addLine(computed.bollinger.upper, "rgba(148,163,184,0.7)", false);
      addLine(computed.bollinger.lower, "rgba(148,163,184,0.7)", false);
    }
    if (toggles.rsi) addLine(computed.rsi, "#f472b6", true);
    if (toggles.atr) addLine(computed.atr, "#94a3b8", true);
    if (toggles.macd) {
      addLine(computed.macd.macd, "#22d3ee", true);
      addLine(computed.macd.signal, "#f97316", true);
    }

    // 支撑/阻力/斐波那契/趋势线/止盈止损/追踪止损/离场信号用水平价位线表达。
    // 轻量级图表库不支持任意两点斜线，斜向趋势线以价位线 + 标签近似，需后续用插件扩展。
    const priceLines: ChartLevel[] = [...levels];
    if (entryZone) {
      priceLines.push(
        { id: "entry-upper", price: entryZone.upper, kind: "entry", label: "upper" },
        { id: "entry-lower", price: entryZone.lower, kind: "entry", label: "lower" },
      );
    }
    for (const level of priceLines) {
      candleSeries.createPriceLine({
        price: level.price,
        color: LEVEL_COLORS[level.kind],
        lineWidth: 1,
        lineStyle: levelKindIsDashed(level.kind) ? LineStyle.Dashed : LineStyle.Solid,
        axisLabelVisible: true,
        title: `${t(LEVEL_LABEL_KEYS[level.kind])}${level.label ? ` · ${level.label}` : ""}`,
      });
    }

    if (markers.length > 0) {
      // 显式收窄字面量联合，保证结构可赋值给 setMarkers 的 SeriesMarker[]，
      // 无需依赖库导出的 SeriesMarker 类型名（v4 与 v5 导出不同）。
      const seriesMarkers = markers.map((marker) => ({
        time: marker.time as UTCTimestamp,
        position: (marker.kind === "buy" ? "belowBar" : "aboveBar") as MarkerPosition,
        shape: (marker.kind === "buy"
          ? "arrowUp"
          : marker.kind === "sell"
            ? "arrowDown"
            : "circle") as MarkerShape,
        color:
          marker.kind === "buy" ? "#26a69a" : marker.kind === "sell" ? "#ef5350" : "#6b7280",
        text:
          marker.text ??
          (marker.kind === "buy"
            ? t("chart.buy")
            : marker.kind === "sell"
              ? t("chart.sell")
              : t("chart.exit")),
      }));
      candleSeries.setMarkers(seriesMarkers);
    }

    chart.timeScale().fitContent();

    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width;
      if (width && width > 0) chart.applyOptions({ width: Math.floor(width) });
    });
    observer.observe(container);

    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [candles, computed, hasData, height, levels, markers, entryZone, toggles, t]);

  const toggle = (key: IndicatorKey) => {
    setToggles((current) => ({ ...current, [key]: !current[key] }));
  };

  return (
    <section className="space-y-4" aria-label={t("nav.chart")}>
      <div className="flex flex-wrap items-center justify-between gap-3">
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

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-2">
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            {t("chart.overlay")}
          </p>
          <div className="flex flex-wrap gap-1">
            {OVERLAY_KEYS.map((key) => (
              <IndicatorButton
                key={key}
                label={t(INDICATOR_LABEL_KEYS[key])}
                active={toggles[key]}
                disabled={!hasData}
                onClick={() => toggle(key)}
              />
            ))}
          </div>
        </div>
        <div className="space-y-2">
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            {t("chart.oscillator")}
          </p>
          <div className="flex flex-wrap gap-1">
            {OSCILLATOR_KEYS.map((key) => (
              <IndicatorButton
                key={key}
                label={t(INDICATOR_LABEL_KEYS[key])}
                active={toggles[key]}
                disabled={!hasData}
                onClick={() => toggle(key)}
              />
            ))}
          </div>
        </div>
      </div>

      {hasData ? (
        <div className="overflow-hidden rounded-lg border bg-card/40">
          <div ref={containerRef} style={{ height }} className="w-full" />
        </div>
      ) : (
        <EmptyState variant="noData" note={t("chart.dataSource")} />
      )}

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

function levelKindIsDashed(kind: LevelKind): boolean {
  return kind === "trailing_stop" || kind === "exit" || kind === "trend" || kind === "fibonacci";
}

function IndicatorButton({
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
