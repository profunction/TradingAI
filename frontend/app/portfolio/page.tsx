// Portfolio（§13 #12）。禁止假 PnL / 假权益曲线，仅展示规划能力。

import { InfoPanel } from "@/components/InfoPanel";
import { PageShell } from "@/components/PageShell";

export default function PortfolioPage() {
  return (
    <PageShell slug="portfolio">
      <InfoPanel
        titleKey="feat.portfolio"
        itemKeys={["feat.portfolio", "feat.equity"]}
      />
    </PageShell>
  );
}
