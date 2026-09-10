"use client";

import { useLocalization } from "@/components/providers/localization-provider";

import { useState } from "react";

import {
  BrainCircuit,
  ChevronDown,
  ChevronUp,
  Clock3,
  ShieldAlert,
  Target,
  TrendingDown,
  TrendingUp,
} from "lucide-react";

import type { Trade } from "@/types/trade";

type TradeCardProps = {
  trade: Trade;
};

function formatTradeDate(date: string) {
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(date));
}

export default function TradeCard({ trade }: TradeCardProps) {
  const { t } = useLocalization();
  const [showDetails, setShowDetails] = useState(false);

  const isBuy = trade.direction === "BUY";
  const isProfit = trade.pnl >= 0;
  const isOpen = trade.status === "OPEN";

  const displayPrice =
    trade.currentPrice ?? trade.exitPrice ?? trade.entryPrice;

  const resultStyle = {
    WIN: "border-[#00d9b5]/30 bg-[#00d9b5]/10 text-[#00d9b5]",
    LOSS: "border-[#ff5263]/30 bg-[#ff5263]/10 text-[#ff5263]",
    BREAKEVEN: "border-[#ffad32]/30 bg-[#ffad32]/10 text-[#ffad32]",
    RUNNING: "border-[#4f8cff]/30 bg-[#4f8cff]/10 text-[#4f8cff]",
  }[trade.result];

  return (
    <article className="overflow-hidden rounded-[22px] border border-[#1d2c45] bg-[#0c1628]">
      <div className="p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <span
              className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl ${
                isBuy
                  ? "bg-[#00d9b5]/10 text-[#00d9b5]"
                  : "bg-[#ff5263]/10 text-[#ff5263]"
              }`}
            >
              {isBuy ? (
                <TrendingUp size={21} />
              ) : (
                <TrendingDown size={21} />
              )}
            </span>

            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-bold text-white">
                  {trade.symbol}
                </h2>

                <span
                  className={`rounded-full border px-2 py-1 text-[9px] font-bold ${resultStyle}`}
                >
                  {trade.result}
                </span>
              </div>

              <div className="mt-1.5 flex items-center gap-2">
                <span
                  className={`text-xs font-bold ${
                    isBuy ? "text-[#00d9b5]" : "text-[#ff5263]"
                  }`}
                >
                  {isBuy ? "▲ BUY" : "▼ SELL"}
                </span>

                <span className="text-[10px] text-[#8294af]">
                  {trade.lotSize} lots
                </span>
              </div>
            </div>
          </div>

          <div className="text-right">
            <p
              className={`text-lg font-bold ${
                isProfit ? "text-[#00d9b5]" : "text-[#ff5263]"
              }`}
            >
              {isProfit ? "+" : ""}${trade.pnl.toFixed(2)}
            </p>

            <p
              className={`mt-1 text-xs ${
                isProfit ? "text-[#00d9b5]" : "text-[#ff5263]"
              }`}
            >
              {isProfit ? "+" : ""}
              {trade.pnlPercentage.toFixed(2)}%
            </p>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-2">
          <div className="rounded-xl bg-[#091323] p-3">
            <p className="text-[9px] uppercase tracking-wide text-[#8294af]">
              Entry price
            </p>

            <p className="mt-1 text-sm font-semibold text-white">
              {trade.entryPrice}
            </p>
          </div>

          <div className="rounded-xl bg-[#091323] p-3">
            <p className="text-[9px] uppercase tracking-wide text-[#8294af]">
              {isOpen ? t("trade.currentPrice") : t("trade.exitPrice")}
            </p>

            <p className="mt-1 text-sm font-semibold text-white">
              {displayPrice}
            </p>
          </div>

          <div className="rounded-xl bg-[#091323] p-3">
            <div className="flex items-center gap-1.5 text-[#ff5263]">
              <ShieldAlert size={13} />

              <p className="text-[9px] uppercase tracking-wide">
                Stop loss
              </p>
            </div>

            <p className="mt-1 text-sm font-semibold text-white">
              {trade.stopLoss}
            </p>
          </div>

          <div className="rounded-xl bg-[#091323] p-3">
            <div className="flex items-center gap-1.5 text-[#00d9b5]">
              <Target size={13} />

              <p className="text-[9px] uppercase tracking-wide">
                Take profit
              </p>
            </div>

            <p className="mt-1 text-sm font-semibold text-white">
              {trade.takeProfit}
            </p>
          </div>
        </div>

        <div className="mt-4 rounded-2xl border border-[#1d2c45] bg-[#091323] p-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <BrainCircuit size={16} className="text-[#00d9b5]" />

              <p className="text-xs font-semibold text-white">
                AI confidence
              </p>
            </div>

            <span
              className={`text-sm font-bold ${
                trade.confidence >= 80
                  ? "text-[#00d9b5]"
                  : "text-[#ffad32]"
              }`}
            >
              {trade.confidence}%
            </span>
          </div>

          <div className="mt-3 h-2 overflow-hidden rounded-full bg-[#1d2c45]">
            <div
              className={`h-full rounded-full ${
                trade.confidence >= 80
                  ? "bg-[#00d9b5]"
                  : "bg-[#ffad32]"
              }`}
              style={{
                width: `${trade.confidence}%`,
              }}
            />
          </div>

          <p className="mt-2 text-[10px] leading-4 text-[#8294af]">
            AI confidence score only. It is not a guaranteed win rate.
          </p>
        </div>

        <div className="mt-4 flex items-center justify-between border-t border-[#1d2c45] pt-4">
          <div className="flex min-w-0 items-center gap-2 text-[#8294af]">
            <Clock3 size={14} className="shrink-0" />

            <span className="truncate text-[10px]">
              Opened {formatTradeDate(trade.openedAt)}
            </span>
          </div>

          <button
            type="button"
            onClick={() => setShowDetails((current) => !current)}
            className="ml-3 flex shrink-0 items-center gap-1 text-xs font-semibold text-[#4f8cff]"
          >
            {showDetails ? t("trade.hideDetails") : t("trade.viewDetails")}

            {showDetails ? (
              <ChevronUp size={15} />
            ) : (
              <ChevronDown size={15} />
            )}
          </button>
        </div>
      </div>

      {showDetails && (
        <div className="border-t border-[#1d2c45] bg-[#091323] p-4">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wide text-[#8294af]">
              Strategy
            </p>

            <p className="mt-1 text-sm font-semibold text-[#4f8cff]">
              {trade.strategy}
            </p>
          </div>

          <div className="mt-4">
            <p className="text-[10px] font-semibold uppercase tracking-wide text-[#8294af]">
              Why the AI entered this trade
            </p>

            <div className="mt-2 space-y-2">
              {trade.entryReasons.map((reason) => (
                <div
                  key={reason}
                  className="flex items-start gap-2 text-xs leading-5 text-[#b7c3d4]"
                >
                  <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#00d9b5]" />
                  <span>{reason}</span>
                </div>
              ))}
            </div>
          </div>

          {trade.resultReasons?.length ? (
            <div className="mt-4">
              <p className="text-[10px] font-semibold uppercase tracking-wide text-[#8294af]">
                Completed trade analysis
              </p>

              <div className="mt-2 space-y-2">
                {trade.resultReasons.map((reason) => (
                  <div
                    key={reason}
                    className="flex items-start gap-2 text-xs leading-5 text-[#b7c3d4]"
                  >
                    <span
                      className={`mt-2 h-1.5 w-1.5 shrink-0 rounded-full ${
                        trade.result === "WIN"
                          ? "bg-[#00d9b5]"
                          : "bg-[#ff5263]"
                      }`}
                    />

                    <span>{reason}</span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          <div className="mt-4 grid grid-cols-2 gap-2">
            <div className="rounded-xl border border-[#1d2c45] bg-[#0c1628] p-3">
              <p className="text-[9px] uppercase text-[#8294af]">
                Model version
              </p>

              <p className="mt-1 text-xs font-semibold">
                {trade.modelVersion}
              </p>
            </div>

            <div className="rounded-xl border border-[#1d2c45] bg-[#0c1628] p-3">
              <p className="text-[9px] uppercase text-[#8294af]">
                Trade status
              </p>

              <p
                className={`mt-1 text-xs font-semibold ${
                  isOpen ? "text-[#4f8cff]" : "text-[#8294af]"
                }`}
              >
                {trade.status}
              </p>
            </div>
          </div>

          {trade.closedAt && (
            <p className="mt-4 text-[10px] text-[#8294af]">
              Closed {formatTradeDate(trade.closedAt)}
            </p>
          )}
        </div>
      )}
    </article>
  );
}