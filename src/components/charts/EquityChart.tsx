"use client";

import {
  Clock3,
  LineChart,
  RefreshCw,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import {
  formatRelativeTime,
  formatSyncTime,
  getAccountFreshness,
  useNow,
} from "@/lib/freshness";
import { useMt5TradeAnalytics } from "@/hooks/use-mt5-trade-analytics";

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
    // Fall back to plain number.
  }

  return new Intl.NumberFormat(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

export default function EquityChart() {
  const { t, locale } = useLocalization();
  const { selectedAccount } = useSelectedAccount();
  const now = useNow();
  const {
    analytics,
    isLoading,
    error,
    refreshAnalytics,
  } = useMt5TradeAnalytics(selectedAccount?.id);

  const chartData = (analytics?.balance_curve ?? []).map((point) => ({
    ...point,
    label: new Date(point.timestamp).toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
    }),
  }));

  const lastSyncedAt =
    analytics?.last_synced_at ??
    selectedAccount?.last_synced_at ??
    null;

  const syncTime = formatSyncTime(lastSyncedAt, locale, now);
  const syncRelative = formatRelativeTime(lastSyncedAt, locale, now);
  const syncIsOld =
    getAccountFreshness({ last_synced_at: lastSyncedAt }, now) !== "live";

  const syncText = syncTime
    ? t("chart.lastSync").replace(
        "{time}",
        syncRelative ? `${syncTime} (${syncRelative})` : syncTime,
      )
    : t("chart.lastSync").replace("{time}", t("chart.notSynced"));

  return (
    <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
      <div className="mb-4 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-base font-bold text-white">
            {t("chart.balanceHistory")}
          </h2>

          <p className="mt-1 text-xs text-[#8294af]">
            {t("chart.balanceHistoryDesc")}
          </p>

          <p
            className={`mt-1 flex items-center gap-1.5 text-xs ${
              syncIsOld ? "text-[#ffad32]" : "text-[#8294af]"
            }`}
          >
            <Clock3 size={13} className="shrink-0" />
            <span>{syncText}</span>
          </p>
        </div>

        <button
          type="button"
          aria-label={t("chart.refresh")}
          onClick={() => void refreshAnalytics()}
          disabled={!selectedAccount || isLoading}
          className="flex h-9 w-9 items-center justify-center rounded-xl border border-[#1d2c45] bg-[#091323] text-[#4f8cff] disabled:opacity-40"
        >
          <RefreshCw size={16} className={isLoading ? "animate-spin" : ""} />
        </button>
      </div>

      {error ? (
        <div className="rounded-2xl border border-[#ff5263]/30 bg-[#ff5263]/10 p-4 text-xs text-[#ff8b96]">
          {error}
        </div>
      ) : isLoading && !analytics ? (
        <div className="flex min-h-[210px] items-center justify-center rounded-2xl bg-[#091323] text-xs text-[#8294af]">
          {t("chart.loading")}
        </div>
      ) : chartData.length > 1 ? (
        <div className="h-[220px] rounded-2xl border border-[#1d2c45] bg-[#091323] px-1 pb-2 pt-4">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={chartData} margin={{ top: 8, right: 8, left: -14, bottom: 0 }}>
              <defs>
                <linearGradient id="realEquityFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#00d9b5" stopOpacity={0.35} />
                  <stop offset="100%" stopColor="#00d9b5" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#1d2c45" strokeDasharray="3 5" vertical={false} />
              <XAxis dataKey="label" tick={{ fill: "#8294af", fontSize: 9 }} axisLine={false} tickLine={false} minTickGap={18} />
              <YAxis domain={["auto", "auto"]} tick={{ fill: "#8294af", fontSize: 9 }} axisLine={false} tickLine={false} width={52} />
              <Tooltip
                contentStyle={{ background: "#0c1628", border: "1px solid #1d2c45", borderRadius: 12, fontSize: 11 }}
                labelStyle={{ color: "#8294af" }}
                formatter={(value) => [formatMoney(Number(value), selectedAccount?.currency ?? null), t("metrics.balance")]}
              />
              <Area type="monotone" dataKey="balance" stroke="#00d9b5" strokeWidth={2.5} fill="url(#realEquityFill)" dot={{ r: 2, fill: "#00d9b5" }} activeDot={{ r: 4 }} />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      ) : (
        <div className="flex min-h-[180px] items-center justify-center rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] p-6 text-center">
          <div>
            <LineChart size={34} className="mx-auto text-[#4f8cff]" />
            <p className="mt-3 text-sm font-semibold text-white">{t("chart.noHistory")}</p>
            <p className="mx-auto mt-2 max-w-[300px] text-xs leading-5 text-[#8294af]">
              {t("chart.noHistoryHint")}
            </p>
          </div>
        </div>
      )}

      <div className="mt-4 grid grid-cols-3 gap-2 border-t border-[#1d2c45] pt-4">
        <div className="rounded-xl bg-[#091323] p-3">
          <p className="text-[9px] uppercase tracking-wide text-[#8294af]">
            {t("dashboard.equity")}
          </p>

          <p className="mt-1 text-sm font-bold text-[#00d9b5]">
            {formatMoney(
              selectedAccount?.equity ?? null,
              selectedAccount?.currency ?? null,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#091323] p-3">
          <p className="text-[9px] uppercase tracking-wide text-[#8294af]">
            {t("chart.closedTradeDrawdown")}
          </p>
          <p className="mt-1 text-sm font-bold text-[#ffad32]">
            {analytics?.maximum_drawdown_percent === null || analytics?.maximum_drawdown_percent === undefined
              ? "—"
              : `${analytics.maximum_drawdown_percent.toFixed(2)}%`}
          </p>
        </div>

        <div className="rounded-xl bg-[#091323] p-3">
          <p className="text-[9px] uppercase tracking-wide text-[#8294af]">
            {t("metrics.balance")}
          </p>

          <p className="mt-1 text-sm font-bold text-white">
            {formatMoney(
              selectedAccount?.balance ?? null,
              selectedAccount?.currency ?? null,
            )}
          </p>
        </div>
      </div>
    </section>
  );
}
