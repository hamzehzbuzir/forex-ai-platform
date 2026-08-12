export type StrategyPerformance = {
  id: string;
  strategy: string;
  trades: number;
  wins: number;
  losses: number;
  winRate: number;
  netPnl: number;
  profitFactor: number;
};

export type SessionPerformance = {
  session: string;
  trades: number;
  winRate: number;
  netPnl: number;
};

export type DailyPerformance = {
  date: string;
  pnl: number;
  equity: number;
};

export type AnalyticsSummary = {
  totalTrades: number;
  winningTrades: number;
  losingTrades: number;
  winRate: number;
  netProfit: number;
  profitFactor: number;
  averageWin: number;
  averageLoss: number;
  maxDrawdown: number;
  sharpeRatio: number;
};