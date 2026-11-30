// Backtesting（§13 #11）。不显示任何硬编码收益、夏普值或回测曲线。

import { InfoPanel } from "@/components/InfoPanel";
import { PageShell } from "@/components/PageShell";

export default function BacktestPage() {
  return (
    <PageShell slug="backtest">
      <InfoPanel
        titleKey="feat.backtest"
        itemKeys={["feat.backtest", "feat.portfolio"]}
      />
    </PageShell>
  );
}
