"use client";

import { useState } from "react";
import {
  Bell,
  ChartCandlestick,
  ChevronDown,
  RefreshCw,
  UserRound,
} from "lucide-react";

import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { useRealtimeStatus } from "@/components/providers/realtime-provider";
import type { MT5Account } from "@/lib/forex-api";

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

function AccountOption({
  account,
  isSelected,
  onSelect,
}: {
  account: MT5Account;
  isSelected: boolean;
  onSelect: () => void;
}) {
  const connected =
    account.connection_status === "CONNECTED";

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

        <span
          className={`shrink-0 rounded-full px-2 py-1 text-[8px] font-bold ${
            connected
              ? "bg-[#00d9b5]/10 text-[#00d9b5]"
              : "bg-[#ffad32]/10 text-[#ffad32]"
          }`}
        >
          {account.connection_status}
        </span>
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2">
        <div className="rounded-lg bg-[#07101f] px-2 py-2">
          <p className="text-[8px] uppercase tracking-wide text-[#60718c]">
            Balance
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
            Equity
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
  const realtimeStatus = useRealtimeStatus();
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

  const connected =
    selectedAccount?.connection_status ===
    "CONNECTED";

  return (
    <header className="sticky top-0 z-40 border-b border-[#1d2c45] bg-[#060d1a]/95 px-4 pb-3 pt-4 backdrop-blur-xl">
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

            <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-[#8294af]">
              <span
                className={`h-2 w-2 shrink-0 rounded-full ${
                  connected
                    ? "bg-[#00d9b5] shadow-[0_0_12px_#00d9b5]"
                    : "bg-[#ffad32]"
                }`}
              />

              <span className="truncate">
                {isLoading
                  ? "Loading MT5 account..."
                  : selectedAccount
                    ? connected && realtimeStatus === "live"
                      ? "Live · Demo MT5 connected"
                      : connected
                        ? "Connecting live stream..."
                      : "Selected MT5 account disconnected"
                    : "No MT5 account selected"}
              </span>
            </div>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            aria-label="Refresh MT5 accounts"
            title="Refresh MT5 accounts"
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

          <button
            type="button"
            aria-label="Notifications"
            className="relative flex h-10 w-10 items-center justify-center rounded-full border border-[#1d2c45] bg-[#0c1628] text-[#8294af] transition hover:border-[#00d9b5]/50 hover:text-white"
          >
            <Bell size={18} />

            <span className="absolute right-2 top-2 h-2 w-2 rounded-full bg-[#ffad32]" />
          </button>

          <a
            href="/profile"
            aria-label="User profile"
            title="Profile"
            className="flex h-10 w-10 items-center justify-center rounded-full border border-[#1d2c45] bg-[#111e34] text-white transition hover:border-[#00d9b5]/50 active:scale-95"
          >
            <UserRound size={18} />
          </a>
        </div>
      </div>

      <div className="relative mt-4">
        <button
          type="button"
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
                    className={`rounded-full px-2 py-0.5 text-[8px] font-bold ${
                      connected
                        ? "bg-[#00d9b5]/10 text-[#00d9b5]"
                        : "bg-[#ffad32]/10 text-[#ffad32]"
                    }`}
                  >
                    {selectedAccount.trading_mode}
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
                  Equity
                  {selectedAccount.leverage !== null
                    ? ` · 1:${selectedAccount.leverage}`
                    : ""}
                </p>
              </div>
            </>
          ) : (
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold text-white">
                Select MT5 Account
              </p>

              <p className="mt-1 text-[10px] text-[#8294af]">
                {accounts.length === 0
                  ? "No saved MT5 accounts"
                  : `${accounts.length} account(s) available`}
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
                  MT5 Accounts
                </p>

                <p className="mt-1 text-[9px] text-[#8294af]">
                  Select the account used across ForexAI
                </p>
              </div>

              <span className="rounded-full bg-[#091323] px-2 py-1 text-[9px] text-[#8294af]">
                {accounts.length} account(s)
              </span>
            </div>

            {accounts.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#1d2c45] bg-[#091323] p-4 text-center">
                <p className="text-xs font-semibold text-white">
                  No MT5 accounts
                </p>

                <p className="mt-1 text-[10px] text-[#8294af]">
                  Add an MT5 account from Settings.
                </p>
              </div>
            ) : (
              <div className="max-h-[320px] space-y-2 overflow-y-auto">
                {accounts.map((account) => (
                  <AccountOption
                    key={account.id}
                    account={account}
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

            {errorMessage && (
              <div className="mt-3 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-[10px] text-[#ff9aa5]">
                {errorMessage}
              </div>
            )}
          </div>
        )}
      </div>

      {selectedAccount && (
        <div className="mt-3 grid grid-cols-3 gap-2">
          <div className="rounded-xl border border-[#1d2c45] bg-[#091323] px-3 py-2">
            <p className="text-[8px] uppercase tracking-wide text-[#60718c]">
              Balance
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
              Equity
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
              Free Margin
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
