"use client";

import {
  Activity,
  BrainCircuit,
  Info,
  SearchCheck,
} from "lucide-react";

import Link from "next/link";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { apiRequest } from "@/lib/forex-api";
import {
  formatRelativeTime,
  formatSyncTime,
  useNow,
} from "@/lib/freshness";
import { subscribeToRealtime } from "@/lib/realtime";

type ActivityDecision = {
  symbol: string;
  strategy: string;
  status: string;
  direction: string;
  decision_at: string;
  result: string | null;
};

type ActivityResponse = {
  counts: {
    approved: number;
    rejected: number;
    executed: number;
    open: number;
    closed: number;
  };
  signals: ActivityDecision[];
};

// A LOSS must never share the profit colour. Results come from the post-trade
// learning sample (WIN / LOSS / BREAKEVEN); without one the decision status is
// shown instead (OPEN, CLOSED, REJECTED, ERROR, ...).
function outcomeClass(label: string) {
  switch (label) {
    case "WIN":
      return "text-[#00d9b5]";
    case "LOSS":
      return "text-[#ff5263]";
    case "REJECTED":
    case "ERROR":
      return "text-[#ffad32]";
    default:
      return "text-[#8294af]";
  }
}

export default function AiActivity() {
  const { selectedAccount } = useSelectedAccount();
  const { t, locale } = useLocalization();
  const now = useNow();
  const [data, setData] = useState<ActivityResponse | null>(null);
  const [error, setError] = useState("");
  const [isLoading, setIsLoading] = useState(false);

  // Depend on the id, not the account object: the provider hands out a new
  // object on every accounts refresh, which would refetch for nothing.
  const accountId = selectedAccount?.id ?? null;

  // Requests are not cancelled and realtime events can start a new one while
  // another is in flight. Only the newest request may write state, otherwise a
  // slow response for the previous account paints its decisions under this one.
  const requestIdRef = useRef(0);

  const loadActivity = useCallback(async () => {
    const requestId = ++requestIdRef.current;
    const isCurrent = () => requestIdRef.current === requestId;

    if (!accountId) {
      setData(null);
      setError("");
      setIsLoading(false);
      return;
    }

    setError("");
    setIsLoading(true);

    try {
      const response = await apiRequest<ActivityResponse>(
        `/ai/mt5-accounts/${accountId}/runtime-decisions`,
      );

      if (!isCurrent()) return;

      setData(response);
    } catch (caught) {
      if (!isCurrent()) return;

      setError(
        caught instanceof Error
          ? caught.message
          : t("ai.loadFailed"),
      );
    } finally {
      if (isCurrent()) {
        setIsLoading(false);
      }
    }
  }, [accountId, t]);

  // Drop the previous account's decisions and error as soon as the account
  // changes. Declared before the loading effect so it runs first.
  useEffect(() => {
    setData(null);
    setError("");
  }, [accountId]);

  useEffect(() => {
    void loadActivity();
    return subscribeToRealtime(
      ["signals", "trades", "analytics"],
      () => void loadActivity(),
    );
  }, [loadActivity]);

  const latest = data?.signals?.slice(0, 3) ?? [];

  const lastUpdate = formatRelativeTime(
    selectedAccount?.last_synced_at ?? null,
    locale,
    now,
  );

  const resultLabel = (decision: ActivityDecision) => {
    const label = (decision.result ?? decision.status ?? "")
      .toString()
      .toUpperCase();
    const key = `ai.result.${label}`;
    const translated = t(key);

    return {
      raw: label,
      text: translated === key ? label : translated,
    };
  };

  return (
    <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
      <div className="mb-3 flex items-center gap-2">
        <BrainCircuit
          size={18}
          className="text-[#4f8cff]"
        />

        <h2 className="text-base font-bold">
          {t("ai.title")}
        </h2>
      </div>

      <div className="rounded-2xl border border-[#1d2c45] bg-[#091323] p-5">
        {!selectedAccount ? (
          <p className="text-xs text-[#8294af]">
            {t("ai.selectAccount")}
          </p>
        ) : error ? (
          <p className="text-xs text-[#ffad32]">{error}</p>
        ) : isLoading && !data ? (
          <p className="text-xs text-[#8294af]">
            {t("common.loading")}
          </p>
        ) : latest.length === 0 ? (
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#4f8cff]/10 text-[#4f8cff]">
            <Info size={17} />
          </span>

          <div>
            <p className="text-sm font-semibold text-white">
              {t("ai.noDecisions")}
            </p>

            <p className="mt-1 text-xs leading-5 text-[#8294af]">
              {t("ai.noDecisionsHint")}
            </p>

            <p className="mt-1 text-xs leading-5 text-[#8294af]">
              {lastUpdate
                ? t("status.lastUpdate").replace("{time}", lastUpdate)
                : t("status.neverSynced")}
            </p>
          </div>
        </div>
        ) : (
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs text-[#8294af]">
              <Activity size={14} className="text-[#00d9b5]" />
              <span>
                {data?.counts.executed ?? 0} {t("ai.executedClosed")} · {data?.counts.closed ?? 0} {t("ai.closed")}
              </span>
            </div>
            {latest.map((decision) => {
              const outcome = resultLabel(decision);
              const decidedAt = formatSyncTime(
                decision.decision_at,
                locale,
                now,
              );

              return (
                <div
                  key={`${decision.symbol}-${decision.decision_at}-${decision.strategy}`}
                  className="flex items-center justify-between gap-3 rounded-xl border border-[#1d2c45] bg-[#0c1628] px-3 py-2"
                >
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-white">
                      {decision.symbol} · {decision.direction.toUpperCase()}
                    </p>
                    <p className="truncate text-[10px] text-[#8294af]">
                      {decision.strategy}
                      {decidedAt ? ` · ${decidedAt}` : ""}
                    </p>
                  </div>
                  <span
                    className={`shrink-0 text-[10px] font-bold ${outcomeClass(outcome.raw)}`}
                  >
                    {outcome.text}
                  </span>
                </div>
              );
            })}
          </div>
        )}

        <Link
          href="/diagnostics"
          className="mt-3 flex items-center justify-center gap-1.5 rounded-xl border border-[#1d2c45] bg-[#0c1628] px-3 py-2 text-[11px] text-[#8294af] transition hover:text-white"
        >
          <SearchCheck size={13} />
          {t("ai.whyNoTrade")}
        </Link>
      </div>
    </section>
  );
}
