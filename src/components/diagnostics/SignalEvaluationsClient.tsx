"use client";

import { AlertTriangle, Filter, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import {
  getSignalEvaluations,
  type SignalEvaluationsResponse,
  type SignalOutcome,
} from "@/lib/ai-api";

/**
 * Plain-language name for each gate, so the screen reads as an answer
 * rather than as a dump of enum values.
 */
const OUTCOME_LABEL: Record<SignalOutcome, string> = {
  ACCEPTED: "Traded",
  REGIME: "Wrong market regime",
  ZONE_DISTANCE: "Price left the zone",
  PRECISION_PLAN: "No usable stop/target",
  RR_TOO_LOW: "Reward too small vs risk",
  SPREAD_VS_STOP: "Spread too wide for the stop",
  SYMBOL_BUSY: "Symbol already had a position",
  FOREIGN_POSITION: "A manual position blocked all orders",
  NOT_VALIDATED: "Strategy not approved",
  RISK_CAP: "Open risk already at the cap",
  NEWS_BLACKOUT: "News blackout",
  ERROR: "Error",
};

function outcomeTone(outcome: SignalOutcome): string {
  if (outcome === "ACCEPTED") return "text-emerald-300 bg-emerald-500/10";
  if (outcome === "ERROR") return "text-rose-300 bg-rose-500/10";
  return "text-amber-200 bg-amber-500/10";
}

export default function SignalEvaluationsClient() {
  const { selectedAccount } = useSelectedAccount();
  const [data, setData] = useState<SignalEvaluationsResponse | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [outcomeFilter, setOutcomeFilter] = useState<SignalOutcome | "ALL">("ALL");

  const load = useCallback(async () => {
    if (!selectedAccount) return;
    setLoading(true);
    setError("");
    try {
      setData(await getSignalEvaluations(selectedAccount.id, 200));
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Could not load signal history.",
      );
    } finally {
      setLoading(false);
    }
  }, [selectedAccount]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!selectedAccount) {
    return (
      <p className="px-4 py-8 text-sm text-slate-400">
        Select an MT5 account to see its signal history.
      </p>
    );
  }

  const totals = data?.totals;
  const recent = (data?.recent ?? []).filter(
    (row) => outcomeFilter === "ALL" || row.outcome === outcomeFilter,
  );
  const topReason = data?.by_outcome.find((item) => item.outcome !== "ACCEPTED");

  return (
    <section className="px-4 pb-10">
      <header className="flex items-start justify-between gap-3 pt-4">
        <div>
          <h1 className="text-lg font-semibold text-white">Why it didn&apos;t trade</h1>
          <p className="mt-1 text-xs leading-relaxed text-slate-400">
            Every signal the engine produced, and which check stopped it.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="flex shrink-0 items-center gap-1.5 rounded-lg bg-white/5 px-3 py-2 text-xs text-slate-200 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </header>

      {error ? (
        <p className="mt-4 flex items-start gap-2 rounded-lg bg-rose-500/10 p-3 text-xs text-rose-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          {error}
        </p>
      ) : null}

      {totals && totals.signals === 0 ? (
        <p className="mt-6 rounded-lg bg-white/5 p-4 text-xs leading-relaxed text-slate-300">
          No signals recorded yet. Logging starts when an approved strategy
          produces a signal — strategies that are still research-only never get
          this far, so an empty list here is normal shortly after a restart.
        </p>
      ) : null}

      {totals && totals.signals > 0 ? (
        <>
          <div className="mt-4 grid grid-cols-3 gap-2">
            <Stat label="Signals" value={totals.signals} />
            <Stat label="Traded" value={totals.accepted} tone="text-emerald-300" />
            <Stat label="Stopped" value={totals.rejected} tone="text-amber-200" />
          </div>

          {topReason ? (
            <p className="mt-3 rounded-lg bg-white/5 p-3 text-xs leading-relaxed text-slate-300">
              Most common blocker:{" "}
              <span className="font-medium text-white">
                {OUTCOME_LABEL[topReason.outcome]}
              </span>{" "}
              — {topReason.count} of {totals.signals} signals.
            </p>
          ) : null}

          <h2 className="mt-6 text-xs font-medium uppercase tracking-wide text-slate-400">
            Where signals stop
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
                        {OUTCOME_LABEL[item.outcome]}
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
            Recent signals
            {outcomeFilter !== "ALL" ? (
              <button
                type="button"
                onClick={() => setOutcomeFilter("ALL")}
                className="flex items-center gap-1 rounded bg-white/10 px-1.5 py-0.5 text-[10px] normal-case tracking-normal text-slate-200"
              >
                <Filter className="h-3 w-3" />
                {OUTCOME_LABEL[outcomeFilter]} ✕
              </button>
            ) : null}
          </h2>

          <ul className="mt-2 space-y-1.5">
            {recent.map((row) => (
              <li key={row.id} className="rounded-lg bg-white/5 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-white">
                    {row.symbol}
                  </span>
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] ${outcomeTone(row.outcome)}`}
                  >
                    {OUTCOME_LABEL[row.outcome]}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-slate-400">
                  {row.strategy} · {row.timeframe} · {row.direction}
                  {row.market_regime ? ` · ${row.market_regime}` : ""}
                </p>
                {row.reject_reason ? (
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
            ))}
          </ul>

          {recent.length === 0 ? (
            <p className="mt-2 text-xs text-slate-500">
              No signals match this filter.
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
