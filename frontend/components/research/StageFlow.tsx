"use client";

// 六阶段研究流程图 —— React Flow 12（@xyflow/react，MIT）。
//
// 为什么用图而不是徽章列表：原来那排 ✓/▶/· 圆角标签只能表达「做完/在做/没做」，
// 看不出阶段之间的推进关系、每阶段的耗时与记录条数。React Flow 直接给节点 + 边 +
// 平移缩放的画布，状态着色仍走本项目 CSS 变量。
//
// 注意：React Flow 依赖真实 DOM 尺寸做测量，SSR 阶段容器宽高为 0 会抛警告。
// 因此先渲染等高占位，mounted 之后才挂载画布。

import { ReactFlow, Background, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useEffect, useMemo, useState } from "react";

import { useI18n } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";

export const STAGE_ORDER = [
  "data_gate",
  "independent_analysis",
  "peer_review",
  "cross_verification",
  "debate",
  "revision",
  "final_vote",
] as const;

export type StageName = (typeof STAGE_ORDER)[number];

export interface StageRecordLite {
  stage: string;
  output_tokens?: number;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface StageFlowProps {
  stagesDone: string[];
  currentStage: string;
  isRunning: boolean;
  records: StageRecordLite[];
  height?: number;
}

type StageNodeData = {
  label: string;
  index: number;
  state: "done" | "active" | "pending";
  count: number;
  seconds: number;
  tokens: number;
};

const NODE_W = 164;
const NODE_H = 78;
const GAP_X = 20;
const ROW_H = 118;

/** 蛇形两行布局：0-3 从左到右，4-6 折回从右到左，避免 7 个节点挤成一条被缩到看不清。 */
function layout(index: number): { x: number; y: number } {
  if (index <= 3) return { x: index * (NODE_W + GAP_X), y: 0 };
  return { x: (6 - index) * (NODE_W + GAP_X) + NODE_W + GAP_X, y: ROW_H };
}

function StageNode({ data }: NodeProps<Node<StageNodeData>>) {
  const stateClass =
    data.state === "done"
      ? "border-emerald-500/60 bg-emerald-500/10"
      : data.state === "active"
        ? "border-primary bg-primary/10 shadow-[0_0_0_1px_hsl(var(--primary))]"
        : "border-border bg-card/60 opacity-70";

  const dotClass =
    data.state === "done"
      ? "bg-emerald-500"
      : data.state === "active"
        ? "bg-primary animate-pulse"
        : "bg-muted-foreground/40";

  return (
    <div
      className={cn("rounded-md border px-2.5 py-1.5 text-left", stateClass)}
      style={{ width: NODE_W, height: NODE_H }}
    >
      <div className="flex items-center gap-1.5">
        <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", dotClass)} />
        <span className="font-mono text-[10px] text-muted-foreground">
          {String(data.index + 1).padStart(2, "0")}
        </span>
      </div>
      <p className="mt-0.5 truncate text-[11px] font-medium leading-tight">{data.label}</p>
      <p className="mt-1 font-mono text-[9px] text-muted-foreground">
        {data.count} rec · {data.seconds}s · {data.tokens} tok
      </p>
    </div>
  );
}

const nodeTypes = { stage: StageNode };

export function StageFlow({
  stagesDone,
  currentStage,
  isRunning,
  records,
  height = 250,
}: StageFlowProps) {
  const { t } = useI18n();
  const { theme } = useTheme();
  const [mounted, setMounted] = useState(false);

  useEffect(() => setMounted(true), []);

  const { nodes, edges } = useMemo(() => {
    const byStage = new Map<string, { count: number; ms: number; tokens: number }>();
    for (const record of records) {
      const bucket = byStage.get(record.stage) ?? { count: 0, ms: 0, tokens: 0 };
      bucket.count += 1;
      bucket.tokens += record.output_tokens ?? 0;
      if (record.started_at && record.finished_at) {
        bucket.ms +=
          new Date(record.finished_at).getTime() - new Date(record.started_at).getTime();
      }
      byStage.set(record.stage, bucket);
    }

    const built: Node<StageNodeData>[] = STAGE_ORDER.map((stage, index) => {
      const bucket = byStage.get(stage);
      const done = stagesDone.includes(stage);
      const active = isRunning && currentStage === stage;
      return {
        id: stage,
        type: "stage",
        position: layout(index),
        data: {
          label: t(`research.flow.${stage}`),
          index,
          state: done ? "done" : active ? "active" : "pending",
          count: bucket?.count ?? 0,
          seconds: Math.round((bucket?.ms ?? 0) / 1000),
          tokens: bucket?.tokens ?? 0,
        },
        draggable: false,
      };
    });

    const builtEdges: Edge[] = STAGE_ORDER.slice(1).map((stage, index) => {
      const from = STAGE_ORDER[index];
      const passed = stagesDone.includes(from);
      return {
        id: `${from}->${stage}`,
        source: from,
        target: stage,
        animated: isRunning && currentStage === stage,
        style: {
          stroke: passed ? "hsl(var(--primary))" : "hsl(var(--border))",
          strokeWidth: passed ? 1.5 : 1,
        },
      };
    });

    return { nodes: built, edges: builtEdges };
  }, [records, stagesDone, currentStage, isRunning, t]);

  if (!mounted) {
    return <div className="rounded-lg border bg-card/40" style={{ height }} />;
  }

  return (
    <div className="overflow-hidden rounded-lg border bg-card/40" style={{ height }}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        colorMode={theme === "dark" ? "dark" : "light"}
        fitView
        fitViewOptions={{ padding: 0.12, maxZoom: 1 }}
        minZoom={0.4}
        maxZoom={1.4}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        panOnScroll
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={16} size={1} />
      </ReactFlow>
    </div>
  );
}
