// Overview Dashboard（MASTER_PROMPT §13 Main Pages #1）。
// 页面文案全部走 i18n；信号卡传入 null 表示「尚无经过验证的信号」，显示 EMPTY。
// 不写入任何价格、收益率、AI 投票、盈亏或成交记录等虚构数据。

import { PageShell } from "@/components/PageShell";
import { QuickLinks } from "@/components/QuickLinks";
import { TradingSignalCard } from "@/components/TradingSignalCard";

export default function OverviewPage() {
  return (
    <PageShell slug="overview">
      <TradingSignalCard signal={null} />
      <QuickLinks />
    </PageShell>
  );
}
