// AI Cost Management（§13 #14 / §9）。真实花费来自 api_usage 表，不是预算配置值。
// 5 个付费 AI 的 key / 模型 / 最近一次真实探测结果全部如实展示；探测必须手动触发。

import { LlmProvidersPanel } from "@/components/LlmProvidersPanel";
import { PageShell } from "@/components/PageShell";

export default function CostPage() {
  return (
    <PageShell slug="cost">
      <LlmProvidersPanel />
    </PageShell>
  );
}
