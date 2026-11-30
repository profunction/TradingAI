// Live Market（§13 #2）。未接入经过验证的行情源，只显示 UNVERIFIED 空态与能力说明。

import { InfoPanel } from "@/components/InfoPanel";
import { PageShell } from "@/components/PageShell";

export default function MarketPage() {
  return (
    <PageShell slug="market">
      <InfoPanel
        titleKey="feat.sources"
        itemKeys={["feat.sources", "feat.dataQuality", "feat.alerts"]}
        noteKey="chart.dataSource"
      />
    </PageShell>
  );
}
