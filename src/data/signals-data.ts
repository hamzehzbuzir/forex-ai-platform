import type { AiSignal } from "@/types/signal";

export const aiSignals: AiSignal[] = [
  {
    id: "signal-001",

    symbol: "EUR/USD",
    direction: "BUY",

    confidence: 82,
    decision: "APPROVED",
    executionStatus: "EXECUTED",

    entryPrice: 1.08612,
    stopLoss: 1.0835,
    takeProfit: 1.0915,
    riskRewardRatio: 2.1,

    strategy: "Trend Continuation",
    marketSession: "London",
    marketRegime: "Bullish Trend",

    reasons: [
      "Price is trading above the main moving averages",
      "Bullish market structure is confirmed",
      "Momentum indicators support continuation",
      "Spread is within the permitted range",
    ],

    rejectionReasons: [],

    riskChecks: [
      {
        id: "risk-001",
        label: "Minimum confidence",
        passed: true,
        details: "82% confidence exceeds the 70% threshold",
      },
      {
        id: "risk-002",
        label: "Daily loss limit",
        passed: true,
        details: "Daily account loss remains within the allowed limit",
      },
      {
        id: "risk-003",
        label: "Spread protection",
        passed: true,
        details: "Current spread is acceptable",
      },
      {
        id: "risk-004",
        label: "Maximum open positions",
        passed: true,
        details: "Account has capacity for another position",
      },
    ],

    modelVersion: "FX-AI v1.0",
    createdAt: "2026-08-04T21:35:00",
  },

  {
    id: "signal-002",

    symbol: "GBP/JPY",
    direction: "SELL",

    confidence: 76,
    decision: "APPROVED",
    executionStatus: "PENDING",

    entryPrice: 188.18,
    stopLoss: 188.82,
    takeProfit: 186.9,
    riskRewardRatio: 2,

    strategy: "Resistance Rejection",
    marketSession: "New York",
    marketRegime: "Bearish Reversal",

    reasons: [
      "Price rejected a major resistance zone",
      "Bearish divergence was detected",
      "Volatility is suitable for the selected strategy",
    ],

    rejectionReasons: [],

    riskChecks: [
      {
        id: "risk-005",
        label: "Minimum confidence",
        passed: true,
        details: "76% confidence exceeds the required threshold",
      },
      {
        id: "risk-006",
        label: "Currency exposure",
        passed: true,
        details: "JPY exposure remains within the configured limit",
      },
      {
        id: "risk-007",
        label: "Execution spread",
        passed: true,
        details: "Waiting for an acceptable entry spread",
      },
    ],

    modelVersion: "FX-AI v1.0",
    createdAt: "2026-08-04T21:10:00",
  },

  {
    id: "signal-003",

    symbol: "NZD/USD",
    direction: "BUY",

    confidence: 64,
    decision: "REJECTED",
    executionStatus: "NOT_EXECUTED",

    strategy: "Support Bounce",
    marketSession: "Asian",
    marketRegime: "Range",

    reasons: [
      "Price reacted positively from a support zone",
      "Short-term momentum began improving",
    ],

    rejectionReasons: [
      "AI confidence is below the required 70% threshold",
      "Market momentum confirmation is weak",
    ],

    riskChecks: [
      {
        id: "risk-008",
        label: "Minimum confidence",
        passed: false,
        details: "64% confidence is below the 70% threshold",
      },
      {
        id: "risk-009",
        label: "Risk-to-reward ratio",
        passed: true,
        details: "Proposed risk-to-reward ratio is acceptable",
      },
      {
        id: "risk-010",
        label: "Spread protection",
        passed: true,
        details: "Spread is within the permitted range",
      },
    ],

    modelVersion: "FX-AI v1.0",
    createdAt: "2026-08-04T20:47:00",
  },

  {
    id: "signal-004",

    symbol: "XAU/USD",
    direction: "BUY",

    confidence: 88,
    decision: "REJECTED",
    executionStatus: "NOT_EXECUTED",

    entryPrice: 2401.6,
    stopLoss: 2391.2,
    takeProfit: 2422.4,
    riskRewardRatio: 2,

    strategy: "Momentum Breakout",
    marketSession: "London / New York",
    marketRegime: "High Volatility",

    reasons: [
      "Strong bullish momentum was detected",
      "Price broke above an important resistance level",
      "AI confidence exceeded the configured threshold",
    ],

    rejectionReasons: [
      "Current spread exceeds the maximum permitted value",
      "High-impact economic news is approaching",
    ],

    riskChecks: [
      {
        id: "risk-011",
        label: "Minimum confidence",
        passed: true,
        details: "88% confidence exceeds the 70% threshold",
      },
      {
        id: "risk-012",
        label: "Spread protection",
        passed: false,
        details: "Gold spread is above the configured maximum",
      },
      {
        id: "risk-013",
        label: "Economic news filter",
        passed: false,
        details: "A high-impact USD event is approaching",
      },
      {
        id: "risk-014",
        label: "Daily loss limit",
        passed: true,
        details: "Account remains within the daily risk limit",
      },
    ],

    modelVersion: "FX-AI v1.0",
    createdAt: "2026-08-04T19:55:00",
  },

  {
    id: "signal-005",

    symbol: "USD/CAD",
    direction: "SELL",

    confidence: 79,
    decision: "APPROVED",
    executionStatus: "EXECUTED",

    entryPrice: 1.3745,
    stopLoss: 1.3782,
    takeProfit: 1.3671,
    riskRewardRatio: 2,

    strategy: "Breakout Retest",
    marketSession: "New York",
    marketRegime: "Bearish Trend",

    reasons: [
      "Bearish breakout was confirmed",
      "Price completed a successful retest",
      "Selling momentum remains strong",
    ],

    rejectionReasons: [],

    riskChecks: [
      {
        id: "risk-015",
        label: "Minimum confidence",
        passed: true,
        details: "79% confidence exceeds the required threshold",
      },
      {
        id: "risk-016",
        label: "Maximum drawdown",
        passed: true,
        details: "Current drawdown is within the safe range",
      },
      {
        id: "risk-017",
        label: "Correlated positions",
        passed: true,
        details: "No excessive correlated exposure detected",
      },
    ],

    modelVersion: "FX-AI v1.0",
    createdAt: "2026-08-04T18:30:00",
  },

  {
    id: "signal-006",

    symbol: "EUR/GBP",
    direction: "HOLD",

    confidence: 58,
    decision: "REJECTED",
    executionStatus: "NOT_EXECUTED",

    strategy: "Market Regime Filter",
    marketSession: "London",
    marketRegime: "Low Volatility Range",

    reasons: [
      "No clear directional market structure",
      "Price is consolidating inside a narrow range",
    ],

    rejectionReasons: [
      "Confidence is below the minimum threshold",
      "Risk-to-reward conditions are not favorable",
      "The AI selected HOLD instead of opening a trade",
    ],

    riskChecks: [
      {
        id: "risk-018",
        label: "Minimum confidence",
        passed: false,
        details: "58% confidence is below the 70% threshold",
      },
      {
        id: "risk-019",
        label: "Risk-to-reward ratio",
        passed: false,
        details: "No suitable stop-loss and take-profit structure found",
      },
      {
        id: "risk-020",
        label: "Market regime",
        passed: false,
        details: "Market conditions are not suitable for execution",
      },
    ],

    modelVersion: "FX-AI v1.0",
    createdAt: "2026-08-04T17:45:00",
  },
];