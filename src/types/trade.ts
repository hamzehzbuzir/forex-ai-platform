export type TradeStatus = "OPEN" | "CLOSED";

export type TradeDirection = "BUY" | "SELL";

export type TradeResult =
  | "WIN"
  | "LOSS"
  | "BREAKEVEN"
  | "RUNNING";

export type Trade = {
  id: string;
  symbol: string;
  direction: TradeDirection;
  status: TradeStatus;
  result: TradeResult;

  lotSize: number;

  entryPrice: number;
  currentPrice?: number;
  exitPrice?: number;

  stopLoss: number;
  takeProfit: number;

  pnl: number;
  pnlPercentage: number;

  confidence: number;
  strategy: string;

  openedAt: string;
  closedAt?: string;

  entryReasons: string[];
  resultReasons?: string[];

  modelVersion: string;
};