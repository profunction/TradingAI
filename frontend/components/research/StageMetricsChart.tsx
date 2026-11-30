"use client";

// 阶段耗时 / token 分布图 —— Recharts 2.15（MIT）。
//
// 为什么需要：35 分钟的会话里，用户看不出「时间到底花在哪」。这个图把每个阶段的
// 累计耗时（柱，左轴）与该阶段产出的 output tokens（折线，右轴）画在一起，
// 一眼能看出 revision / final_vote 这种「串行且 prompt 长」的阶段才是瓶颈。
//
// 数据全部由真实 records 的 started_at / finished_at / output_tokens 聚合，
// 没有任何估算或填充值。ResponsiveContainer 需要真实尺寸，故 mounted 后才渲染。

import { useEffect, useMemo, useState } from "react";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { STAGE_ORDER, type StageRecordLite } from "@/components/research/StageFlow";
import { useI18n } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";

export interface StageMetricsChartProps {
  records: StageRecordLite[];
  height?: number;
}

export function StageMetricsChart({ records, height = 220 }: StageMetricsChartProps) {
  const { t } = useI18n();
  const { theme } = useTheme();
  const [mounted, setMounted] = useState(false);

  useEffect(() => setMounted(true), []);

  const data = useMemo(() => {
    const buckets = new Map<string, { seconds: number; tokens: number }>();
    for (const record of records) {
      const bucket = buckets.get(record.stage) ?? { seconds: 0, tokens: 0 };
      bucket.tokens += record.output_tokens ?? 0;
      if (record.started_at && record.finished_at) {
        bucket.seconds += Math.round(
          (new Date(record.finished_at).getTime() - new Date(record.started_at).getTime()) / 1000,
        );
      }
      buckets.set(record.stage, bucket);
    }
    return STAGE_ORDER.filter((stage) => buckets.has(stage)).map((stage) => ({
      stage: t(`research.flow.${stage}`),
      seconds: buckets.get(stage)!.seconds,
      tokens: buckets.get(stage)!.tokens,
    }));
  }, [records, t]);

  if (!mounted || data.length === 0) {
    return <div className="rounded-lg border bg-card/40" style={{ height }} />;
  }

  const axisColor = "hsl(var(--muted-foreground))";
  const gridColor = "hsl(var(--border))";

  return (
    <div className="rounded-lg border bg-card/40 p-2" style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
          <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
          <XAxis
            dataKey="stage"
            tick={{ fontSize: 9, fill: axisColor }}
            interval={0}
            stroke={gridColor}
          />
          <YAxis yAxisId="left" tick={{ fontSize: 9, fill: axisColor }} stroke={gridColor} />
          <YAxis
            yAxisId="right"
            orientation="right"
            tick={{ fontSize: 9, fill: axisColor }}
            stroke={gridColor}
          />
          <Tooltip
            contentStyle={{
              background: "hsl(var(--card))",
              border: `1px solid hsl(var(--border))`,
              borderRadius: 6,
              fontSize: 11,
              color: "hsl(var(--card-foreground))",
            }}
            labelStyle={{ color: "hsl(var(--muted-foreground))" }}
          />
          <Legend wrapperStyle={{ fontSize: 10 }} />
          <Bar
            yAxisId="left"
            dataKey="seconds"
            name={t("research.metrics.seconds")}
            fill="hsl(var(--primary))"
            radius={[2, 2, 0, 0]}
            maxBarSize={38}
          />
          <Line
            yAxisId="right"
            type="monotone"
            dataKey="tokens"
            name={t("research.metrics.tokens")}
            stroke={theme === "dark" ? "#f59e0b" : "#d97706"}
            strokeWidth={1.5}
            dot={{ r: 2 }}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
