"use client";

import { useState } from "react";

import {
  CircleDollarSign,
  Clock3,
  History,
  ListChecks,
  RefreshCw,
  TrendingUp,
} from "lucide-react";

import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { useMt5ClosedTrades } from "@/hooks/use-mt5-closed-trades";
import { useMt5Positions } from "@/hooks/use-mt5-positions";
import type {
  MT5ClosedTrade,
  MT5Position,
} from "@/lib/forex-api";


function formatMoney(
  value: number | null,
  currency: string | null,
) {
  if (value === null) return "?";

  try {
    if (currency) {
      return new Intl.NumberFormat(undefined, {
        style: "currency",
        currency,
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(value);
    }
  } catch {
    // Fallback below.
  }

  return new Intl.NumberFormat(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}


function formatNumber(
  value: number | null,
  digits = 5,
) {
  if (value === null) return "?";

  return value.toLocaleString(undefined, {
    maximumFractionDigits: digits,
  });
}


function formatDate(value: string) {
  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return date.toLocaleString();
}


function PositionCard({
  position,
  currency,
}: {
  position: MT5Position;
  currency: string | null;
}) {
  const isBuy = position.side === "BUY";

  const profitClass =
    position.profit > 0
      ? "text-[#00d9b5]"
      : position.profit < 0
        ? "text-[#ff5263]"
        : "text-white";

  return (
    <article className="rounded-[20px] border border-[#1d2c45] bg-[#091323] p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                isBuy
                  ? "bg-[#00d9b5]"
                  : "bg-[#ff5263]"
              }`}
            />

            <h3 className="font-bold text-white">
              {position.symbol}
            </h3>
          </div>

          <p
            className={`mt-1 text-xs font-bold ${
              isBuy
                ? "text-[#00d9b5]"
                : "text-[#ff5263]"
            }`}
          >
            {position.side} ? {position.volume} lot
          </p>
        </div>

        <div className="text-right">
          <p className={`font-bold ${profitClass}`}>
            {formatMoney(
              position.profit,
              currency,
            )}
          </p>

          <p className="mt-1 text-[10px] text-[#8294af]">
            Floating P/L
          </p>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2">
        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            Entry
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(position.entry_price)}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            Current
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(position.current_price)}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            Stop Loss
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(position.stop_loss)}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            Take Profit
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(position.take_profit)}
          </p>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between border-t border-[#1d2c45] pt-3">
        <div>
          <p className="text-[9px] uppercase text-[#8294af]">
            Ticket
          </p>

          <p className="mt-1 text-[11px] font-semibold">
            #{position.ticket}
          </p>
        </div>

        <div className="text-right">
          <p className="text-[9px] uppercase text-[#8294af]">
            Opened
          </p>

          <p className="mt-1 text-[10px] text-[#8294af]">
            {formatDate(position.opened_at)}
          </p>
        </div>
      </div>
    </article>
  );
}


function ClosedTradeCard({
  trade,
  currency,
}: {
  trade: MT5ClosedTrade;
  currency: string | null;
}) {
  const { t } = useLocalization();

  const [showDetails, setShowDetails] = useState(false);

  const isBuy = trade.side === "BUY";

  const hasAiData = Boolean(
    trade.strategy ||
      trade.entry_reason ||
      trade.why_win ||
      trade.why_loss ||
      trade.exit_reason ||
      trade.ai_lesson ||
      trade.stop_loss !== null ||
      trade.take_profit !== null ||
      (trade.management_actions &&
        trade.management_actions.length > 0),
  );

  const result =
    trade.net_profit > 0
      ? "WIN"
      : trade.net_profit < 0
        ? "LOSS"
        : "BREAK EVEN";

  const profitClass =
    trade.net_profit > 0
      ? "text-[#00d9b5]"
      : trade.net_profit < 0
        ? "text-[#ff5263]"
        : "text-[#8294af]";

  return (
    <article className="rounded-[20px] border border-[#1d2c45] bg-[#091323] p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                isBuy
                  ? "bg-[#00d9b5]"
                  : "bg-[#ff5263]"
              }`}
            />

            <h3 className="font-bold text-white">
              {trade.symbol}
            </h3>
          </div>

          <p className="mt-1 text-xs text-[#8294af]">
            {trade.side} ? {trade.volume} lot
          </p>
        </div>

        <div className="text-right">
          <p className={`font-bold ${profitClass}`}>
            {formatMoney(
              trade.net_profit,
              currency,
            )}
          </p>

          <p className={`mt-1 text-[10px] font-bold ${profitClass}`}>
            {result}
          </p>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2">
        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            Avg Entry
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(
              trade.average_entry_price,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            Avg Exit
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(
              trade.average_exit_price,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            Gross P/L
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatMoney(
              trade.gross_profit,
              currency,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            Net P/L
          </p>

          <p className={`mt-1 text-xs font-bold ${profitClass}`}>
            {formatMoney(
              trade.net_profit,
              currency,
            )}
          </p>
        </div>
      </div>

      <div className="mt-3 border-t border-[#1d2c45] pt-3">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="text-[9px] uppercase text-[#8294af]">
              Opened
            </p>

            <p className="mt-1 text-[10px] text-[#8294af]">
              {formatDate(trade.opened_at)}
            </p>
          </div>

          <div className="text-right">
            <p className="text-[9px] uppercase text-[#8294af]">
              Closed
            </p>

            <p className="mt-1 text-[10px] text-[#8294af]">
              {formatDate(trade.closed_at)}
            </p>
          </div>
        </div>
      </div>

      {hasAiData && (
        <div className="mt-3 border-t border-[#1d2c45] pt-3">
          <button
            type="button"
            onClick={() => setShowDetails((value) => !value)}
            className="w-full rounded-lg border border-[#1d2c45] bg-[#0c1628] py-2 text-[11px] font-semibold text-[#00d9b5]"
          >
            {showDetails
              ? t("trades.hideDetails")
              : t("trades.viewDetails")}
          </button>

          {showDetails && (
            <div className="mt-3 space-y-3">
              {(trade.strategy ||
                trade.stop_loss !== null ||
                trade.take_profit !== null ||
                trade.risk_percent !== null) && (
                <div className="grid grid-cols-2 gap-2">
                  {trade.strategy && (
                    <div className="rounded-xl bg-[#0c1628] p-3">
                      <p className="text-[9px] uppercase text-[#8294af]">
                        {t("trades.strategy")}
                      </p>
                      <p className="mt-1 text-xs font-semibold">
                        {trade.strategy}
                      </p>
                    </div>
                  )}

                  {trade.stop_loss !== null && (
                    <div className="rounded-xl bg-[#0c1628] p-3">
                      <p className="text-[9px] uppercase text-[#8294af]">
                        {t("trades.stopLoss")}
                      </p>
                      <p className="mt-1 text-xs font-semibold">
                        {formatNumber(trade.stop_loss)}
                      </p>
                    </div>
                  )}

                  {trade.take_profit !== null && (
                    <div className="rounded-xl bg-[#0c1628] p-3">
                      <p className="text-[9px] uppercase text-[#8294af]">
                        {t("trades.takeProfit")}
                      </p>
                      <p className="mt-1 text-xs font-semibold">
                        {formatNumber(trade.take_profit)}
                      </p>
                    </div>
                  )}

                  {trade.risk_percent !== null && (
                    <div className="rounded-xl bg-[#0c1628] p-3">
                      <p className="text-[9px] uppercase text-[#8294af]">
                        {t("trades.riskPercent")}
                      </p>
                      <p className="mt-1 text-xs font-semibold">
                        {trade.risk_percent}%
                      </p>
                    </div>
                  )}
                </div>
              )}

              {trade.entry_reason && (
                <div className="rounded-xl bg-[#0c1628] p-3">
                  <p className="text-[9px] uppercase text-[#8294af]">
                    {t("trades.whyEntered")}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-[#c7d2e3]">
                    {trade.entry_reason}
                  </p>
                </div>
              )}

              {trade.why_win && (
                <div className="rounded-xl bg-[#0c1628] p-3">
                  <p className="text-[9px] uppercase text-[#00d9b5]">
                    {t("trades.whyWin")}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-[#c7d2e3]">
                    {trade.why_win}
                  </p>
                </div>
              )}

              {trade.why_loss && (
                <div className="rounded-xl bg-[#0c1628] p-3">
                  <p className="text-[9px] uppercase text-[#ff5263]">
                    {t("trades.whyLoss")}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-[#c7d2e3]">
                    {trade.why_loss}
                  </p>
                </div>
              )}

              {trade.exit_reason && (
                <div className="rounded-xl bg-[#0c1628] p-3">
                  <p className="text-[9px] uppercase text-[#8294af]">
                    {t("trades.exitReason")}
                  </p>
                  <p className="mt-1 text-xs font-semibold">
                    {trade.exit_reason}
                  </p>
                </div>
              )}

              {trade.ai_lesson && (
                <div className="rounded-xl bg-[#0c1628] p-3">
                  <p className="text-[9px] uppercase text-[#8294af]">
                    {t("trades.aiLesson")}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-[#c7d2e3]">
                    {trade.ai_lesson}
                  </p>
                </div>
              )}

              {trade.management_actions &&
                trade.management_actions.length > 0 && (
                  <div className="rounded-xl bg-[#0c1628] p-3">
                    <p className="text-[9px] uppercase text-[#8294af]">
                      {t("trades.managementActions")}
                    </p>

                    <ul className="mt-1 space-y-1">
                      {trade.management_actions.map(
                        (action, index) => (
                          <li
                            key={`${action.action}-${index}`}
                            className="text-xs text-[#c7d2e3]"
                          >
                            {t(
                              `trades.managementAction.${action.action}`,
                            ) || action.action}
                            <span className="ml-1 text-[10px] text-[#8294af]">
                              ({formatDate(action.at)})
                            </span>
                          </li>
                        ),
                      )}
                    </ul>
                  </div>
                )}
            </div>
          )}
        </div>
      )}
    </article>
  );
}


export default function TradesPageClient() {
  const { t } = useLocalization();
  const { selectedAccount } =
    useSelectedAccount();

  const {
    positions,
    count: openCount,
    lastSyncedAt: positionSyncAt,
    isLoading: positionsLoading,
    error: positionsError,
    refreshPositions,
  } = useMt5Positions(
    selectedAccount?.id,
  );

  const {
    trades,
    count: closedCount,
    isLoading: tradesLoading,
    error: tradesError,
    refreshTrades,
  } = useMt5ClosedTrades(
    selectedAccount?.id,
  );

  const currency =
    selectedAccount?.currency ?? null;

  const floatingProfit =
    positions.reduce(
      (total, position) =>
        total + position.profit,
      0,
    );

  const refreshAll = async () => {
    await Promise.all([
      refreshPositions(),
      refreshTrades(),
    ]);
  };

  const isLoading =
    positionsLoading || tradesLoading;

  return (
    <section className="px-4 pb-8 pt-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">
            Trades
          </h1>

          <p className="mt-1 text-sm text-[#8294af]">
            Real MT5 positions and reconstructed trade history.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void refreshAll()}
          disabled={!selectedAccount || isLoading}
          className="flex h-10 w-10 items-center justify-center rounded-xl border border-[#1d2c45] bg-[#0c1628] text-[#8294af] disabled:opacity-40"
          aria-label={t("trade.refresh")}
        >
          <RefreshCw
            size={17}
            className={
              isLoading
                ? "animate-spin"
                : ""
            }
          />
        </button>
      </div>

      <div className="mt-5 grid grid-cols-2 gap-3">

        <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4">
          <TrendingUp
            size={17}
            className={
              floatingProfit >= 0
                ? "text-[#00d9b5]"
                : "text-[#ff5263]"
            }
          />

          <p className="mt-3 text-[10px] uppercase text-[#8294af]">
            Open P/L
          </p>

          <p
            className={`mt-1 text-xl font-bold ${
              floatingProfit > 0
                ? "text-[#00d9b5]"
                : floatingProfit < 0
                  ? "text-[#ff5263]"
                  : "text-white"
            }`}
          >
            {formatMoney(
              floatingProfit,
              currency,
            )}
          </p>
        </article>

        <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4">
          <CircleDollarSign
            size={17}
            className="text-[#4f8cff]"
          />

          <p className="mt-3 text-[10px] uppercase text-[#8294af]">
            Open Positions
          </p>

          <p className="mt-1 text-xl font-bold text-[#4f8cff]">
            {openCount}
          </p>
        </article>

        <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4">
          <ListChecks
            size={17}
            className="text-[#ffad32]"
          />

          <p className="mt-3 text-[10px] uppercase text-[#8294af]">
            Pending Orders
          </p>

          <p className="mt-1 text-xl font-bold text-[#ffad32]">
            {selectedAccount?.orders_count ?? "?"}
          </p>
        </article>

        <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4">
          <History
            size={17}
            className="text-[#8294af]"
          />

          <p className="mt-3 text-[10px] uppercase text-[#8294af]">
            Closed Trades
          </p>

          <p className="mt-1 text-xl font-bold text-white">
            {closedCount}
          </p>
        </article>

      </div>

      {(positionsError || tradesError) && (
        <div className="mt-5 rounded-2xl border border-[#ff5263]/30 bg-[#ff5263]/10 p-4 text-sm text-[#ff8b96]">
          {positionsError || tradesError}
        </div>
      )}

      <div className="mt-5 rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
        <div className="flex items-center justify-between">
          <h2 className="font-bold text-white">
            Open Positions
          </h2>

          <span className="rounded-full bg-[#00d9b5]/10 px-2.5 py-1 text-[10px] font-bold text-[#00d9b5]">
            {openCount} OPEN
          </span>
        </div>

        {positionsLoading ? (
          <div className="py-10 text-center text-sm text-[#8294af]">
            Loading real MT5 positions...
          </div>
        ) : positions.length === 0 ? (
          <div className="mt-4 rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] p-6 text-center">
            <CircleDollarSign
              size={28}
              className="mx-auto text-[#4f8cff]"
            />

            <p className="mt-3 text-sm font-semibold text-white">
              No open positions
            </p>

            <p className="mt-1 text-xs leading-5 text-[#8294af]">
              Latest real MT5 snapshot contains 0 open positions.
            </p>
          </div>
        ) : (
          <div className="mt-4 space-y-3">
            {positions.map(
              (position) => (
                <PositionCard
                  key={position.ticket}
                  position={position}
                  currency={currency}
                />
              ),
            )}
          </div>
        )}

        <div className="mt-4 flex items-center gap-2 border-t border-[#1d2c45] pt-3 text-[10px] text-[#8294af]">
          <Clock3 size={12} />

          <span>
            Last MT5 sync:{" "}
            {positionSyncAt
              ? new Date(
                  positionSyncAt,
                ).toLocaleString()
              : t("trade.notSynced")}
          </span>
        </div>
      </div>

      <div className="mt-5 rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">

        <div className="flex items-center justify-between">
          <div>
            <h2 className="font-bold text-white">
              Closed Trade History
            </h2>

            <p className="mt-1 text-xs text-[#8294af]">
              Reconstructed from real MT5 execution deals.
            </p>
          </div>

          <span className="rounded-full bg-[#4f8cff]/10 px-2.5 py-1 text-[10px] font-bold text-[#4f8cff]">
            {closedCount} CLOSED
          </span>
        </div>

        {tradesLoading ? (
          <div className="py-10 text-center text-sm text-[#8294af]">
            Loading real MT5 trade history...
          </div>
        ) : trades.length === 0 ? (
          <div className="mt-4 rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] p-6 text-center">
            <History
              size={28}
              className="mx-auto text-[#4f8cff]"
            />

            <p className="mt-3 text-sm font-semibold text-white">
              No closed trades
            </p>

            <p className="mt-1 text-xs leading-5 text-[#8294af]">
              The selected MT5 account currently has no reconstructed closed trades.
            </p>
          </div>
        ) : (
          <div className="mt-4 space-y-3">
            {trades.map(
              (trade, index) => (
                <ClosedTradeCard
                  key={`${trade.position_id}-${trade.closed_at}-${index}`}
                  trade={trade}
                  currency={currency}
                />
              ),
            )}
          </div>
        )}

      </div>
    </section>
  );
}
