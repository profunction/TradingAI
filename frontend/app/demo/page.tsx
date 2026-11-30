// Demo Trading（§13 #7）。不显示任何模拟余额、成交或盈亏数值（避免假 PnL）。

import { InfoPanel } from "@/components/InfoPanel";
import { PageShell } from "@/components/PageShell";

export default function DemoPage() {
  return (
    <PageShell slug="demo">
      <InfoPanel
        titleKey="feat.demoAccount"
        itemKeys={["feat.demoAccount", "feat.orders"]}
      />
    </PageShell>
  );
}
