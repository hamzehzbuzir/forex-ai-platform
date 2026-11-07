"use client";

import { AlertTriangle, Filter, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import {
  getSignalEvaluations,
  type SignalEvaluation,
  type SignalEvaluationsResponse,
  type SignalOutcome,
} from "@/lib/ai-api";
import { apiErrorText } from "@/lib/forex-api";

/**
 * Gate -> translation key. The enum values mean nothing on their own, so
 * every one has a plain-language label in both dictionaries.
 */
const OUTCOME_KEY: Record<SignalOutcome, string> = {
  ACCEPTED: "outcome.ACCEPTED",
  REGIME: "outcome.REGIME",
  ZONE_DISTANCE: "outcome.ZONE_DISTANCE",
  PRECISION_PLAN: "outcome.PRECISION_PLAN",
  RR_TOO_LOW: "outcome.RR_TOO_LOW",
  SPREAD_VS_STOP: "outcome.SPREAD_VS_STOP",
  SYMBOL_BUSY: "outcome.SYMBOL_BUSY",
  FOREIGN_POSITION: "outcome.FOREIGN_POSITION",
  NOT_VALIDATED: "outcome.NOT_VALIDATED",
  RISK_CAP: "outcome.RISK_CAP",
  NEWS_BLACKOUT: "outcome.NEWS_BLACKOUT",
  ERROR: "outcome.ERROR",
  SWAP_UNSUITABLE: "outcome.SWAP_UNSUITABLE",
};

/**
 * The carry strategy's swap checks. Each reason has a plain-language label,
 * and the outcome it belongs to: the backend records the first two under
 * SWAP_UNSUITABLE and the third under ERROR. Older rows recorded them under
 * NOT_VALIDATED, which reads "Strategy not approved" for the one approved
 * strategy, so a row with one of these codes always shows this outcome and
 * the reason, whatever outcome it was stored with.
 */
const SWAP_REASONS: Record<string, { key: string; outcome: SignalOutcome }> = {
  SWAP_FREE_NO_CARRY: {
    key: "rejectReason.SWAP_FREE_NO_CARRY",
    outcome: "SWAP_UNSUITABLE",
  },
  SWAP_UNITS_NOT_POINTS: {
    key: "rejectReason.SWAP_UNITS_NOT_POINTS",
    outcome: "SWAP_UNSUITABLE",
  },
  SWAP_INFO_UNAVAILABLE: {
    key: "rejectReason.SWAP_INFO_UNAVAILABLE",
    outcome: "ERROR",
  },
};

function swapReasonOf(row: Pick<SignalEvaluation, "reject_reason">) {
  return row.reject_reason ? (SWAP_REASONS[row.reject_reason] ?? null) : null;
}

function outcomeTone(outcome: SignalOutcome): string {
  if (outcome === "ACCEPTED") return "text-emerald-300 bg-emerald-500/10";
  if (outcome === "ERROR") return "text-rose-300 bg-rose-500/10";
  // The account's swap terms, not a gate that stopped a signal.
  if (outcome === "SWAP_UNSUITABLE") return "text-slate-300 bg-slate-500/10";
  return "text-amber-200 bg-amber-500/10";
}

export default function SignalEvaluationsClient() {
  const { selectedAccount } = useSelectedAccount();
  const { t, direction } = useLocalization();
  // A backend newer than this build may send an outcome this map does not
  // know yet: show the raw value rather than a missing label.
  const outcomeLabel = (outcome: SignalOutcome) => {
    const key = OUTCOME_KEY[outcome];
    return key ? t(key) : outcome;
  };
  const [data, setData] = useState<SignalEvaluationsResponse | null>(null);
  // null means no error. Otherwise the raw request error, translated at
  // render time so it follows the current language.
  const [error, setError] = useState<{ error: unknown } | null>(null);
  const [loading, setLoading] = useState(false);
  const [outcomeFilter, setOutcomeFilter] = useState<SignalOutcome | "ALL">("ALL");

  // Depend on the id, not the account object: the provider rebuilds that
  // object on every account sync, which would refetch 200 rows each time.
  const accountId = selectedAccount?.id ?? null;
  const requestIdRef = useRef(0);

  const load = useCallback(async () => {
    if (!accountId) return;
    const requestId = ++requestIdRef.current;
    setLoading(true);
    setError(null);
    try {
      const response = await getSignalEvaluations(accountId, 200);
      // A newer request (another account, or a later refresh) owns the page.
      if (requestId !== requestIdRef.current) return;
      setData(response);
    } catch (loadError) {
      if (requestId !== requestIdRef.current) return;
      setError({ error: loadError });
    } finally {
      if (requestId === requestIdRef.current) {
        setLoading(false);
      }
    }
  }, [accountId]);

  useEffect(() => {
    // Never show the previous account's signals under a new account.
    setData(null);
    setError(null);
    setLoading(false);
    void load();

    return () => {
      // Any response still in flight belongs to the previous account.
      requestIdRef.current += 1;
    };
  }, [load]);

  if (!selectedAccount) {
    return (
      <p className="px-4 py-8 text-sm text-slate-400">
        {t("diag.selectAccount")}
      </p>
    );
  }

  const totals = data?.totals;
  const recent = (data?.recent ?? []).filter(
    (row) => outcomeFilter === "ALL" || row.outcome === outcomeFilter,
  );
  const topReason = data?.by_outcome.find((item) => item.outcome !== "ACCEPTED");

  return (
    <section className="px-4 pb-10" dir={direction}>
      <header className="flex items-start justify-between gap-3 pt-4">
        <div>
          <h1 className="text-lg font-semibold text-white">{t("diag.title")}</h1>
          <p className="mt-1 text-xs leading-relaxed text-slate-400">
            {t("diag.subtitle")}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="flex shrink-0 items-center gap-1.5 rounded-lg bg-white/5 px-3 py-2 text-xs text-slate-200 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          {t("diag.refresh")}
        </button>
      </header>

      {error !== null ? (
        <p className="mt-4 flex items-start gap-2 rounded-lg bg-rose-500/10 p-3 text-xs text-rose-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          {apiErrorText(error.error, t, t("diag.loadFailed"))}
        </p>
      ) : null}

      {totals && totals.signals === 0 ? (
        <p className="mt-6 rounded-lg bg-white/5 p-4 text-xs leading-relaxed text-slate-300">
          {t("diag.empty")}
        </p>
      ) : null}

      {totals && totals.signals > 0 ? (
        <>
          <div className="mt-4 grid grid-cols-3 gap-2">
            <Stat label={t("diag.signals")} value={totals.signals} />
            <Stat label={t("diag.traded")} value={totals.accepted} tone="text-emerald-300" />
            <Stat label={t("diag.stopped")} value={totals.rejected} tone="text-amber-200" />
          </div>

          {topReason ? (
            <p className="mt-3 rounded-lg bg-white/5 p-3 text-xs leading-relaxed text-slate-300">
              {t("diag.topBlocker")}:{" "}
              <span className="font-medium text-white">
                {outcomeLabel(topReason.outcome)}
              </span>{" "}
              — {topReason.count} {t("diag.ofSignals")} {totals.signals}
            </p>
          ) : null}

          <h2 className="mt-6 text-xs font-medium uppercase tracking-wide text-slate-400">
            {t("diag.whereStop")}
          </h2>
          <ul className="mt-2 space-y-1.5">
            {data?.by_outcome.map((item) => {
              const share = Math.round((item.count / totals.signals) * 100);
              return (
                <li key={item.outcome}>
                  <button
                    type="button"
                    onClick={() =>
                      setOutcomeFilter(
                        outcomeFilter === item.outcome ? "ALL" : item.outcome,
                      )
                    }
                    className={`w-full rounded-lg p-2.5 text-left transition ${
                      outcomeFilter === item.outcome
                        ? "bg-white/10 ring-1 ring-white/20"
                        : "bg-white/5"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="text-slate-200">
                        {outcomeLabel(item.outcome)}
                      </span>
                      <span className="shrink-0 tabular-nums text-slate-400">
                        {item.count} · {share}%
                      </span>
                    </div>
                    <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-white/10">
                      <div
                        className={
                          item.outcome === "ACCEPTED"
                            ? "h-full bg-emerald-400"
                            : item.outcome === "SWAP_UNSUITABLE"
                              ? "h-full bg-slate-400"
                              : "h-full bg-amber-400"
                        }
                        style={{ width: `${share}%` }}
                      />
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>

          <h2 className="mt-6 flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-slate-400">
            {t("diag.recent")}
            {outcomeFilter !== "ALL" ? (
              <button
                type="button"
                onClick={() => setOutcomeFilter("ALL")}
                className="flex items-center gap-1 rounded bg-white/10 px-1.5 py-0.5 text-[10px] normal-case tracking-normal text-slate-200"
              >
                <Filter className="h-3 w-3" />
                {outcomeLabel(outcomeFilter)} ✕
              </button>
            ) : null}
          </h2>

          <ul className="mt-2 space-y-1.5">
            {recent.map((row) => {
              const swapReason = swapReasonOf(row);
              const shownOutcome = swapReason?.outcome ?? row.outcome;
              return (
              <li key={row.id} className="rounded-lg bg-white/5 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-white">
                    {row.symbol}
                  </span>
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] ${outcomeTone(shownOutcome)}`}
                  >
                    {outcomeLabel(shownOutcome)}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-slate-400">
                  {row.strategy} · {row.timeframe} · {row.direction}
                  {row.market_regime ? ` · ${row.market_regime}` : ""}
                </p>
                {swapReason ? (
                  <p
                    className="mt-1 text-[11px] leading-relaxed text-slate-300"
                    title={row.reject_reason ?? undefined}
                  >
                    {t(swapReason.key)}
                  </p>
                ) : row.reject_reason ? (
                  <p className="mt-1 break-words font-mono text-[10px] text-slate-500">
                    {row.reject_reason}
                  </p>
                ) : null}
                {row.evaluated_at ? (
                  <p className="mt-1 text-[10px] text-slate-500">
                    {new Date(row.evaluated_at).toLocaleString()}
                  </p>
                ) : null}
              </li>
              );
            })}
          </ul>

          {recent.length === 0 ? (
            <p className="mt-2 text-xs text-slate-500">
              {t("diag.noMatch")}
            </p>
          ) : null}
        </>
      ) : null}
    </section>
  );
}

function Stat({
  label,
  value,
  tone = "text-white",
}: {
  label: string;
  value: number;
  tone?: string;
}) {
  return (
    <div className="rounded-lg bg-white/5 p-3">
      <p className="text-[10px] uppercase tracking-wide text-slate-400">{label}</p>
      <p className={`mt-0.5 text-lg font-semibold tabular-nums ${tone}`}>{value}</p>
    </div>
  );
}
