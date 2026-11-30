// Data Center（§13 #10）。展示数据源/质量/告警的规划能力，不显示虚构行情或快照。

import { InfoPanel } from "@/components/InfoPanel";
import { PageShell } from "@/components/PageShell";

export default function DataPage() {
  return (
    <PageShell slug="data">
      <InfoPanel
        titleKey="feat.dataQuality"
        itemKeys={["feat.sources", "feat.dataQuality", "feat.alerts"]}
        noteKey="chart.dataSource"
      />
    </PageShell>
  );
}
