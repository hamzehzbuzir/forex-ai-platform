export type MetricTone = "profit" | "loss" | "warning" | "blue";

export type MetricItem = {
  id: string;
  title: string;
  value: string;
  description: string;
  tone: MetricTone;
};

export type TradingPosition = {
  id: string;
  pair: string;
  direction: "LONG" | "SHORT";
  entryPrice: string;
  currentPrice: string;
  pnl: string;
  confidence: number;
  lots: number;
  strategy: string;
};

export type AiActivityItem = {
  id: string;
  title: string;
  description: string;
  time: string;
  status: "success" | "rejected" | "warning" | "info";
};

export type MarketTickerItem = {
  id: string;
  pair: string;
  price: string;
  change: string;
  positive: boolean;
};

export type EquityPoint = {
  date: string;
  equity: number;
};