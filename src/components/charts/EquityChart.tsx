"use client";

import {
  Clock3,
  LineChart,
} from "lucide-react";

import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";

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
    // Fall back to plain number.
  }

  return new Intl.NumberFormat(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

function formatSync(value: string | null) {
  if (!value) return "Not synced yet";

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return date.toLocaleString();
}

export default function EquityChart() {
  const { t } = useLocalization();
  const { selectedAccount } = useSelectedAccount();

  return (
    <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-white">
            {t("dashboard.equityCurve")}
          </h2>

          <p className="mt-1 text-xs text-[#8294af]">
            Real historical account data only
          </p>
        </div>

        <LineChart
          size={20}
          className="text-[#4f8cff]"
        />
      </div>

      <div className="flex min-h-[180px] items-center justify-center rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] p-6 text-center">
        <div>
          <LineChart
            size={34}
            className="mx-auto text-[#4f8cff]"
          />

          <p className="mt-3 text-sm font-semibold text-white">
            Historical equity data not available yet
          </p>

          <p className="mx-auto mt-2 max-w-[300px] text-xs leading-5 text-[#8294af]">
            The demo curve was removed. This chart will be populated
            from account-scoped MT5 snapshots and real trade history.
          </p>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2 border-t border-[#1d2c45] pt-4">
        <div className="rounded-xl bg-[#091323] p-3">
          <p className="text-[9px] uppercase tracking-wide text-[#8294af]">
            Current Equity
          </p>

          <p className="mt-1 text-sm font-bold text-[#00d9b5]">
            {formatMoney(
              selectedAccount?.equity ?? null,
              selectedAccount?.currency ?? null,
            )}
          </p>
        </div>

        <div className="rounded-xl bg-[#091323] p-3">
          <p className="text-[9px] uppercase tracking-wide text-[#8294af]">
            Current Balance
          </p>

          <p className="mt-1 text-sm font-bold text-white">
            {formatMoney(
              selectedAccount?.balance ?? null,
              selectedAccount?.currency ?? null,
            )}
          </p>
        </div>
      </div>

      <div className="mt-3 flex items-center gap-2 text-[10px] text-[#8294af]">
        <Clock3 size={13} />
        <span>
          Last MT5 sync:{" "}
          {formatSync(
            selectedAccount?.last_synced_at ?? null,
          )}
        </span>
      </div>
    </section>
  );
}
