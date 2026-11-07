"use client";

import { useState } from "react";

import {
  AlertTriangle,
  CircleDollarSign,
  Clock3,
  History,
  ListChecks,
  RefreshCw,
  TrendingUp,
} from "lucide-react";

import { NoAccountState } from "@/components/accounts/AccountSetup";
import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { useMt5ClosedTrades } from "@/hooks/use-mt5-closed-trades";
import { useMt5ConnectAvailability } from "@/hooks/use-mt5-connect-availability";
import { useMt5Positions } from "@/hooks/use-mt5-positions";
import type {
  MT5ClosedTrade,
  MT5Position,
  TradingMode,
} from "@/lib/forex-api";
import {
  formatRelativeTime,
  formatSyncTime,
  getAccountFreshness,
  useNow,
} from "@/lib/freshness";


function formatMoney(
  value: number | null,
  currency: string | null,
) {
  if (value === null) return "—";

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
  if (value === null) return "—";

  return value.toLocaleString(undefined, {
    maximumFractionDigits: digits,
  });
}


// Same formatting as the dashboard: the app language (not the browser
// locale), Latin digits, and naive backend timestamps read as UTC.
function formatTradeTime(
  value: string,
  locale: string,
  now: number,
) {
  return formatSyncTime(value, locale, now) || value;
}


function profitTextClass(
  value: number,
  zeroClass = "text-white",
) {
  if (value > 0) return "text-[#00d9b5]";
  if (value < 0) return "text-[#ff5263]";
  return zeroClass;
}


// Turns a backend code such as REVERSAL_VOLATILITY_SPIKE into
// "Reversal volatility spike" for codes that have no translation yet.
function humaniseCode(code: string) {
  const text = code
    .replace(/_/g, " ")
    .trim()
    .toLowerCase();

  if (!text) return code;

  return text.charAt(0).toUpperCase() + text.slice(1);
}


function managementActionLabel(
  t: (key: string) => string,
  action: string,
) {
  const key = `trades.managementAction.${action}`;
  const label = t(key);

  // translate() returns the key itself when no translation exists.
  return label === key
    ? humaniseCode(action)
    : label;
}


export function AccountModeTag({
  mode,
}: {
  mode: TradingMode;
}) {
  const { t } = useLocalization();

  const isLive = mode === "LIVE";

  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-[9px] font-bold uppercase tracking-[0.08em] ${
        isLive
          ? "border-[#ff5263]/40 bg-[#ff5263]/10 text-[#ff8b96]"
          : "border-[#ffad32]/40 bg-[#ffad32]/10 text-[#ffad32]"
      }`}
    >
      {isLive
        ? t("trades.accountTag.LIVE")
        : t("trades.accountTag.DEMO")}
    </span>
  );
}


function PositionCard({
  position,
  currency,
  now,
}: {
  position: MT5Position;
  currency: string | null;
  now: number;
}) {
  const { t, locale } = useLocalization();

  const isBuy = position.side === "BUY";

  // MT5 reports price P/L and accrued swap separately. Swap is the carry
  // edge on multi-day positions, so the headline P/L includes it.
  const openProfit =
    position.profit + position.swap;

  const profitClass =
    profitTextClass(openProfit);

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
            {position.side} · {position.volume} {t("trades.lot")}
          </p>
        </div>

        <div className="text-right">
          <p className={`font-bold ${profitClass}`}>
            {formatMoney(
              openProfit,
              currency,
            )}
          </p>

          <p className="mt-1 text-[10px] text-[#8294af]">
            {t("trades.openPlInclSwap")}
          </p>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2">
        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.entry")}
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(position.entry_price)}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trade.currentPrice")}
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(position.current_price)}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.stopLoss")}
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(position.stop_loss)}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.takeProfit")}
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(position.take_profit)}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.pricePl")}
          </p>

          <p
            className={`mt-1 text-xs font-semibold ${profitTextClass(position.profit)}`}
          >
            {formatMoney(
              position.profit,
              currency,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.swap")}
          </p>

          <p
            className={`mt-1 text-xs font-semibold ${profitTextClass(position.swap)}`}
          >
            {formatMoney(
              position.swap,
              currency,
            )}
          </p>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between border-t border-[#1d2c45] pt-3">
        <div>
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.ticket")}
          </p>

          <p className="mt-1 text-[11px] font-semibold">
            #{position.ticket}
          </p>
        </div>

        <div className="text-right">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.opened")}
          </p>

          <p className="mt-1 text-[10px] text-[#8294af]">
            {formatTradeTime(position.opened_at, locale, now)}
          </p>
        </div>
      </div>
    </article>
  );
}


function ClosedTradeCard({
  trade,
  currency,
  now,
}: {
  trade: MT5ClosedTrade;
  currency: string | null;
  now: number;
}) {
  const { t, locale } = useLocalization();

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
      ? t("trades.result.WIN")
      : trade.net_profit < 0
        ? t("trades.result.LOSS")
        : t("trades.result.BREAK_EVEN");

  const profitClass =
    profitTextClass(
      trade.net_profit,
      "text-[#8294af]",
    );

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
            {trade.side} · {trade.volume} {t("trades.lot")}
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
            {t("trades.avgEntry")}
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(
              trade.average_entry_price,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.avgExit")}
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatNumber(
              trade.average_exit_price,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.grossPl")}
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
            {t("trades.netPl")}
          </p>

          <p className={`mt-1 text-xs font-bold ${profitClass}`}>
            {formatMoney(
              trade.net_profit,
              currency,
            )}
          </p>
        </div>
      </div>

      {/* Net P/L = gross P/L + commission + swap + fee. */}
      <div className="mt-2 grid grid-cols-3 gap-2">
        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.commission")}
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatMoney(
              trade.commission,
              currency,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.swap")}
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatMoney(
              trade.swap,
              currency,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#0c1628] p-3">
          <p className="text-[9px] uppercase text-[#8294af]">
            {t("trades.fee")}
          </p>

          <p className="mt-1 text-xs font-semibold">
            {formatMoney(
              trade.fee,
              currency,
            )}
          </p>
        </div>
      </div>

      <div className="mt-3 border-t border-[#1d2c45] pt-3">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="text-[9px] uppercase text-[#8294af]">
              {t("trades.opened")}
            </p>

            <p className="mt-1 text-[10px] text-[#8294af]">
              {formatTradeTime(trade.opened_at, locale, now)}
            </p>
          </div>

          <div className="text-right">
            <p className="text-[9px] uppercase text-[#8294af]">
              {t("trades.closed")}
            </p>

            <p className="mt-1 text-[10px] text-[#8294af]">
              {formatTradeTime(trade.closed_at, locale, now)}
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
                            {managementActionLabel(
                              t,
                              action.action,
                            )}
                            <span className="ml-1 text-[10px] text-[#8294af]">
                              ({formatTradeTime(action.at, locale, now)})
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


function LoadErrorState({
  title,
}: {
  title: string;
}) {
  const { t } = useLocalization();

  return (
    <div className="mt-4 rounded-2xl border border-dashed border-[#ff5263]/30 bg-[#091323] p-6 text-center">
      <AlertTriangle
        size={28}
        className="mx-auto text-[#ff8b96]"
      />

      <p className="mt-3 text-sm font-semibold text-white">
        {title}
      </p>

      <p className="mt-1 text-xs leading-5 text-[#8294af]">
        {t("trades.loadErrorHint")}
      </p>
    </div>
  );
}


export default function TradesPageClient() {
  const { t, locale } = useLocalization();
  const {
    accounts,
    selectedAccount,
    isLoading: accountsLoading,
    errorMessage: accountsError,
  } = useSelectedAccount();
  const { available: connectAvailable } = useMt5ConnectAvailability();
  const now = useNow();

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

  // Positions and open P/L are the last stored MT5 snapshot, not a live
  // feed. Like the dashboard, say when it was taken and turn the line amber
  // once it is no longer fresh (the trading engine may have stopped).
  const snapshotAt =
    positionSyncAt ??
    selectedAccount?.last_synced_at ??
    null;

  const snapshotTime = formatSyncTime(snapshotAt, locale, now);
  const snapshotRelative = formatRelativeTime(snapshotAt, locale, now);
  const snapshotIsOld =
    getAccountFreshness({ last_synced_at: snapshotAt }, now) !== "live";
  const snapshotClass = snapshotIsOld
    ? "text-[#ffad32]"
    : "text-[#8294af]";

  // With nothing loaded yet, or a failed load, the counts and P/L are
  // unknown rather than zero.
  const positionsUnknown =
    positions.length === 0 &&
    (positionsLoading || Boolean(positionsError));

  const tradesUnknown =
    trades.length === 0 &&
    (tradesLoading || Boolean(tradesError));

  // Open P/L = price P/L + accrued swap, matching what MT5 adds to equity.
  const floatingProfit =
    positions.reduce(
      (total, position) =>
        total + position.profit + position.swap,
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
            {t("trades.title")}
          </h1>

          <div className="mt-1 flex flex-wrap items-center gap-2">
            <p className="text-sm text-[#8294af]">
              {t("trades.pageSubtitle")}
            </p>

            {selectedAccount && (
              <AccountModeTag
                mode={selectedAccount.trading_mode}
              />
            )}
          </div>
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

      {!selectedAccount ? (
        <NoAccountState
          accountsLoading={accountsLoading}
          hasAccounts={accounts.length > 0}
          loadFailed={Boolean(accountsError) && accounts.length === 0}
          connectAvailable={connectAvailable}
        />
      ) : (
        <>
          <div className="mt-5 grid grid-cols-2 gap-3">

            <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4">
              <TrendingUp
                size={17}
                className={
                  positionsUnknown
                    ? "text-[#8294af]"
                    : floatingProfit >= 0
                      ? "text-[#00d9b5]"
                      : "text-[#ff5263]"
                }
              />

              <p className="mt-3 text-[10px] uppercase text-[#8294af]">
                {t("trades.openPl")}
              </p>

              <p
                className={`mt-1 text-xl font-bold ${
                  positionsUnknown
                    ? "text-[#8294af]"
                    : profitTextClass(floatingProfit)
                }`}
              >
                {positionsUnknown
                  ? "—"
                  : formatMoney(
                      floatingProfit,
                      currency,
                    )}
              </p>

              <p className="mt-1 text-[9px] text-[#8294af]">
                {t("trades.includesSwap")}
              </p>

              <p className={`mt-0.5 text-[9px] ${snapshotClass}`}>
                {snapshotTime
                  ? t("status.asOf").replace("{time}", snapshotTime)
                  : t("status.noSnapshot")}
              </p>
            </article>

            <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4">
              <CircleDollarSign
                size={17}
                className="text-[#4f8cff]"
              />

              <p className="mt-3 text-[10px] uppercase text-[#8294af]">
                {t("metrics.openPositions")}
              </p>

              <p className="mt-1 text-xl font-bold text-[#4f8cff]">
                {positionsUnknown ? "—" : openCount}
              </p>
            </article>

            <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4">
              <ListChecks
                size={17}
                className="text-[#ffad32]"
              />

              <p className="mt-3 text-[10px] uppercase text-[#8294af]">
                {t("metrics.pendingOrders")}
              </p>

              <p className="mt-1 text-xl font-bold text-[#ffad32]">
                {selectedAccount.orders_count ?? "—"}
              </p>
            </article>

            <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4">
              <History
                size={17}
                className="text-[#8294af]"
              />

              <p className="mt-3 text-[10px] uppercase text-[#8294af]">
                {t("trades.closedTrades")}
              </p>

              <p className="mt-1 text-xl font-bold text-white">
                {tradesUnknown ? "—" : closedCount}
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
                {t("metrics.openPositions")}
              </h2>

              <span className="rounded-full bg-[#00d9b5]/10 px-2.5 py-1 text-[10px] font-bold text-[#00d9b5]">
                {positionsUnknown ? "—" : openCount}{" "}
                {t("trade.open")}
              </span>
            </div>

            {positionsLoading && positions.length === 0 ? (
              <div className="py-10 text-center text-sm text-[#8294af]">
                {t("trades.loadingPositions")}
              </div>
            ) : positionsError && positions.length === 0 ? (
              <LoadErrorState
                title={t("trades.positionsLoadFailed")}
              />
            ) : positions.length === 0 ? (
              <div className="mt-4 rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] p-6 text-center">
                <CircleDollarSign
                  size={28}
                  className="mx-auto text-[#4f8cff]"
                />

                <p className="mt-3 text-sm font-semibold text-white">
                  {t("trades.noOpenPositions")}
                </p>

                <p className="mt-1 text-xs leading-5 text-[#8294af]">
                  {t("trades.noOpenPositionsDescription")}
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
                      now={now}
                    />
                  ),
                )}
              </div>
            )}

            <div
              className={`mt-4 flex items-center gap-2 border-t border-[#1d2c45] pt-3 text-[10px] ${snapshotClass}`}
            >
              <Clock3 size={12} />

              <span>
                {t("trades.lastSync")}{" "}
                {snapshotTime
                  ? `${snapshotTime} · ${snapshotRelative}`
                  : t("trade.notSynced")}
              </span>
            </div>
          </div>

          <div className="mt-5 rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">

            <div className="flex items-center justify-between gap-3">
              <div>
                <h2 className="font-bold text-white">
                  {t("trades.closedHistoryTitle")}
                </h2>

                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <p className="text-xs text-[#8294af]">
                    {t("trades.closedHistoryDescription")}
                  </p>

                  <AccountModeTag
                    mode={selectedAccount.trading_mode}
                  />
                </div>
              </div>

              <span className="shrink-0 rounded-full bg-[#4f8cff]/10 px-2.5 py-1 text-[10px] font-bold text-[#4f8cff]">
                {tradesUnknown ? "—" : closedCount}{" "}
                {t("trades.closedBadge")}
              </span>
            </div>

            {tradesLoading && trades.length === 0 ? (
              <div className="py-10 text-center text-sm text-[#8294af]">
                {t("trades.loadingHistory")}
              </div>
            ) : tradesError && trades.length === 0 ? (
              <LoadErrorState
                title={t("trades.historyLoadFailed")}
              />
            ) : trades.length === 0 ? (
              <div className="mt-4 rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] p-6 text-center">
                <History
                  size={28}
                  className="mx-auto text-[#4f8cff]"
                />

                <p className="mt-3 text-sm font-semibold text-white">
                  {t("trades.noClosedTrades")}
                </p>

                <p className="mt-1 text-xs leading-5 text-[#8294af]">
                  {t("trades.noClosedTradesDescription")}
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
                      now={now}
                    />
                  ),
                )}
              </div>
            )}

          </div>
        </>
      )}
    </section>
  );
}
