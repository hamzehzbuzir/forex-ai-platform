import type {
  AiActivityItem,
  EquityPoint,
  MarketTickerItem,
  MetricItem,
  TradingPosition,
} from "@/types/dashboard";

export const marketTicker: MarketTickerItem[] = [
  {
    id: "eur-usd",
    pair: "EUR/USD",
    price: "1.08742",
    change: "+0.21%",
    positive: true,
  },
  {
    id: "gbp-usd",
    pair: "GBP/USD",
    price: "1.28364",
    change: "-0.08%",
    positive: false,
  },
  {
    id: "usd-jpy",
    pair: "USD/JPY",
    price: "148.284",
    change: "+0.23%",
    positive: true,
  },
  {
    id: "xau-usd",
    pair: "XAU/USD",
    price: "2,401.62",
    change: "+0.36%",
    positive: true,
  },
];

export const dashboardMetrics: MetricItem[] = [
  {
    id: "total-pnl",
    title: "Total P&L",
    value: "+$2,847",
    description: "+3.42% from yesterday",
    tone: "profit",
  },
  {
    id: "ai-win-rate",
    title: "AI Win Rate",
    value: "73.8%",
    description: "59 of 80 trades profitable",
    tone: "profit",
  },
  {
    id: "total-equity",
    title: "Total Equity",
    value: "$86,234",
    description: "Connected trading account",
    tone: "blue",
  },
  {
    id: "drawdown",
    title: "Current Drawdown",
    value: "-4.2%",
    description: "Maximum limit: 10%",
    tone: "warning",
  },
  {
    id: "open-positions",
    title: "Open Positions",
    value: "4",
    description: "2 long · 2 short",
    tone: "blue",
  },
  {
    id: "ai-confidence",
    title: "AI Confidence",
    value: "78.4%",
    description: "Above the 70% threshold",
    tone: "profit",
  },
];

export const openPositions: TradingPosition[] = [
  {
    id: "position-1",
    pair: "EUR/USD",
    direction: "LONG",
    entryPrice: "1.08612",
    currentPrice: "1.08742",
    pnl: "+$65.00",
    confidence: 82,
    lots: 0.5,
    strategy: "Trend Continuation",
  },
  {
    id: "position-2",
    pair: "GBP/JPY",
    direction: "LONG",
    entryPrice: "188.420",
    currentPrice: "188.180",
    pnl: "+$356.40",
    confidence: 76,
    lots: 0.3,
    strategy: "Mean Reversion",
  },
  {
    id: "position-3",
    pair: "USD/JPY",
    direction: "SHORT",
    entryPrice: "148.320",
    currentPrice: "148.284",
    pnl: "-$172.00",
    confidence: 71,
    lots: 0.4,
    strategy: "Breakout",
  },
  {
    id: "position-4",
    pair: "AUD/USD",
    direction: "LONG",
    entryPrice: "0.65348",
    currentPrice: "0.65180",
    pnl: "+$960.00",
    confidence: 88,
    lots: 0.6,
    strategy: "Momentum Fade",
  },
];

export const aiActivities: AiActivityItem[] = [
  {
    id: "activity-1",
    title: "Opened LONG EUR/USD",
    description: "82% confidence · Trend continuation",
    time: "2m",
    status: "success",
  },
  {
    id: "activity-2",
    title: "Closed AUD/CAD +$224",
    description: "Take-profit target reached",
    time: "18m",
    status: "success",
  },
  {
    id: "activity-3",
    title: "Rejected NZD/USD signal",
    description: "Confidence was below the 70% threshold",
    time: "23m",
    status: "rejected",
  },
  {
    id: "activity-4",
    title: "Model evaluation completed",
    description: "Candidate model remains in demo testing",
    time: "1h",
    status: "info",
  },
];

export const equityData: EquityPoint[] = [
  { date: "Jul 05", equity: 78200 },
  { date: "Jul 08", equity: 79400 },
  { date: "Jul 11", equity: 78850 },
  { date: "Jul 14", equity: 80100 },
  { date: "Jul 17", equity: 79500 },
  { date: "Jul 20", equity: 81700 },
  { date: "Jul 23", equity: 82600 },
  { date: "Jul 26", equity: 83500 },
  { date: "Jul 29", equity: 84250 },
  { date: "Aug 01", equity: 85100 },
  { date: "Aug 04", equity: 86234 },
];