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
  useState,
} from "react";

import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { apiRequest } from "@/lib/forex-api";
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

export default function AiActivity() {
  const { selectedAccount } = useSelectedAccount();
  const { t } = useLocalization();
  const [data, setData] = useState<ActivityResponse | null>(null);
  const [error, setError] = useState("");

  const loadActivity = useCallback(async () => {
    if (!selectedAccount) {
      setData(null);
      return;
    }

    try {
      const response = await apiRequest<ActivityResponse>(
        `/ai/mt5-accounts/${selectedAccount.id}/runtime-decisions`,
      );
      setData(response);
      setError("");
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : t("ai.loadFailed"),
      );
    }
  }, [selectedAccount]);

  useEffect(() => {
    void loadActivity();
    return subscribeToRealtime(
      ["signals", "trades", "analytics"],
      () => void loadActivity(),
    );
  }, [loadActivity]);

  const latest = data?.signals?.slice(0, 3) ?? [];

  return (
    <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
      <div className="mb-3 flex items-center gap-2">
        <BrainCircuit
          size={18}
          className="text-[#4f8cff]"
        />

        <h2 className="text-base font-bold">
          AI Activity
        </h2>
      </div>

      <div className="rounded-2xl border border-[#1d2c45] bg-[#091323] p-5">
        {error ? (
          <p className="text-xs text-[#ffad32]">{error}</p>
        ) : !selectedAccount ? (
          <p className="text-xs text-[#8294af]">
            Select an MT5 account to view live AI activity.
          </p>
        ) : latest.length === 0 ? (
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#4f8cff]/10 text-[#4f8cff]">
            <Info size={17} />
          </span>

          <div>
            <p className="text-sm font-semibold text-white">
              {t("ai.noActivity")}
            </p>

            <p className="mt-1 text-xs leading-5 text-[#8294af]">
              {t("ai.waitingFirst")}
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
            {latest.map((decision) => (
              <div
                key={`${decision.symbol}-${decision.decision_at}-${decision.strategy}`}
                className="flex items-center justify-between rounded-xl border border-[#1d2c45] bg-[#0c1628] px-3 py-2"
              >
                <div>
                  <p className="text-xs font-semibold text-white">
                    {decision.symbol} · {decision.direction.toUpperCase()}
                  </p>
                  <p className="text-[10px] text-[#8294af]">
                    {decision.strategy}
                  </p>
                </div>
                <span className="text-[10px] font-bold text-[#00d9b5]">
                  {(decision.result ?? decision.status).toUpperCase()}
                </span>
              </div>
            ))}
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
