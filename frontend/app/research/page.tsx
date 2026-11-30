// AI Research Room（§13 #4）。
// Free Mode（免费模式）：装配状态 + 六阶段研究会话实时轮询；Hybrid 需 5 个付费
// API Key，未配置即锁定展示。会话证据为 TEST_SYNTHETIC（非真实行情），如实标注。

import { PageShell } from "@/components/PageShell";
import { FreeModePanel } from "@/components/FreeModePanel";

export default function ResearchPage() {
  return (
    <PageShell slug="research">
      <FreeModePanel />
    </PageShell>
  );
}
