"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ChevronRight,
  LifeBuoy,
  Link2,
  Server,
  ShieldCheck,
  Unplug,
} from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useLocalization } from "@/components/providers/localization-provider";
import { navigateTo } from "@/lib/hard-navigation";
import {
  ForexApiError,
  apiRequest,
  type MT5AccountListResponse,
} from "@/lib/forex-api";

// GET /health. A backend without mt5_connect_available is treated as
// "not available" so the app never sends users to a form that cannot work.
type HealthStatus = {
  mt5_connect_available?: boolean;
};

export default function Mt5AccountsPageClient() {
  const { t } = useLocalization();
  const [connectAvailable, setConnectAvailable] = useState<boolean | null>(
    null,
  );
  const [data, setData] = useState<MT5AccountListResponse>({
    accounts: [],
    used: 0,
    limit: 0,
  });
  const [errorMessage, setErrorMessage] = useState("");
  const [isLoading, setIsLoading] = useState(true);

  const loadAccounts = useCallback(async () => {
    setErrorMessage("");
    try {
      setData(await apiRequest<MT5AccountListResponse>("/mt5-accounts"));
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Could not load MT5 accounts.",
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAccounts();
  }, [loadAccounts]);

  useEffect(() => {
    let cancelled = false;
    apiRequest<HealthStatus>("/health")
      .then((health) => {
        if (!cancelled) setConnectAvailable(health.mt5_connect_available === true);
      })
      .catch(() => {
        if (!cancelled) setConnectAvailable(false);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  const connectedCount = useMemo(
    () =>
      data.accounts.filter((account) => account.connection_status === "CONNECTED")
        .length,
    [data],
  );
  const liveCount = useMemo(
    () => data.accounts.filter((account) => account.trading_mode === "LIVE").length,
    [data],
  );

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title="MT5 Accounts"
        subtitle="Review MetaTrader 5 accounts stored for this backend user."
      />

      <section className="mt-5 grid grid-cols-3 gap-2">
        <Metric value={data.used} label="Total" />
        <Metric value={connectedCount} label="Connected" className="text-[#00d9b5]" />
        <Metric value={liveCount} label="Live" className="text-[#ffad32]" />
      </section>

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-4">
        {isLoading ? (
          <div className="h-44 animate-pulse rounded-2xl bg-[#091323]" />
        ) : data.accounts.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] px-4 py-10 text-center">
            <Unplug size={28} className="mx-auto text-[#55657d]" />
            <p className="mt-3 text-sm font-semibold">{t("settings.noAccounts")}</p>
            {connectAvailable === false ? (
              <>
                <p className="mt-2 text-xs font-semibold text-white">
                  {t("settingsPage.pilot.title")}
                </p>
                <p className="mt-1 text-xs leading-5 text-[#8294af]">
                  {t("settingsPage.pilot.body")}
                </p>
              </>
            ) : (
              <p className="mt-1 text-xs text-[#8294af]">
                Add an existing broker account from Settings.
              </p>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            {data.accounts.map((account) => (
              <button
                key={account.id}
                type="button"
                onClick={() => navigateTo("/settings")}
                className="flex w-full items-center gap-3 rounded-2xl border border-[#1d2c45] bg-[#091323] p-3 text-left transition hover:border-[#00d9b5]/40"
              >
                <span
                  className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${
                    account.connection_status === "CONNECTED"
                      ? "bg-[#00d9b5]/10 text-[#00d9b5]"
                      : "bg-[#ffad32]/10 text-[#ffad32]"
                  }`}
                >
                  {account.connection_status === "CONNECTED" ? (
                    <Link2 size={18} />
                  ) : (
                    <Unplug size={18} />
                  )}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="truncate text-sm font-semibold">{account.account_name}</p>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[8px] font-bold ${
                        account.connection_status === "CONNECTED"
                          ? "bg-[#00d9b5]/10 text-[#00d9b5]"
                          : "bg-[#8294af]/10 text-[#8294af]"
                      }`}
                    >
                      {account.connection_status}
                    </span>
                  </div>
                  <p className="mt-1 truncate text-[10px] text-[#8294af]">
                    {account.broker_name} · {account.server_name}
                  </p>
                  <p className="mt-1 text-[10px] text-[#8294af]">
                    {account.masked_account_number} · {account.trading_mode}
                  </p>
                </div>
                <ChevronRight size={17} className="shrink-0 text-[#8294af]" />
              </button>
            ))}
          </div>
        )}

        {errorMessage && (
          <div className="mt-4 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs text-[#ff9aa5]">
            {errorMessage}
          </div>
        )}

        {connectAvailable === false && data.accounts.length === 0 && !isLoading ? (
          // Settings cannot add an account while the connector is off, so
          // point to the help page instead of to a form that would fail.
          // The support form there is saved on this device only, so the copy
          // must not promise that anyone will reply.
          <a
            href="/profile/support"
            className="mt-4 flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#4f8cff]/30 bg-[#4f8cff]/10 text-sm font-semibold text-[#8fb5ff]"
          >
            <LifeBuoy size={17} /> {t("settingsPage.pilot.helpLink")}
          </a>
        ) : (
          <button
            type="button"
            onClick={() => navigateTo("/settings")}
            className="mt-4 flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f]"
          >
            <Server size={17} /> Manage MT5 Accounts
          </button>
        )}
        <p className="mt-2 text-center text-[10px] text-[#8294af]">
          {data.used} of {data.limit} accounts used
        </p>
      </section>

      <div className="mt-5 flex items-start gap-3 rounded-[20px] border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4">
        <ShieldCheck size={19} className="mt-0.5 shrink-0 text-[#4f8cff]" />
        <p className="text-[10px] leading-5 text-[#8294af]">
          Account numbers are encrypted in the database and masked in this
          list. MT5 passwords are never stored.
        </p>
      </div>
    </div>
  );
}

function Metric({
  value,
  label,
  className = "text-white",
}: {
  value: number;
  label: string;
  className?: string;
}) {
  return (
    <div className="rounded-2xl border border-[#1d2c45] bg-[#0c1628] p-4 text-center">
      <p className={`text-xl font-bold ${className}`}>{value}</p>
      <p className="mt-1 text-[9px] uppercase text-[#8294af]">{label}</p>
    </div>
  );
}
