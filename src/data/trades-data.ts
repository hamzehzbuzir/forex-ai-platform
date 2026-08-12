import type { Trade } from "@/types/trade";

export const trades: Trade[] = [
  {
    id: "trade-001",
    symbol: "EUR/USD",
    direction: "BUY",
    status: "OPEN",
    result: "RUNNING",

    lotSize: 0.5,

    entryPrice: 1.08612,
    currentPrice: 1.08742,

    stopLoss: 1.0835,
    takeProfit: 1.0915,

    pnl: 65,
    pnlPercentage: 1.2,

    confidence: 82,
    strategy: "Trend Continuation",

    openedAt: "2026-08-04T20:35:00",

    entryReasons: [
      "Bullish market structure",
      "Price above moving averages",
      "Momentum confirmation",
    ],

    modelVersion: "FX-AI v1.0",
  },

  {
    id: "trade-002",
    symbol: "GBP/JPY",
    direction: "BUY",
    status: "OPEN",
    result: "RUNNING",

    lotSize: 0.3,

    entryPrice: 188.42,
    currentPrice: 188.18,

    stopLoss: 187.85,
    takeProfit: 189.55,

    pnl: 356.4,
    pnlPercentage: 2.1,

    confidence: 76,
    strategy: "Mean Reversion",

    openedAt: "2026-08-04T18:20:00",

    entryReasons: [
      "Oversold market conditions",
      "Support level confirmation",
      "Positive momentum divergence",
    ],

    modelVersion: "FX-AI v1.0",
  },

  {
    id: "trade-003",
    symbol: "USD/JPY",
    direction: "SELL",
    status: "OPEN",
    result: "RUNNING",

    lotSize: 0.4,

    entryPrice: 148.32,
    currentPrice: 148.284,

    stopLoss: 148.75,
    takeProfit: 147.5,

    pnl: -172,
    pnlPercentage: -0.8,

    confidence: 71,
    strategy: "Breakout",

    openedAt: "2026-08-04T17:10:00",

    entryReasons: [
      "Bearish breakout detected",
      "Resistance rejection",
      "Volatility within permitted range",
    ],

    modelVersion: "FX-AI v1.0",
  },

  {
    id: "trade-004",
    symbol: "XAU/USD",
    direction: "BUY",
    status: "CLOSED",
    result: "WIN",

    lotSize: 0.2,

    entryPrice: 2391.4,
    exitPrice: 2401.6,

    stopLoss: 2384,
    takeProfit: 2401.5,

    pnl: 204,
    pnlPercentage: 2.6,

    confidence: 86,
    strategy: "Momentum Breakout",

    openedAt: "2026-08-03T14:15:00",
    closedAt: "2026-08-03T16:40:00",

    entryReasons: [
      "Strong bullish momentum",
      "Resistance breakout",
      "London and New York session overlap",
    ],

    resultReasons: [
      "Take-profit target reached",
      "Momentum remained strong",
      "Entry timing was effective",
    ],

    modelVersion: "FX-AI v1.0",
  },

  {
    id: "trade-005",
    symbol: "AUD/USD",
    direction: "SELL",
    status: "CLOSED",
    result: "LOSS",

    lotSize: 0.3,

    entryPrice: 0.6534,
    exitPrice: 0.6552,

    stopLoss: 0.655,
    takeProfit: 0.6498,

    pnl: -108,
    pnlPercentage: -1.1,

    confidence: 73,
    strategy: "Trend Reversal",

    openedAt: "2026-08-02T09:30:00",
    closedAt: "2026-08-02T11:05:00",

    entryReasons: [
      "Bearish reversal pattern",
      "Resistance zone detected",
      "Momentum started weakening",
    ],

    resultReasons: [
      "Stop-loss was triggered",
      "Market momentum reversed unexpectedly",
      "The reversal signal was premature",
    ],

    modelVersion: "FX-AI v1.0",
  },

  {
    id: "trade-006",
    symbol: "EUR/GBP",
    direction: "BUY",
    status: "CLOSED",
    result: "WIN",

    lotSize: 0.4,

    entryPrice: 0.8421,
    exitPrice: 0.8454,

    stopLoss: 0.8405,
    takeProfit: 0.8452,

    pnl: 132,
    pnlPercentage: 1.8,

    confidence: 79,
    strategy: "Support Bounce",

    openedAt: "2026-08-01T10:20:00",
    closedAt: "2026-08-01T13:45:00",

    entryReasons: [
      "Confirmed support level",
      "Bullish price rejection",
      "Favorable risk-to-reward ratio",
    ],

    resultReasons: [
      "Take-profit target reached",
      "Support level remained valid",
      "Positive market momentum",
    ],

    modelVersion: "FX-AI v1.0",
  },
];