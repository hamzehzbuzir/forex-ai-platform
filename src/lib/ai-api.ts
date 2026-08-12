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
