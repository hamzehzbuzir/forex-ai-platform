export type SignalDirection = "BUY" | "SELL" | "HOLD";

export type SignalDecision = "APPROVED" | "REJECTED";

export type SignalExecutionStatus =
  | "EXECUTED"
  | "PENDING"
  | "NOT_EXECUTED";

export type RiskCheck = {
  id: string;
  label: string;
  passed: boolean;
  details: string;
};

export type AiSignal = {
  id: string;

  symbol: string;
  direction: SignalDirection;

  confidence: number;
  decision: SignalDecision;
  executionStatus: SignalExecutionStatus;

  entryPrice?: number;
  stopLoss?: number;
  takeProfit?: number;
  riskRewardRatio?: number;

  strategy: string;
  marketSession: string;
  marketRegime: string;

  reasons: string[];
  rejectionReasons: string[];
  warnings?: string[];

  riskChecks: RiskCheck[];

  modelVersion: string;
  createdAt: string;
};
