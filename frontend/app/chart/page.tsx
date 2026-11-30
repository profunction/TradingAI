// Professional Trading Chart（§13 #3）。
// candles 传空数组：组件不创建图表、不生成任何假 K 线，只显示 NO DATA / UNVERIFIED。
// 指标开关、价位线、BUY/SELL 标记、形态识别面板均由组件在真实数据接入后启用。

import { CandlestickChart } from "@/components/charts/CandlestickChart";
import { PageShell } from "@/components/PageShell";

export default function ChartPage() {
  return (
    <PageShell slug="chart">
      <CandlestickChart candles={[]} />
    </PageShell>
  );
}
