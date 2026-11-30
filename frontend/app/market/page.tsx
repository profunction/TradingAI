// Live Market（§13 #2）。真实行情：CCXT 并发拉 4 家交易所的公开报价，10 秒轮询。
// 同一交易对在不同交易所的价差原样展示，不合并、不取平均。

import { LiveMarketPanel } from "@/components/LiveMarketPanel";
import { PageShell } from "@/components/PageShell";

export default function MarketPage() {
  return (
    <PageShell slug="market">
      <LiveMarketPanel />
    </PageShell>
  );
}
