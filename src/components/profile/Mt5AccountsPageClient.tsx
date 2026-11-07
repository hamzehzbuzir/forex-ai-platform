"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ChevronRight,
  Link2,
  Server,
  ShieldCheck,
  Unplug,
} from "lucide-react";

import {
  ConnectCheckNote,
  PilotConnectNotice,
} from "@/components/accounts/AccountSetup";
import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useLocalization } from "@/components/providers/localization-provider";
import { useMt5ConnectAvailability } from "@/hooks/use-mt5-connect-availability";
import { navigateTo } from "@/lib/hard-navigation";
import {
  apiErrorText,
  apiRequest,
  type MT5AccountListResponse,
} from "@/lib/forex-api";

export default function Mt5AccountsPageClient() {
  const { t } = useLocalization();
  // null until /health has answered; a failed check is retried, never read
  // as "the team connects accounts".
  const { available: connectAvailable, checkFailed } =
    useMt5ConnectAvailability();
  const [data, setData] = useState<MT5AccountListResponse>({
    accounts: [],
    used: 0,
    limit: 0,
  });
  // The raw error, translated at render time.
  const [loadError, setLoadError] = useState<{ error: unknown } | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const loadAccounts = useCallback(async () => {
    setLoadError(null);
    try {
      setData(await apiRequest<MT5AccountListResponse>("/mt5-accounts"));
    } catch (error) {
      setLoadError({ error });
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAccounts();
  }, [loadAccounts]);

  const connectedCount = useMemo(
    () =>
      data.accounts.filter((account) => account.connection_status === "CONNECTED")
        .length,
    [data],
  );
  const realMoneyCount = useMemo(
    () => data.accounts.filter((account) => account.trading_mode === "LIVE").length,
    [data],
  );

  const noAccounts = !isLoading && data.accounts.length === 0;

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title={t("profile.mt5Accounts")}
        subtitle={t("mt5Page.subtitle")}
      />

      <section className="mt-5 grid grid-cols-3 gap-2">
        <Metric value={data.used} label={t("mt5Page.total")} />
        <Metric
          value={connectedCount}
          label={t("profile.connected")}
          className="text-[#00d9b5]"
        />
        <Metric
          value={realMoneyCount}
          label={t("profile.live")}
          className="text-[#ffad32]"
        />
      </section>

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-4">
        {isLoading ? (
          <div className="h-44 animate-pulse rounded-2xl bg-[#091323]" />
        ) : data.accounts.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] px-4 py-10 text-center">
            <Unplug size={28} className="mx-auto text-[#55657d]" />
            <p className="mt-3 text-sm font-semibold">{t("settings.noAccounts")}</p>
            {connectAvailable === true && (
              <p className="mt-1 text-xs text-[#8294af]">
                {t("mt5Page.addFromSettings")}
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
                className="flex w-full items-center gap-3 rounded-2xl border border-[#1d2c45] bg-[#091323] p-3 text-start transition hover:border-[#00d9b5]/40"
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
                      {t(`settingsPage.status.${account.connection_status}`)}
                    </span>
                  </div>
                  <p className="mt-1 truncate text-[10px] text-[#8294af]">
                    {account.broker_name} · {account.server_name}
                  </p>
                  <p className="mt-1 text-[10px] text-[#8294af]">
                    {account.masked_account_number} ·{" "}
                    {t(`settingsPage.mode.${account.trading_mode}`)}
                  </p>
                </div>
                <ChevronRight
                  size={17}
                  className="shrink-0 text-[#8294af] rtl:rotate-180"
                />
              </button>
            ))}
          </div>
        )}

        {loadError && (
          <div
            role="alert"
            className="mt-4 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs text-[#ff9aa5]"
          >
            {apiErrorText(
              loadError.error,
              t,
              t("settingsPage.error.loadAccounts"),
            )}
          </div>
        )}

        {connectAvailable === false && noAccounts ? (
          // Settings cannot add an account while the connector is off, so
          // offer the team's real support channels (WhatsApp / email, from
          // the deployment's support settings) instead of a form that would
          // fail.
          <PilotConnectNotice className="mt-4" />
        ) : (
          <>
            <button
              type="button"
              onClick={() => navigateTo("/settings")}
              className="mt-4 flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f]"
            >
              <Server size={17} /> {t("mt5Page.manage")}
            </button>
            {connectAvailable === null && noAccounts && (
              <ConnectCheckNote checkFailed={checkFailed} className="mt-2" />
            )}
          </>
        )}
        <p className="mt-2 text-center text-[10px] text-[#8294af]">
          {t("mt5Page.accountsUsed")
            .replace("{used}", String(data.used))
            .replace("{limit}", String(data.limit))}
        </p>
      </section>

      <div className="mt-5 flex items-start gap-3 rounded-[20px] border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4">
        <ShieldCheck size={19} className="mt-0.5 shrink-0 text-[#4f8cff]" />
        <p className="text-[10px] leading-5 text-[#8294af]">
          {t("mt5Page.securityNote")}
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
