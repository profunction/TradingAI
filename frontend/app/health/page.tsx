// System Health（§13 #14）。真实探测 /health 端点，默认 UNVERIFIED，不显示模拟就绪状态。

import { HealthPanel } from "@/components/HealthPanel";
import { PageShell } from "@/components/PageShell";

export default function HealthPage() {
  return (
    <PageShell slug="health">
      <HealthPanel />
    </PageShell>
  );
}
