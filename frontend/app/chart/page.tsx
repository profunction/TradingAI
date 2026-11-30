// Professional Trading Chart（MASTER_PROMPT §13 #3 / §15 Trading Terminal）。
//
// 图表核心 KLineChart 10（Apache-2.0，零依赖，4.3k★）：
//   - 原生绘图工具：趋势线 / 水平线 / 垂直线 / 射线 / 线段 / 价位线 / 平行通道 / 斐波那契回撤
//   - 20+ 内置指标：主图 MA/EMA/SMA/BOLL/SAR/BBI，副图 VOL/MACD/RSI/KDJ/DMI/CCI/WR
//   - 之前用的 lightweight-charts 只是 canvas 渲染库，无法表达任意两点斜线，
//     规范要求的 Drawing Tools 与 Fibonacci Retracement 在它上面只能拿价位线近似。
//
// 数据经 /api/market/candles 实时取自交易所公开端点（CCXT），拉取失败时清空图表并
// 显示真实错误，不显示任何假 K 线。

import { PageShell } from "@/components/PageShell";
import { LiveChart } from "@/components/charts/LiveChart";

export default function ChartPage() {
  return (
    <PageShell slug="chart">
      <LiveChart />
    </PageShell>
  );
}
