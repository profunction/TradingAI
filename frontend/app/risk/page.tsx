// Risk Management（§13 #9）。止损与 Kill Switch 走不等待 AI 投票的快速路径。

import { InfoPanel } from "@/components/InfoPanel";
import { PageShell } from "@/components/PageShell";

export default function RiskPage() {
  return (
    <PageShell slug="risk">
      <InfoPanel
        titleKey="feat.riskLimits"
        itemKeys={["feat.riskLimits", "feat.killSwitch", "feat.opa"]}
      />
    </PageShell>
  );
}
