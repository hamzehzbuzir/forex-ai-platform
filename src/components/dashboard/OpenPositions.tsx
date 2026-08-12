"use client";

import {
  ChevronRight,
  CircleDollarSign,
  RefreshCw,
} from "lucide-react";
import Link from "next/link";

import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { useMt5Positions } from "@/hooks/use-mt5-positions";

function formatMoney(
  value: number,
  currency: string | null,
) {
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
    // Fallback.
  }

  return value.toFixed(2);
}

export default function OpenPositions() {
  const { selectedAccount } =
    useSelectedAccount();

  const {
    positions,
    count,
    isLoading,
    error,
    refreshPositions,
  } = useMt5Positions(
    selectedAccount?.id,
  );

  const currency =
    selectedAccount?.currency ?? null;

  return (
    <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <h2 className="text-base font-bold">
            Open Positions
          </h2>

          <span className="rounded-full border border-[#00d9b5]/30 bg-[#00d9b5]/10 px-2 py-1 text-[10px] font-semibold text-[#00d9b5]">
            {count}
          </span>
        </div>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() =>
              void refreshPositions()
            }
            disabled={
              !selectedAccount ||
              isLoading
            }
            className="text-[#8294af] disabled:opacity-40"
          >
            <RefreshCw
              size={14}
              className={
                isLoading
                  ? "animate-spin"
                  : ""
              }
            />
          </button>

          <Link
            href="/trades"
            className="flex items-center gap-1 text-xs text-[#4f8cff]"
          >
            View all
            <ChevronRight size={14} />
          </Link>
        </div>
      </div>

      {error ? (
        <div className="rounded-2xl border border-[#ff5263]/30 bg-[#ff5263]/10 p-4 text-xs text-[#ff8b96]">
          {error}
        </div>
      ) : isLoading ? (
        <div className="py-8 text-center text-xs text-[#8294af]">
          Loading real MT5 positions...
        </div>
      ) : positions.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] p-5 text-center">
          <CircleDollarSign
            size={26}
            className="mx-auto text-[#4f8cff]"
          />

          <p className="mt-3 text-sm font-semibold">
            No open positions
          </p>

          <p className="mt-1 text-xs text-[#8294af]">
            Latest real MT5 snapshot: 0 positions.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {positions
            .slice(0, 3)
            .map((position) => {
              const isBuy =
                position.side === "BUY";

              const pnlClass =
                position.profit > 0
                  ? "text-[#00d9b5]"
                  : position.profit < 0
                    ? "text-[#ff5263]"
                    : "text-white";

              return (
                <article
                  key={position.ticket}
                  className="rounded-2xl border border-[#1d2c45] bg-[#091323] p-3"
                >
                  <div className="flex items-start justify-between">
                    <div>
                      <div className="flex items-center gap-2">
                        <span
                          className={`h-2 w-2 rounded-full ${
                            isBuy
                              ? "bg-[#00d9b5]"
                              : "bg-[#ff5263]"
                          }`}
                        />

                        <p className="font-bold">
                          {position.symbol}
                        </p>
                      </div>

                      <p
                        className={`mt-1 text-xs font-bold ${
                          isBuy
                            ? "text-[#00d9b5]"
                            : "text-[#ff5263]"
                        }`}
                      >
                        {position.side} ·{" "}
                        {position.volume} lot
                      </p>
                    </div>

                    <div className="text-right">
                      <p
                        className={`font-bold ${pnlClass}`}
                      >
                        {formatMoney(
                          position.profit,
                          currency,
                        )}
                      </p>

                      <p className="mt-1 text-[10px] text-[#8294af]">
                        #{position.ticket}
                      </p>
                    </div>
                  </div>
                </article>
              );
            })}
        </div>
      )}
    </section>
  );
}
