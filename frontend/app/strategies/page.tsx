// Strategy Management（§13 #6）。只展示路线图能力，不显示任何策略参数或回测收益。

import { InfoPanel } from "@/components/InfoPanel";
import { PageShell } from "@/components/PageShell";

export default function StrategiesPage() {
  return (
    <PageShell slug="strategies">
      <InfoPanel
        titleKey="feat.opa"
        itemKeys={["feat.orders", "feat.riskLimits", "feat.opa"]}
      />
    </PageShell>
  );
}
