"use client";

import {
  Activity,
  BarChart3,
  CircleDollarSign,
  Gauge,
  History,
  Percent,
  RefreshCw,
  Scale,
  TrendingDown,
  TrendingUp,
  WalletCards,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { NoAccountState } from "@/components/accounts/AccountSetup";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { useLocalization } from "@/components/providers/localization-provider";
import { AccountModeTag } from "@/components/trades/TradesPageClient";
import { useMt5ConnectAvailability } from "@/hooks/use-mt5-connect-availability";
import { useMt5TradeAnalytics } from "@/hooks/use-mt5-trade-analytics";
import {
  formatSyncTime,
  getAccountFreshness,
  useNow,
} from "@/lib/freshness";


// Below this many closed trades, win rate and profit factor are mostly noise.
const MIN_MEANINGFUL_TRADES = 100;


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


function formatPercent(
  value: number | null,
) {
  if (value === null) return "—";

  return `${value.toFixed(2)}%`;
}


function formatRatio(
  value: number | null,
) {
  if (value === null) return "—";

  return value.toFixed(2);
}


function formatCount(
  value: number | null | undefined,
) {
  if (value === null || value === undefined) return "—";

  return String(value);
}



function profitTextClass(
  value: number | null,
) {
  if (value === null || value === 0) return "text-white";

  return value > 0
    ? "text-[#00d9b5]"
    : "text-[#ff5263]";
}


function MetricCard({
  title,
  value,
  description,
  icon,
  valueClass = "text-white",
  descriptionClass = "text-[#8294af]",
}: {
  title: string;
  value: string;
  description: string;
  icon: React.ReactNode;
  valueClass?: string;
  descriptionClass?: string;
}) {
  return (
    <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[10px] font-semibold uppercase tracking-[0.08em] text-[#8294af]">
          {title}
        </p>

        <span className="text-[#4f8cff]">
          {icon}
        </span>
      </div>

      <p
        className={`mt-3 text-xl font-bold ${valueClass}`}
      >
        {value}
      </p>

      <p className={`mt-1 text-[10px] leading-4 ${descriptionClass}`}>
        {description}
      </p>
    </article>
  );
}


export default function AnalyticsPageClient() {
  const {
    accounts,
    selectedAccount,
    isLoading: accountsLoading,
    errorMessage: accountsError,
  } = useSelectedAccount();

  const { t, locale } = useLocalization();
  const { available: connectAvailable } = useMt5ConnectAvailability();
  const now = useNow();

  const {
    analytics: loadedAnalytics,
    isLoading,
    error,
    refreshAnalytics,
  } = useMt5TradeAnalytics(
    selectedAccount?.id,
  );

  // Only ever show analytics computed for the selected account, so another
  // account's figures are never formatted in this account's currency.
  const analytics =
    loadedAnalytics &&
    selectedAccount &&
    loadedAnalytics.account_id === selectedAccount.id
      ? loadedAnalytics
      : null;

  const currency =
    selectedAccount?.currency ?? null;

  // The account cards are the last synced MT5 snapshot, not a live feed.
  // Same wording and amber "as of" treatment as the dashboard cards.
  const syncTime = formatSyncTime(
    selectedAccount?.last_synced_at ?? null,
    locale,
    now,
  );

  const snapshotDescription = syncTime
    ? t("status.asOf").replace("{time}", syncTime)
    : t("trade.notSynced");

  const snapshotClass =
    selectedAccount &&
    getAccountFreshness(selectedAccount, now) !== "live"
      ? "text-[#ffad32]"
      : "text-[#8294af]";

  const historySyncTime = formatSyncTime(
    analytics?.last_synced_at ?? null,
    locale,
    now,
  );

  const historySyncClass =
    analytics &&
    getAccountFreshness(analytics, now) !== "live"
      ? "text-[#ffad32]"
      : "text-[#8294af]";

  const marginLevel =
    selectedAccount?.margin_level;

  // MT5 reports a margin level of 0 when no margin is in use. That is not a
  // 0% (stop-out) level, so show it as unavailable.
  const marginInUse =
    (selectedAccount?.margin ?? 0) !== 0;

  const marginLevelText =
    marginLevel === null ||
    marginLevel === undefined ||
    !marginInUse
      ? "—"
      : `${marginLevel.toFixed(2)}%`;

  const floatingProfit =
    selectedAccount?.profit ?? null;

  const netProfit =
    analytics?.net_profit ?? null;

  const winsAndLosses = analytics
    ? `${analytics.wins} ${t("analytics.wins")} · ${analytics.losses} ${t("analytics.losses")}`
    : "—";

  const isSmallSample =
    analytics !== null &&
    analytics.total_trades > 0 &&
    analytics.total_trades < MIN_MEANINGFUL_TRADES;

  const winRateClass =
    analytics?.win_rate === null ||
    analytics?.win_rate === undefined
      ? "text-[#8294af]"
      : analytics.total_trades < MIN_MEANINGFUL_TRADES
        ? "text-white"
        : analytics.win_rate >= 50
          ? "text-[#00d9b5]"
          : "text-[#ffad32]";

  const dailyHistory = (analytics?.daily_performance ?? []).map((row) => ({
    ...row,
    label: new Date(`${row.date}T00:00:00`).toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
    }),
  }));

  return (
    <section className="px-4 pb-8 pt-5">

      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <BarChart3
            size={24}
            className="mt-0.5 text-[#00d9b5]"
          />

          <div>
            <h1 className="text-2xl font-bold text-white">
              {t("analytics.title")}
            </h1>

            <p className="mt-1 text-sm leading-5 text-[#8294af]">
              {t(
                "analytics.realHistoryDescription",
              )}
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={() =>
            void refreshAnalytics()
          }
          disabled={
            !selectedAccount ||
            isLoading
          }
          aria-label={t("analytics.refresh")}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#1d2c45] bg-[#0c1628] text-[#8294af] disabled:opacity-40"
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
          {/* LAST SYNCED MT5 ACCOUNT SNAPSHOT */}

          <div className="mt-5 grid grid-cols-2 gap-3">

            <MetricCard
              title={t("metrics.balance")}
              value={formatMoney(
                selectedAccount.balance,
                currency,
              )}
              description={snapshotDescription}
              descriptionClass={snapshotClass}
              icon={
                <CircleDollarSign size={17} />
              }
            />

            <MetricCard
              title={t("dashboard.equity")}
              value={formatMoney(
                selectedAccount.equity,
                currency,
              )}
              description={snapshotDescription}
              descriptionClass={snapshotClass}
              valueClass="text-[#00d9b5]"
              icon={<WalletCards size={17} />}
            />

            <MetricCard
              title={t("analytics.floatingPl")}
              value={formatMoney(
                floatingProfit,
                currency,
              )}
              description={snapshotDescription}
              descriptionClass={snapshotClass}
              valueClass={profitTextClass(
                floatingProfit,
              )}
              icon={<Activity size={17} />}
            />

            <MetricCard
              title={t("metrics.freeMargin")}
              value={formatMoney(
                selectedAccount.margin_free,
                currency,
              )}
              description={snapshotDescription}
              descriptionClass={snapshotClass}
              icon={<Gauge size={17} />}
            />

            <MetricCard
              title={t("analytics.marginLevel")}
              value={marginLevelText}
              description={
                marginInUse
                  ? snapshotDescription
                  : t("analytics.noMarginInUse")
              }
              descriptionClass={
                marginInUse ? snapshotClass : undefined
              }
              valueClass={
                marginLevelText === "—"
                  ? "text-[#8294af]"
                  : "text-[#ffad32]"
              }
              icon={<Percent size={17} />}
            />

            <MetricCard
              title={t("analytics.leverage")}
              value={
                selectedAccount.leverage === null
                  ? "—"
                  : `1:${selectedAccount.leverage}`
              }
              description={t("analytics.leverageDescription")}
              icon={<Gauge size={17} />}
            />

          </div>

          {error && (
            <div className="mt-5 rounded-2xl border border-[#ff5263]/30 bg-[#ff5263]/10 p-4 text-sm text-[#ff8b96]">
              {error}
            </div>
          )}

          {/* CLOSED-TRADE ANALYTICS FOR THE SELECTED ACCOUNT */}

          <div className="mt-5 rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">

            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2">
                <History
                  size={18}
                  className="text-[#4f8cff]"
                />

                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-bold text-white">
                      {t(
                        "analytics.realHistory",
                      )}
                    </h2>

                    <AccountModeTag
                      mode={selectedAccount.trading_mode}
                    />
                  </div>

                  <p className={`mt-1 text-[10px] ${historySyncClass}`}>
                    {historySyncTime
                      ? t("status.asOf").replace(
                          "{time}",
                          historySyncTime,
                        )
                      : t("trade.notSynced")}
                  </p>
                </div>
              </div>

              <span className="shrink-0 rounded-full bg-[#4f8cff]/10 px-2.5 py-1 text-[10px] font-bold text-[#4f8cff]">
                {formatCount(analytics?.total_trades)}
              </span>
            </div>

            {isLoading && !analytics ? (
              <div className="py-12 text-center text-sm text-[#8294af]">
                {t("analytics.loading")}
              </div>
            ) : (
              <>
                {isSmallSample && (
                  <div className="mt-4 rounded-2xl border border-[#1d2c45] bg-[#091323] p-3">
                    <p className="text-xs font-semibold text-white">
                      {t("analytics.smallSample")}
                    </p>

                    <p className="mt-1 text-[10px] leading-4 text-[#8294af]">
                      {t("analytics.smallSampleDescription")}
                    </p>
                  </div>
                )}

                <div className="mt-4 grid grid-cols-2 gap-3">

                  <MetricCard
                    title={t(
                      "analytics.totalTrades",
                    )}
                    value={formatCount(
                      analytics?.total_trades,
                    )}
                    description={winsAndLosses}
                    icon={<History size={17} />}
                  />

                  <MetricCard
                    title={t(
                      "analytics.winRate",
                    )}
                    value={formatPercent(
                      analytics?.win_rate ?? null,
                    )}
                    description={winsAndLosses}
                    valueClass={winRateClass}
                    icon={<Percent size={17} />}
                  />

                  <MetricCard
                    title={t(
                      "analytics.netProfit",
                    )}
                    value={formatMoney(
                      netProfit,
                      currency,
                    )}
                    description={`${formatCount(analytics?.total_trades)} ${t("analytics.completedTrades")}`}
                    valueClass={profitTextClass(
                      netProfit,
                    )}
                    icon={<TrendingUp size={17} />}
                  />

                  <MetricCard
                    title={t(
                      "analytics.profitFactor",
                    )}
                    value={formatRatio(
                      analytics?.profit_factor ??
                        null,
                    )}
                    description={t(
                      "analytics.profitFactorDescription",
                    )}
                    valueClass="text-[#4f8cff]"
                    icon={<Scale size={17} />}
                  />

                  <MetricCard
                    title={t(
                      "analytics.maxDrawdown",
                    )}
                    value={formatPercent(
                      analytics?.maximum_drawdown_percent ?? null,
                    )}
                    description={formatMoney(
                      analytics?.maximum_drawdown ?? null,
                      currency,
                    )}
                    valueClass="text-[#ffad32]"
                    icon={<TrendingDown size={17} />}
                  />

                  <MetricCard
                    title={t("analytics.startingBalance")}
                    value={formatMoney(
                      analytics?.starting_balance ?? null,
                      currency,
                    )}
                    description={t("analytics.startingBalanceDescription")}
                    valueClass="text-[#4f8cff]"
                    icon={<WalletCards size={17} />}
                  />

                  <MetricCard
                    title={t(
                      "analytics.averageWin",
                    )}
                    value={formatMoney(
                      analytics?.average_win ??
                        null,
                      currency,
                    )}
                    description={t(
                      "analytics.averageWinDescription",
                    )}
                    valueClass="text-[#00d9b5]"
                    icon={<TrendingUp size={17} />}
                  />

                  <MetricCard
                    title={t(
                      "analytics.averageLoss",
                    )}
                    value={formatMoney(
                      analytics?.average_loss ??
                        null,
                      currency,
                    )}
                    description={t(
                      "analytics.averageLossDescription",
                    )}
                    valueClass="text-[#ff5263]"
                    icon={
                      <TrendingDown size={17} />
                    }
                  />

                  <MetricCard
                    title={t(
                      "analytics.winningProfit",
                    )}
                    value={formatMoney(
                      analytics?.winning_profit ??
                        null,
                      currency,
                    )}
                    description={`${formatCount(analytics?.wins)} ${t("analytics.wins")}`}
                    valueClass="text-[#00d9b5]"
                    icon={<TrendingUp size={17} />}
                  />

                  <MetricCard
                    title={t(
                      "analytics.losingProfit",
                    )}
                    value={formatMoney(
                      analytics?.losing_profit ??
                        null,
                      currency,
                    )}
                    description={`${formatCount(analytics?.losses)} ${t("analytics.losses")}`}
                    valueClass="text-[#ff5263]"
                    icon={
                      <TrendingDown size={17} />
                    }
                  />

                  <MetricCard
                    title={t(
                      "analytics.breakEven",
                    )}
                    value={formatCount(
                      analytics?.break_even,
                    )}
                    description={t(
                      "analytics.completedTrades",
                    )}
                    valueClass="text-[#8294af]"
                    icon={<Scale size={17} />}
                  />

                  <MetricCard
                    title={t(
                      "analytics.tradingCosts",
                    )}
                    value={formatMoney(
                      analytics?.trading_costs ??
                        null,
                      currency,
                    )}
                    description={t(
                      "analytics.tradingCostsDescription",
                    )}
                    valueClass={
                      (analytics?.trading_costs ??
                        0) < 0
                        ? "text-[#ffad32]"
                        : "text-white"
                    }
                    icon={
                      <CircleDollarSign
                        size={17}
                      />
                    }
                  />

                </div>

                {analytics !== null &&
                  analytics.total_trades === 0 && (
                  <div className="mt-4 rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] p-6 text-center">

                    <BarChart3
                      size={30}
                      className="mx-auto text-[#4f8cff]"
                    />

                    <p className="mt-3 text-sm font-semibold text-white">
                      {t(
                        "analytics.noHistory",
                      )}
                    </p>

                    <p className="mx-auto mt-2 max-w-[330px] text-xs leading-5 text-[#8294af]">
                      {t(
                        "analytics.noHistoryDescription",
                      )}
                    </p>

                  </div>
                )}
              </>
            )}

          </div>

          {dailyHistory.length > 0 && (
            <div className="mt-5 rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h2 className="font-bold text-white">
                    {t("analytics.dailyPnl")}
                  </h2>
                  <p className="mt-1 text-[10px] text-[#8294af]">
                    {t("analytics.dailyPnlDescription")}
                  </p>
                </div>
                <span className="rounded-full bg-[#091323] px-2.5 py-1 text-[10px] text-[#8294af]">
                  {dailyHistory.length} {t("analytics.days")}
                </span>
              </div>

              <div className="mt-4 h-[210px] rounded-2xl bg-[#091323] px-1 pb-2 pt-4">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={dailyHistory} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                    <CartesianGrid stroke="#1d2c45" strokeDasharray="3 5" vertical={false} />
                    <XAxis dataKey="label" tick={{ fill: "#8294af", fontSize: 9 }} axisLine={false} tickLine={false} />
                    <YAxis tick={{ fill: "#8294af", fontSize: 9 }} axisLine={false} tickLine={false} width={48} />
                    <Tooltip
                      contentStyle={{ background: "#0c1628", border: "1px solid #1d2c45", borderRadius: 12, fontSize: 11 }}
                      formatter={(value) => [formatMoney(Number(value), currency), t("trades.netPl")]}
                    />
                    <Bar dataKey="net_profit" radius={[5, 5, 0, 0]}>
                      {dailyHistory.map((row) => (
                        <Cell
                          key={row.date}
                          fill={row.net_profit >= 0 ? "#00d9b5" : "#ff5263"}
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          <div className="mt-5 rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-5">

            <h2 className="font-bold text-white">
              {t(
                "analytics.disclaimerTitle",
              )}
            </h2>

            <p className="mt-2 text-xs leading-5 text-[#8294af]">
              {t(
                "analytics.disclaimerText",
              )}
            </p>

          </div>
        </>
      )}

    </section>
  );
}
