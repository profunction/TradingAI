// 纯函数技术指标：只使用「当前及之前」的 K 线，禁止未来数据 / 重绘。
// 指标由本地计算后喂给图表，图表库本身不负责计算（见 OPEN_SOURCE_RESEARCH.md）。

import type { Candle } from "./types";

export interface LinePoint {
  time: number;
  value: number;
}

function closes(candles: Candle[]): number[] {
  return candles.map((candle) => candle.close);
}

export function sma(candles: Candle[], period = 20): LinePoint[] {
  const values = closes(candles);
  const points: LinePoint[] = [];
  let sum = 0;
  for (let index = 0; index < values.length; index += 1) {
    sum += values[index];
    if (index >= period) sum -= values[index - period];
    if (index >= period - 1) {
      points.push({ time: candles[index].time, value: sum / period });
    }
  }
  return points;
}

export function ema(candles: Candle[], period = 20): LinePoint[] {
  const values = closes(candles);
  if (values.length < period) return [];
  const multiplier = 2 / (period + 1);
  let current = values.slice(0, period).reduce((total, value) => total + value, 0) / period;
  const points: LinePoint[] = [{ time: candles[period - 1].time, value: current }];
  for (let index = period; index < values.length; index += 1) {
    current = (values[index] - current) * multiplier + current;
    points.push({ time: candles[index].time, value: current });
  }
  return points;
}

export function rsi(candles: Candle[], period = 14): LinePoint[] {
  const values = closes(candles);
  if (values.length <= period) return [];
  let gains = 0;
  let losses = 0;
  for (let index = 1; index <= period; index += 1) {
    const change = values[index] - values[index - 1];
    if (change >= 0) gains += change;
    else losses -= change;
  }
  let averageGain = gains / period;
  let averageLoss = losses / period;
  const points: LinePoint[] = [];
  const ratio = (gain: number, loss: number) =>
    loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
  points.push({
    time: candles[period].time,
    value: ratio(averageGain, averageLoss),
  });
  for (let index = period + 1; index < values.length; index += 1) {
    const change = values[index] - values[index - 1];
    const gain = change > 0 ? change : 0;
    const loss = change < 0 ? -change : 0;
    averageGain = (averageGain * (period - 1) + gain) / period;
    averageLoss = (averageLoss * (period - 1) + loss) / period;
    points.push({ time: candles[index].time, value: ratio(averageGain, averageLoss) });
  }
  return points;
}

export function macd(
  candles: Candle[],
  fast = 12,
  slow = 26,
  signalPeriod = 9,
): { macd: LinePoint[]; signal: LinePoint[] } {
  const fastLine = ema(candles, fast);
  const slowLine = ema(candles, slow);
  const slowByTime = new Map(slowLine.map((point) => [point.time, point.value]));
  const macdLine: LinePoint[] = [];
  for (const point of fastLine) {
    const slowValue = slowByTime.get(point.time);
    if (slowValue !== undefined) {
      macdLine.push({ time: point.time, value: point.value - slowValue });
    }
  }
  if (macdLine.length < signalPeriod) return { macd: macdLine, signal: [] };
  const multiplier = 2 / (signalPeriod + 1);
  let current =
    macdLine.slice(0, signalPeriod).reduce((total, point) => total + point.value, 0) /
    signalPeriod;
  const signal: LinePoint[] = [{ time: macdLine[signalPeriod - 1].time, value: current }];
  for (let index = signalPeriod; index < macdLine.length; index += 1) {
    current = (macdLine[index].value - current) * multiplier + current;
    signal.push({ time: macdLine[index].time, value: current });
  }
  return { macd: macdLine, signal };
}

export function bollinger(
  candles: Candle[],
  period = 20,
  multiplier = 2,
): { upper: LinePoint[]; lower: LinePoint[] } {
  const values = closes(candles);
  const upper: LinePoint[] = [];
  const lower: LinePoint[] = [];
  for (let index = period - 1; index < values.length; index += 1) {
    const window = values.slice(index - period + 1, index + 1);
    const mean = window.reduce((total, value) => total + value, 0) / period;
    const variance =
      window.reduce((total, value) => total + (value - mean) ** 2, 0) / period;
    const deviation = Math.sqrt(variance);
    upper.push({ time: candles[index].time, value: mean + multiplier * deviation });
    lower.push({ time: candles[index].time, value: mean - multiplier * deviation });
  }
  return { upper, lower };
}

export function atr(candles: Candle[], period = 14): LinePoint[] {
  if (candles.length <= period) return [];
  const trueRanges: number[] = [];
  for (let index = 1; index < candles.length; index += 1) {
    const candle = candles[index];
    const previousClose = candles[index - 1].close;
    trueRanges.push(
      Math.max(
        candle.high - candle.low,
        Math.abs(candle.high - previousClose),
        Math.abs(candle.low - previousClose),
      ),
    );
  }
  let current =
    trueRanges.slice(0, period).reduce((total, value) => total + value, 0) / period;
  const points: LinePoint[] = [{ time: candles[period].time, value: current }];
  for (let index = period; index < trueRanges.length; index += 1) {
    current = (current * (period - 1) + trueRanges[index]) / period;
    points.push({ time: candles[index + 1].time, value: current });
  }
  return points;
}

export function vwap(candles: Candle[]): LinePoint[] {
  let cumulativeVolume = 0;
  let cumulativeValue = 0;
  return candles.map((candle) => {
    const typical = (candle.high + candle.low + candle.close) / 3;
    cumulativeVolume += candle.volume;
    cumulativeValue += typical * candle.volume;
    return {
      time: candle.time,
      value: cumulativeVolume === 0 ? candle.close : cumulativeValue / cumulativeVolume,
    };
  });
}

/** Supertrend 只依赖已收盘 K 线；返回连续的方向线，禁止用未来值重绘。 */
export function supertrend(candles: Candle[], period = 10, multiplier = 3): LinePoint[] {
  const atrLine = atr(candles, period);
  if (atrLine.length === 0) return [];
  const atrByTime = new Map(atrLine.map((point) => [point.time, point.value]));
  const points: LinePoint[] = [];
  let direction: "up" | "down" = "up";
  let upperBand = Number.POSITIVE_INFINITY;
  let lowerBand = Number.NEGATIVE_INFINITY;
  for (const candle of candles) {
    const currentAtr = atrByTime.get(candle.time);
    if (currentAtr === undefined) continue;
    const midpoint = (candle.high + candle.low) / 2;
    const nextUpper = midpoint + multiplier * currentAtr;
    const nextLower = midpoint - multiplier * currentAtr;
    upperBand = candle.close <= upperBand ? Math.min(nextUpper, upperBand) : nextUpper;
    lowerBand = candle.close >= lowerBand ? Math.max(nextLower, lowerBand) : nextLower;
    if (candle.close > upperBand) direction = "up";
    else if (candle.close < lowerBand) direction = "down";
    points.push({ time: candle.time, value: direction === "up" ? lowerBand : upperBand });
  }
  return points;
}
