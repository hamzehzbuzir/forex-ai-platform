"use client";

import { useState } from "react";
import {
  ChartCandlestick,
  ChevronDown,
  RefreshCw,
  TriangleAlert,
  UserRound,
  WifiOff,
} from "lucide-react";

import { SUPPORT_PATH } from "@/components/accounts/AccountSetup";
import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { useRealtimeStatus } from "@/components/providers/realtime-provider";
import { useMt5ConnectAvailability } from "@/hooks/use-mt5-connect-availability";
import { useAuth } from "@/lib/auth-context";
import type { MT5Account, TradingMode } from "@/lib/forex-api";
import {
  formatRelativeTime,
  formatSyncTime,
  getAccountFreshness,
  isAccountLive,
  useNow,
} from "@/lib/freshness";
import NotificationBell from "@/components/notifications/NotificationBell";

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
    // Fall back to a plain number if broker currency is unsupported.
  }

  return new Intl.NumberFormat(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

function modeTagClass(mode: TradingMode) {
  return mode === "LIVE"
    ? "bg-[#ffad32]/10 text-[#ffad32]"
    : "bg-[#4f8cff]/10 text-[#4f8cff]";
}

function AccountOption({
  account,
  isSelected,
  now,
  onSelect,
}: {
  account: MT5Account;
  isSelected: boolean;
  now: number;
  onSelect: () => void;
}) {
  const { t, locale } = useLocalization();

  const connected =
    account.connection_status === "CONNECTED";
  const freshness = getAccountFreshness(account, now);

  // connection_status stays CONNECTED after the trading engine stops, so the
  // badge reports how old the snapshot is instead.
  const badge = !connected
    ? {
        label: t("status.badge.disconnected"),
        className: "bg-[#ffad32]/10 text-[#ffad32]",
      }
    : freshness === "live"
      ? {
          label: t("status.badge.live"),
          className: "bg-[#00d9b5]/10 text-[#00d9b5]",
        }
      : {
          label: t(`status.badge.${freshness}`),
          className: "bg-[#ffad32]/10 text-[#ffad32]",
        };

  const relative = formatRelativeTime(
    account.last_synced_at,
    locale,
    now,
  );

  return (
    <button
      type="button"
      onClick={onSelect}
      className={`w-full rounded-xl border p-3 text-left transition ${
        isSelected
          ? "border-[#00d9b5]/50 bg-[#00d9b5]/10"
          : "border-[#1d2c45] bg-[#091323] hover:border-[#00d9b5]/30"
      }`}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-xs font-bold text-white">
            {account.account_name}
          </p>

          <p className="mt-1 truncate text-[10px] text-[#8294af]">
            {account.masked_account_number}
            {" · "}
            {account.server_name}
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <span
            className={`rounded-full px-2 py-1 text-[8px] font-bold ${modeTagClass(
              account.trading_mode,
            )}`}
          >
            {t(`status.tag.${account.trading_mode}`)}
          </span>

          <span
            title={
              relative
                ? t("status.lastUpdate").replace("{time}", relative)
                : t("status.neverSynced")
            }
            className={`rounded-full px-2 py-1 text-[8px] font-bold ${badge.className}`}
          >
            {badge.label}
          </span>
        </div>
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2">
        <div className="rounded-lg bg-[#07101f] px-2 py-2">
          <p className="text-[8px] uppercase tracking-wide text-[#60718c]">
            {t("metrics.balance")}
          </p>
          <p className="mt-1 text-[10px] font-semibold text-white">
            {formatMoney(
              account.balance,
              account.currency,
            )}
          </p>
        </div>

        <div className="rounded-lg bg-[#07101f] px-2 py-2">
          <p className="text-[8px] uppercase tracking-wide text-[#60718c]">
            {t("dashboard.equity")}
          </p>
          <p className="mt-1 text-[10px] font-semibold text-white">
            {formatMoney(
              account.equity,
              account.currency,
            )}
          </p>
        </div>
      </div>
    </button>
  );
}

export default function MobileHeader() {
  const { t, locale } = useLocalization();
  const realtimeStatus = useRealtimeStatus();
  const auth = useAuth();
  const {
    accounts,
    selectedAccount,
    selectedAccountId,
    isLoading,
    errorMessage,
    selectAccount,
    refreshAccounts,
  } = useSelectedAccount();

  const [selectorOpen, setSelectorOpen] =
    useState(false);
  const { available: connectAvailable } =
    useMt5ConnectAvailability();

  const now = useNow();

  const connected =
    selectedAccount?.connection_status ===
    "CONNECTED";

  // Shared with DashboardHeader: connected, a recent MT5 snapshot and an
  // open realtime stream.
  const isLive = isAccountLive(
    selectedAccount,
    now,
    realtimeStatus === "live",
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

  // The provider leaves `accounts` empty when the very first load fails, which
  // otherwise reads as "you have no accounts".
  const accountsLoadFailed =
    Boolean(errorMessage) && accounts.length === 0;

  const authReconnecting = Boolean(
    auth.connectionError,
  );
  const retryConnection = auth.retry;

  const statusText =
    isLoading && !selectedAccount
      ? t("header.loadingAccount")
      : !selectedAccount
        ? accountsLoadFailed
          ? t("status.accountsLoadFailed")
          : t("header.noAccountSelected")
        : !connected
          ? t("header.accountDisconnected")
          : isLive
            ? t("status.liveConnected").replace(
                "{mode}",
                t(`status.mode.${selectedAccount.trading_mode}`),
              )
            : relativeSync
              ? t("status.lastUpdate").replace(
                  "{time}",
                  relativeSync,
                )
              : t("status.neverSynced");

  const statusTone = isLive
    ? "text-[#8294af]"
    : selectedAccount
      ? "text-[#ffad32]"
      : accountsLoadFailed
        ? "text-[#ff9aa5]"
        : "text-[#8294af]";

  const dotClass = isLive
    ? "bg-[#00d9b5] shadow-[0_0_12px_#00d9b5]"
    : accountsLoadFailed
      ? "bg-[#ff5263]"
      : "bg-[#ffad32]";

  return (
    <header className="relative z-40 border-b border-[#1d2c45] bg-[#060d1a] px-4 pb-3 pt-[max(1rem,env(safe-area-inset-top))]">
      <div className="flex items-center justify-between">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-[#00d9b5]/30 bg-[#00d9b5]/10">
            <ChartCandlestick
              size={24}
              className="text-[#00d9b5]"
            />
          </div>

          <div className="min-w-0">
            <h1 className="text-lg font-extrabold tracking-tight">
              Forex
              <span className="text-[#00d9b5]">
                AI
              </span>
            </h1>

            <div
              className={`mt-0.5 flex items-center gap-1.5 text-[11px] ${statusTone}`}
              title={absoluteSync || undefined}
            >
              <span
                className={`h-2 w-2 shrink-0 rounded-full ${dotClass}`}
              />

              <span className="truncate">
                {statusText}
              </span>
            </div>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            aria-label={t("header.refreshAccounts")}
            title={t("header.refreshAccounts")}
            disabled={isLoading}
            onClick={() => void refreshAccounts()}
            className="flex h-10 w-10 items-center justify-center rounded-full border border-[#1d2c45] bg-[#0c1628] text-[#8294af] transition hover:border-[#00d9b5]/50 hover:text-white disabled:opacity-50"
          >
            <RefreshCw
              size={17}
              className={
                isLoading ? "animate-spin" : ""
              }
            />
          </button>

          <NotificationBell />

          <a
            href="/profile"
            aria-label={t("header.userProfile")}
            title={t("header.profile")}
            className="flex h-10 w-10 items-center justify-center rounded-full border border-[#1d2c45] bg-[#111e34] text-white transition hover:border-[#00d9b5]/50 active:scale-95"
          >
            <UserRound size={18} />
          </a>
        </div>
      </div>

      {authReconnecting ? (
        <div
          role="status"
          aria-live="polite"
          className="mt-3 flex items-center justify-between gap-3 rounded-xl border border-[#ffad32]/25 bg-[#ffad32]/10 p-3"
        >
          <div className="flex min-w-0 items-start gap-2">
            <WifiOff
              size={15}
              className="mt-0.5 shrink-0 text-[#ffad32]"
            />

            <div className="min-w-0">
              <p className="text-xs font-semibold text-[#ffad32]">
                {t("status.reconnecting")}
              </p>

              <p className="mt-1 text-[11px] leading-4 text-[#8294af]">
                {t("status.reconnectingHint")}
              </p>
            </div>
          </div>

          {retryConnection && (
            <button
              type="button"
              onClick={() => void retryConnection()}
              className="min-h-10 shrink-0 rounded-lg border border-[#ffad32]/40 px-3 text-xs font-semibold text-[#ffad32] transition hover:bg-[#ffad32]/10"
            >
              {t("status.retry")}
            </button>
          )}
        </div>
      ) : errorMessage ? (
        <div
          role="alert"
          className="mt-3 flex items-center justify-between gap-3 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3"
        >
          <div className="flex min-w-0 items-start gap-2">
            <TriangleAlert
              size={15}
              className="mt-0.5 shrink-0 text-[#ff9aa5]"
            />

            <div className="min-w-0">
              <p className="text-xs font-semibold text-[#ff9aa5]">
                {accounts.length === 0
                  ? t("status.accountsLoadFailed")
                  : t("status.accountsRefreshFailed")}
              </p>

              <p className="mt-1 break-words text-[11px] leading-4 text-[#8294af]">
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
      ) : null}

      <div className="relative mt-4">
        <button
          type="button"
          aria-expanded={selectorOpen}
          onClick={() =>
            setSelectorOpen((current) => !current)
          }
          className="flex w-full items-center justify-between gap-3 rounded-2xl border border-[#1d2c45] bg-[#0c1628] px-3 py-3 text-left transition hover:border-[#00d9b5]/40"
        >
          {selectedAccount ? (
            <>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <p className="truncate text-xs font-bold text-white">
                    {selectedAccount.account_name}
                  </p>

                  <span
                    className={`rounded-full px-2 py-0.5 text-[8px] font-bold ${modeTagClass(
                      selectedAccount.trading_mode,
                    )}`}
                  >
                    {t(`status.tag.${selectedAccount.trading_mode}`)}
                  </span>
                </div>

                <p className="mt-1 truncate text-[10px] text-[#8294af]">
                  {selectedAccount.masked_account_number}
                  {" · "}
                  {selectedAccount.broker_name}
                </p>
              </div>

              <div className="shrink-0 text-right">
                <p className="text-xs font-bold text-white">
                  {formatMoney(
                    selectedAccount.equity,
                    selectedAccount.currency,
                  )}
                </p>

                <p className="mt-1 text-[9px] text-[#8294af]">
                  {t("dashboard.equity")}
                  {selectedAccount.leverage !== null
                    ? ` · 1:${selectedAccount.leverage}`
                    : ""}
                </p>
              </div>
            </>
          ) : (
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold text-white">
                {t("header.selectAccount")}
              </p>

              <p className="mt-1 text-[10px] text-[#8294af]">
                {accounts.length === 0
                  ? accountsLoadFailed
                    ? t("status.accountsLoadFailed")
                    : t("header.noSavedAccounts")
                  : t("header.accountsAvailable").replace(
                      "{count}",
                      String(accounts.length),
                    )}
              </p>
            </div>
          )}

          <ChevronDown
            size={17}
            className={`shrink-0 text-[#8294af] transition ${
              selectorOpen ? "rotate-180" : ""
            }`}
          />
        </button>

        {selectorOpen && (
          <div className="absolute left-0 right-0 top-[calc(100%+8px)] z-50 rounded-2xl border border-[#1d2c45] bg-[#0c1628] p-3 shadow-2xl shadow-black/40">
            <div className="mb-3 flex items-center justify-between">
              <div>
                <p className="text-xs font-bold text-white">
                  {t("nav.accounts")}
                </p>

                <p className="mt-1 text-[9px] text-[#8294af]">
                  {t("header.selectorHint")}
                </p>
              </div>

              <span className="rounded-full bg-[#091323] px-2 py-1 text-[9px] text-[#8294af]">
                {t("header.accountsCount").replace(
                  "{count}",
                  String(accounts.length),
                )}
              </span>
            </div>

            {accounts.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#1d2c45] bg-[#091323] p-4 text-center">
                <p className="text-xs font-semibold text-white">
                  {accountsLoadFailed
                    ? t("status.accountsLoadFailed")
                    : t("header.noAccounts")}
                </p>

                {accountsLoadFailed ? (
                  <p className="mt-1 text-[10px] text-[#8294af]">
                    {errorMessage}
                  </p>
                ) : connectAvailable === true ? (
                  <a
                    href="/settings"
                    className="mt-1 inline-block text-[10px] text-[#4f8cff] underline-offset-2 hover:underline"
                  >
                    {t("header.addFromSettings")}
                  </a>
                ) : connectAvailable === false ? (
                  // Pilot: users cannot add accounts in Settings.
                  <a
                    href={SUPPORT_PATH}
                    className="mt-1 inline-block text-[10px] text-[#4f8cff] underline-offset-2 hover:underline"
                  >
                    {t("header.askTeamToConnect")}
                  </a>
                ) : null}
              </div>
            ) : (
              <div className="max-h-[320px] space-y-2 overflow-y-auto">
                {accounts.map((account) => (
                  <AccountOption
                    key={account.id}
                    account={account}
                    now={now}
                    isSelected={
                      account.id === selectedAccountId
                    }
                    onSelect={() => {
                      selectAccount(account.id);
                      setSelectorOpen(false);
                    }}
                  />
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {selectedAccount && (
        <div className="mt-3 grid grid-cols-3 gap-2">
          <div className="rounded-xl border border-[#1d2c45] bg-[#091323] px-3 py-2">
            <p className="text-[8px] uppercase tracking-wide text-[#60718c]">
              {t("metrics.balance")}
            </p>
            <p className="mt-1 truncate text-[10px] font-bold text-white">
              {formatMoney(
                selectedAccount.balance,
                selectedAccount.currency,
              )}
            </p>
          </div>

          <div className="rounded-xl border border-[#1d2c45] bg-[#091323] px-3 py-2">
            <p className="text-[8px] uppercase tracking-wide text-[#60718c]">
              {t("dashboard.equity")}
            </p>
            <p className="mt-1 truncate text-[10px] font-bold text-[#00d9b5]">
              {formatMoney(
                selectedAccount.equity,
                selectedAccount.currency,
              )}
            </p>
          </div>

          <div className="rounded-xl border border-[#1d2c45] bg-[#091323] px-3 py-2">
            <p className="text-[8px] uppercase tracking-wide text-[#60718c]">
              {t("metrics.freeMargin")}
            </p>
            <p className="mt-1 truncate text-[10px] font-bold text-white">
              {formatMoney(
                selectedAccount.margin_free,
                selectedAccount.currency,
              )}
            </p>
          </div>
        </div>
      )}

    </header>
  );
}
