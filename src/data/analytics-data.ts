import type {
  AnalyticsSummary,
  DailyPerformance,
  SessionPerformance,
  StrategyPerformance,
} from "@/types/analytics";

export const analyticsSummary: AnalyticsSummary = {
  totalTrades: 80,
  winningTrades: 59,
  losingTrades: 21,
  winRate: 73.8,
  netProfit: 8034.18,
  profitFactor: 2.14,
  averageWin: 284.6,
  averageLoss: -121.4,
  maxDrawdown: -4.2,
  sharpeRatio: 1.84,
};

export const strategyPerformance: StrategyPerformance[] = [
  {
    id: "strategy-1",
    strategy: "Trend Continuation",
    trades: 24,
    wins: 19,
    losses: 5,
    winRate: 79.2,
    netPnl: 2840,
    profitFactor: 2.62,
  },
  {
    id: "strategy-2",
    strategy: "Momentum Breakout",
    trades: 18,
    wins: 14,
    losses: 4,
    winRate: 77.8,
    netPnl: 2210,
    profitFactor: 2.38,
  },
  {
    id: "strategy-3",
    strategy: "Mean Reversion",
    trades: 16,
    wins: 11,
    losses: 5,
    winRate: 68.8,
    netPnl: 1265,
    profitFactor: 1.76,
  },
  {
    id: "strategy-4",
    strategy: "Support Bounce",
    trades: 12,
    wins: 9,
    losses: 3,
    winRate: 75,
    netPnl: 1089,
    profitFactor: 2.04,
  },
  {
    id: "strategy-5",
    strategy: "Trend Reversal",
    trades: 10,
    wins: 6,
    losses: 4,
    winRate: 60,
    netPnl: 630,
    profitFactor: 1.32,
  },
];

export const sessionPerformance: SessionPerformance[] = [
  {
    session: "London",
    trades: 30,
    winRate: 80,
    netPnl: 3480,
  },
  {
    session: "New York",
    trades: 27,
    winRate: 74.1,
    netPnl: 2795,
  },
  {
    session: "London / New York",
    trades: 15,
    winRate: 73.3,
    netPnl: 1520,
  },
  {
    session: "Asian",
    trades: 8,
    winRate: 50,
    netPnl: 239,
  },
];

export const dailyPerformance: DailyPerformance[] = [
  {
    date: "Jul 29",
    pnl: -420,
    equity: 78200,
  },
  {
    date: "Jul 30",
    pnl: 860,
    equity: 79060,
  },
  {
    date: "Jul 31",
    pnl: 1320,
    equity: 80380,
  },
  {
    date: "Aug 01",
    pnl: -210,
    equity: 80170,
  },
  {
    date: "Aug 02",
    pnl: 640,
    equity: 80810,
  },
  {
    date: "Aug 03",
    pnl: -95,
    equity: 80715,
  },
  {
    date: "Aug 04",
    pnl: 2847,
    equity: 83562,
  },
];