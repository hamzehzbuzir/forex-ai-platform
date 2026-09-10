import { apiRequest } from "@/lib/forex-api";

export type AiAnalysisDecision = "BUY" | "SELL" | "HOLD";
export type AiAnalysisMode = "ANALYSIS_ONLY";

export type AiAnalysisResponse = {
  symbol: string;
  timeframe: string;
  decision: AiAnalysisDecision;
  confidence: number;
  minimum_confidence: number;
  threshold_passed: boolean;
  allowed_to_trade: boolean;
  mode: AiAnalysisMode;
  engine_version: string;
  generated_at: string;
  indicators: Record<string, number>;
  strategy_scores: Record<string, number>;
  reasons: string[];
  warnings: string[];
};

export type AiDemoAnalysisInput = {
  symbol?: string;
  timeframe?: string;
  minimumConfidence?: number;
};

export function getAiMt5Analysis(
  input: AiDemoAnalysisInput = {},
): Promise<AiAnalysisResponse> {
  const params = new URLSearchParams({
    symbol: input.symbol ?? "XAUUSD",
    timeframe: input.timeframe ?? "M15",
    minimum_confidence: String(
      input.minimumConfidence ?? 70,
    ),
  });

  return apiRequest<AiAnalysisResponse>(
    `/ai/mt5-analysis?${params.toString()}`,
  );
}

export type SignalOutcome =
  | "ACCEPTED"
  | "REGIME"
  | "ZONE_DISTANCE"
  | "PRECISION_PLAN"
  | "RR_TOO_LOW"
  | "SPREAD_VS_STOP"
  | "SYMBOL_BUSY"
  | "FOREIGN_POSITION"
  | "NOT_VALIDATED"
  | "RISK_CAP"
  | "NEWS_BLACKOUT"
  | "ERROR";

export type SignalEvaluation = {
  id: string;
  evaluated_at: string | null;
  symbol: string;
  strategy: string;
  timeframe: string;
  direction: string;
  outcome: SignalOutcome;
  reject_reason: string | null;
  executed: boolean;
  market_regime: string | null;
  session: string | null;
  spread_price: number | null;
  final_risk_reward: number | null;
};

export type SignalEvaluationsResponse = {
  totals: {
    signals: number;
    accepted: number;
    rejected: number;
  };
  by_outcome: { outcome: SignalOutcome; count: number }[];
  by_strategy: Record<string, Partial<Record<SignalOutcome, number>>>;
  recent: SignalEvaluation[];
};

/**
 * Every signal the engine produced and which gate accepted or rejected
 * it. Until this existed the only visible records were signals that
 * actually became orders, which is a small minority - so "why didn't it
 * trade?" could only be answered by querying the database by hand.
 */
export function getSignalEvaluations(
  accountId: string,
  limit = 100,
): Promise<SignalEvaluationsResponse> {
  return apiRequest<SignalEvaluationsResponse>(
    `/ai/mt5-accounts/${accountId}/signal-evaluations?limit=${limit}`,
  );
}
