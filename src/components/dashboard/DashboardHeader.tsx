"use client";

import {
  BrainCircuit,
  LifeBuoy,
  RefreshCw,
  Server,
  Settings,
  TriangleAlert,
} from "lucide-react";

import { SUPPORT_PATH } from "@/components/accounts/AccountSetup";
import { useLocalization } from "@/components/providers/localization-provider";
import { useRealtimeStatus } from "@/components/providers/realtime-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { useMt5ConnectAvailability } from "@/hooks/use-mt5-connect-availability";
import type { TradingMode } from "@/lib/forex-api";
import {
  formatRelativeTime,
  formatSyncTime,
  getAccountFreshness,
  isAccountLive,
  useNow,
} from "@/lib/freshness";

function ModeTag({
  mode,
  label,
}: {
  mode: TradingMode;
  label: string;
}) {
  return (
    <span
      className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold tracking-wide ${
        mode === "LIVE"
          ? "bg-[#ffad32]/15 text-[#ffad32]"
          : "bg-[#4f8cff]/15 text-[#4f8cff]"
      }`}
    >
      {label}
    </span>
  );
}

// Sends new users to Settings only when they can add an account there.
// During the pilot (connecting turned off on the backend) the team connects
// accounts, so the card points to support instead; while that is still
// unknown it gives no instruction at all.
function FirstRunCard() {
  const { t } = useLocalization();
  const { available: connectAvailable } = useMt5ConnectAvailability();

  const title =
    connectAvailable === true
      ? t("dashboard.firstRunTitle")
      : t("dashboard.firstRunNoAccountTitle");

  const body =
    connectAvailable === true
      ? t("dashboard.firstRunBody")
      : connectAvailable === false
        ? t("dashboard.firstRunPilotBody")
        : t("dashboard.firstRunPendingBody");

  const expectations = [
    t("dashboard.firstRunStrategy"),
    t("dashboard.firstRunFrequency"),
    t("dashboard.firstRunDemo"),
    t("dashboard.firstRunNoGuarantee"),
  ];

  return (
    <div className="mt-4 rounded-2xl border border-[#4f8cff]/25 bg-[#4f8cff]/10 p-4">
      <p className="text-sm font-bold text-white">
        {title}
      </p>

      <p className="mt-1 text-xs leading-5 text-[#8294af]">
        {body}
      </p>

      <p className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-[#4f8cff]">
        {t("dashboard.firstRunExpect")}
      </p>

      <ul className="mt-2 space-y-1.5 text-xs leading-5 text-[#c5d0e0]">
        {expectations.map((line) => (
          <li key={line} className="flex gap-2">
            <span
              aria-hidden="true"
              className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#4f8cff]"
            />
            <span>{line}</span>
          </li>
        ))}
      </ul>

      {connectAvailable === true && (
        <a
          href="/settings"
          className="mt-4 flex min-h-10 items-center justify-center gap-2 rounded-xl bg-[#4f8cff] px-4 text-sm font-semibold text-white transition hover:bg-[#3f7aea]"
        >
          <Settings size={16} />
          {t("dashboard.openSettings")}
        </a>
      )}

      {connectAvailable === false && (
        <a
          href={SUPPORT_PATH}
          className="mt-4 flex min-h-10 items-center justify-center gap-2 rounded-xl bg-[#4f8cff] px-4 text-sm font-semibold text-white transition hover:bg-[#3f7aea]"
        >
          <LifeBuoy size={16} />
          {t("accounts.contactSupport")}
        </a>
      )}
    </div>
  );
}

export default function DashboardHeader() {
  const { t, locale } = useLocalization();
  const realtimeStatus = useRealtimeStatus();

  const {
    accounts,
    selectedAccount,
    isLoading,
    errorMessage,
    refreshAccounts,
  } = useSelectedAccount();

  const now = useNow();

  const connected =
    selectedAccount?.connection_status === "CONNECTED";

  const freshness = getAccountFreshness(
    selectedAccount,
    now,
  );

  const lastSyncedAt =
    selectedAccount?.last_synced_at ?? null;

  const relativeSync = formatRelativeTime(
    lastSyncedAt,
    locale,
    now,
  );

  const absoluteSync = formatSyncTime(
    lastSyncedAt,
    locale,
    now,
  );

  // `accounts` is still empty when the very first load failed, so an error
  // must win over the "no accounts" first-run card.
  const loadFailed =
    Boolean(errorMessage) && accounts.length === 0;

  const showFirstRun =
    !isLoading &&
    !errorMessage &&
    accounts.length === 0;

  // Same rule as MobileHeader, which sits right above this card: a recent
  // snapshot alone is not "live" while the realtime stream reconnects.
  const streamLive = realtimeStatus === "live";
  const isLive = isAccountLive(selectedAccount, now, streamLive);

  const subtitle = selectedAccount
    ? t("dashboard.snapshotFor").replace(
        "{account}",
        selectedAccount.masked_account_number,
      )
    : loadFailed
      ? t("status.accountsLoadFailed")
      : showFirstRun
        ? t("dashboard.noAccountsHint")
        : t("dashboard.selectAccountHint");

  let statusTitle: string;
  let statusDetail: string;

  if (!selectedAccount) {
    statusTitle = isLoading
      ? t("header.loadingAccount")
      : t("status.noAccountSelectedTitle");
    statusDetail = t("status.waitingSelection");
  } else {
    const brokerLine = `${selectedAccount.broker_name} · ${selectedAccount.server_name}`;

    if (!connected) {
      statusTitle = t("status.disconnectedTitle");
      statusDetail = relativeSync
        ? `${t("status.lastUpdate").replace("{time}", relativeSync)} · ${brokerLine}`
        : brokerLine;
    } else if (!lastSyncedAt || !absoluteSync) {
      statusTitle = t("status.dashNeverSynced");
      statusDetail = brokerLine;
    } else if (isLive) {
      statusTitle = t("status.dashLive");
      statusDetail = `${t("status.updated").replace("{time}", relativeSync)} · ${brokerLine}`;
    } else if (freshness === "live") {
      // Fresh snapshot, but this page would not hear about the next one.
      statusTitle = t("status.dashReconnecting");
      statusDetail = `${t("status.lastUpdate").replace("{time}", relativeSync)} · ${brokerLine}`;
    } else if (freshness === "delayed") {
      statusTitle = t("status.dashDelayed");
      statusDetail = `${t("status.lastUpdate").replace("{time}", relativeSync)} · ${brokerLine}`;
    } else {
      statusTitle = t("status.dashStale").replace(
        "{date}",
        absoluteSync,
      );
      statusDetail = `${t("status.lastUpdate").replace("{time}", relativeSync)} · ${brokerLine}`;
    }
  }

  return (
    <section>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <BrainCircuit
              className="shrink-0 text-[#00d9b5]"
              size={22}
            />

            <h2 className="text-2xl font-bold tracking-tight">
              {t("dashboard.title")}
            </h2>
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-2">
            {selectedAccount && (
              <ModeTag
                mode={selectedAccount.trading_mode}
                label={t(`status.tag.${selectedAccount.trading_mode}`)}
              />
            )}

            <p className="text-sm leading-5 text-[#8294af]">
              {subtitle}
            </p>
          </div>
        </div>

        <button
          type="button"
          aria-label={t("dashboard.refresh")}
          onClick={() => void refreshAccounts()}
          disabled={isLoading}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#1d2c45] bg-[#0c1628] text-[#8294af] transition hover:border-[#00d9b5]/50 hover:text-white disabled:cursor-wait disabled:opacity-50"
        >
          <RefreshCw
            size={17}
            className={isLoading ? "animate-spin" : ""}
          />
        </button>
      </div>

      {loadFailed ? (
        <div
          role="alert"
          className="mt-4 flex items-center justify-between gap-3 rounded-2xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3"
        >
          <div className="flex min-w-0 items-center gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#ff5263]/15 text-[#ff9aa5]">
              <TriangleAlert size={18} />
            </span>

            <div className="min-w-0">
              <p className="text-sm font-bold text-[#ff9aa5]">
                {t("status.accountsLoadFailed")}
              </p>

              <p className="break-words text-[11px] text-[#8294af]">
                {errorMessage}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => void refreshAccounts()}
            disabled={isLoading}
            className="min-h-10 shrink-0 rounded-lg border border-[#ff5263]/40 px-3 text-xs font-semibold text-[#ff9aa5] transition hover:bg-[#ff5263]/10 disabled:opacity-50"
          >
            {t("status.retry")}
          </button>
        </div>
      ) : showFirstRun ? (
        <FirstRunCard />
      ) : (
        <div
          className={`mt-4 flex items-center justify-between gap-3 rounded-2xl border p-3 ${
            isLive
              ? "border-[#00d9b5]/25 bg-[#00d9b5]/10"
              : "border-[#ffad32]/25 bg-[#ffad32]/10"
          }`}
        >
          <div className="flex min-w-0 items-center gap-3">
            <span
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${
                isLive
                  ? "bg-[#00d9b5]/15 text-[#00d9b5]"
                  : "bg-[#ffad32]/15 text-[#ffad32]"
              }`}
            >
              <Server size={19} />
            </span>

            <div className="min-w-0">
              <p
                className={`text-sm font-bold ${
                  isLive
                    ? "text-[#00d9b5]"
                    : "text-[#ffad32]"
                }`}
                title={absoluteSync || undefined}
              >
                {statusTitle}
              </p>

              <p className="text-[11px] text-[#8294af]">
                {statusDetail}
              </p>
            </div>
          </div>

          <span
            className={`h-2.5 w-2.5 shrink-0 rounded-full ${
              isLive
                ? "bg-[#00d9b5] shadow-[0_0_14px_#00d9b5]"
                : "bg-[#ffad32]"
            }`}
          />
        </div>
      )}
    </section>
  );
}
