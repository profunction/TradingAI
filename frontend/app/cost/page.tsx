// AI Cost Management（§13 #13）。不显示虚构的 Token 用量、费用或预算进度条。

import { InfoPanel } from "@/components/InfoPanel";
import { PageShell } from "@/components/PageShell";

export default function CostPage() {
  return (
    <PageShell slug="cost">
      <InfoPanel
        titleKey="feat.cost"
        itemKeys={["feat.budget", "feat.cost"]}
      />
    </PageShell>
  );
}
