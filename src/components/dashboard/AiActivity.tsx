"use client";

import {
  BrainCircuit,
  Info,
} from "lucide-react";

import { useSelectedAccount } from "@/components/providers/selected-account-provider";

export default function AiActivity() {
  const { selectedAccount } = useSelectedAccount();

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
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#4f8cff]/10 text-[#4f8cff]">
            <Info size={17} />
          </span>

          <div>
            <p className="text-sm font-semibold text-white">
              No real AI activity yet
            </p>

            <p className="mt-1 text-xs leading-5 text-[#8294af]">
              {selectedAccount
                ? "Demo AI events were removed. This area will populate only from the selected account's real strategy and AI engine."
                : "Select an MT5 account first. AI events will appear only after the real strategy and AI engine are connected."}
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
