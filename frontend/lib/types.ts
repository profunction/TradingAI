// 共享数据结构：所有字段由真实数据源 / API 提供；无数据时用 null 或空数组。
// 本文件不生成、不推断任何行情、指标、投票或收益数值。

/** 单根 K 线；time 为 UTC 秒，仅由真实数据源提供。 */
export interface Candle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export type IndicatorKey =
  | "ema"
  | "sma"
  | "rsi"
  | "macd"
  | "bollinger"
  | "atr"
  | "vwap"
  | "supertrend";

export type IndicatorToggles = Record<IndicatorKey, boolean>;

export type LevelKind =
  | "support"
  | "resistance"
  | "trend"
  | "fibonacci"
  | "entry"
  | "take_profit"
  | "stop_loss"
  | "trailing_stop"
  | "exit";

export interface ChartLevel {
  id: string;
  price: number;
  kind: LevelKind;
  label?: string;
}

export type MarkerKind = "buy" | "sell" | "exit";

export interface ChartMarker {
  time: number;
  kind: MarkerKind;
  text?: string;
}

/** MASTER_PROMPT §13 Trading Signal Card 的全部字段；缺失一律 null。 */
export interface TradingSignal {
  pair: string | null;
  exchange: string | null;
  market: string | null;
  aiMode: string | null;
  strategy: string | null;
  entryPrice: number | null;
  entryZone: [number, number] | null;
  stopLoss: number | null;
  takeProfit: number | null;
  positionSize: number | null;
  expectedNetReturn: number | null;
  fees: number | null;
  riskReward: number | null;
  aiApproval: "APPROVED" | "PENDING" | "REJECTED" | null;
  riskApproval: "APPROVED" | "PENDING" | "REJECTED" | null;
  signalExpiry: string | null;
  dataTimestamp: string | null;
  explanation: string | null;
}

/** AI 研究室的单个 Agent 状态；数值字段为 null 表示未验证。 */
export interface AgentResearch {
  agentId: string;
  modelId: string;
  role: string;
  status: string;
  stage: string;
  independentAnalysis: string;
  peerReview: string;
  crossVerification: string;
  supportEvidence: string[];
  dissentEvidence: string[];
  dataValidation: string;
  debateRounds: number | null;
  vote: "APPROVE" | "REJECT" | "WAIT" | null;
  finalConclusion: string;
  inputTokens: number | null;
  outputTokens: number | null;
  apiCost: number | null;
  latencyMs: number | null;
}

/** 辩论与投票记录；禁止硬编码虚拟投票。 */
export interface DebateRecord {
  round: number;
  agentId: string;
  position: string;
  evidence: string;
  vote: "APPROVE" | "REJECT" | "WAIT" | null;
  dissent: string;
  approvalVersion: number | null;
  proposalHash: string | null;
}

/**
 * 图表形态识别结果。仅接受外部真实检测器提供的结果（MASTER_PROMPT §13）。
 * 本前端不本地生成形态，也不把重绘信号冒充实时可执行信号。
 */
export interface ChartPattern {
  id: string;
  name: string;
  start: number;
  end: number;
  verified: boolean;
}
