"use client";

import {
  BrainCircuit,
  RefreshCw,
  Server,
} from "lucide-react";

import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";

export default function DashboardHeader() {
  const { t } = useLocalization();

  const {
    selectedAccount,
    isLoading,
    refreshAccounts,
  } = useSelectedAccount();

  const connected =
    selectedAccount?.connection_status === "CONNECTED";

  return (
    <section>
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <BrainCircuit
              className="shrink-0 text-[#00d9b5]"
              size={22}
            />

            <h2 className="text-2xl font-bold tracking-tight">
              {t("dashboard.title")}
            </h2>
          </div>

          <p className="mt-1 text-sm leading-5 text-[#8294af]">
            {selectedAccount
              ? `Real MT5 snapshot for ${selectedAccount.masked_account_number}`
              : "Select an MT5 account to load trading data."}
          </p>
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

      <div
        className={`mt-4 flex items-center justify-between rounded-2xl border p-3 ${
          connected
            ? "border-[#00d9b5]/25 bg-[#00d9b5]/10"
            : "border-[#ffad32]/25 bg-[#ffad32]/10"
        }`}
      >
        <div className="flex items-center gap-3">
          <span
            className={`flex h-9 w-9 items-center justify-center rounded-full ${
              connected
                ? "bg-[#00d9b5]/15 text-[#00d9b5]"
                : "bg-[#ffad32]/15 text-[#ffad32]"
            }`}
          >
            <Server size={19} />
          </span>

          <div>
            <p
              className={`text-sm font-bold ${
                connected
                  ? "text-[#00d9b5]"
                  : "text-[#ffad32]"
              }`}
            >
              {!selectedAccount
                ? "No MT5 Account Selected"
                : connected
                  ? "MT5 Account Connected"
                  : "MT5 Account Disconnected"}
            </p>

            <p className="text-[11px] text-[#8294af]">
              {selectedAccount
                ? `${selectedAccount.broker_name} · ${selectedAccount.server_name}`
                : "Waiting for account selection"}
            </p>
          </div>
        </div>

        <span
          className={`h-2.5 w-2.5 rounded-full ${
            connected
              ? "bg-[#00d9b5] shadow-[0_0_14px_#00d9b5]"
              : "bg-[#ffad32]"
          }`}
        />
      </div>
    </section>
  );
}
