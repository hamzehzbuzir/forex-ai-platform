"use client";

import {
  CheckCircle2,
  Crown,
  ShieldCheck,
  Sparkles,
  WalletCards,
} from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useAuth } from "@/lib/auth-context";
import { getPlanLabel, type SubscriptionPlan } from "@/lib/forex-api";

const plans: Array<{
  id: SubscriptionPlan;
  price: string;
  accounts: number;
  features: string[];
  popular?: boolean;
}> = [
  {
    id: "STARTER",
    price: "$29",
    accounts: 1,
    features: [
      "1 MT5 account",
      "3 research strategies",
      "Flagship Gold Scalp candidate access",
      "Demo AI after strategy validation",
      "Choose 1–10 simultaneous trades per account",
    ],
  },
  {
    id: "PRO",
    price: "$59",
    accounts: 2,
    popular: true,
    features: [
      "2 MT5 accounts",
      "5 research strategies",
      "Flagship Gold Scalp candidate access",
      "Demo automation after validation",
      "Advanced analytics",
      "Choose 1–10 simultaneous trades per account",
    ],
  },
  {
    id: "ULTIMATE",
    price: "$99",
    accounts: 5,
    features: [
      "5 MT5 accounts",
      "All 7 research strategies",
      "Flagship Gold Scalp candidate access",
      "Multi-timeframe and zone analysis",
      "Advanced learning insights",
      "Choose 1–10 simultaneous trades per account",
    ],
  },
];

export default function SubscriptionPageClient() {
  const { user } = useAuth();
  if (!user) return null;

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title="Subscription"
        subtitle="Your plan controls how many MT5 accounts can run AI."
      />

      <section className="mt-5 rounded-[24px] border border-[#00d9b5]/25 bg-[#00d9b5]/5 p-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-xs text-[#8294af]">Current backend plan</p>
            <h2 className="mt-1 text-xl font-bold">{getPlanLabel(user.plan)}</h2>
            <p className="mt-2 text-[10px] text-[#8294af]">
              Up to {user.account_limit} MT5 account
              {user.account_limit === 1 ? "" : "s"}
            </p>
          </div>
          <span className="rounded-full bg-[#00d9b5]/10 px-3 py-1 text-[10px] font-bold text-[#00d9b5]">
            {user.status}
          </span>
        </div>
      </section>

      <div className="mt-5 space-y-4">
        {plans.map((plan) => {
          const isCurrent = plan.id === user.plan;
          return (
            <section
              key={plan.id}
              className={`relative rounded-[24px] border p-5 ${
                isCurrent
                  ? "border-[#00d9b5] bg-[#00d9b5]/10"
                  : "border-[#1d2c45] bg-[#0c1628]"
              }`}
            >
              {plan.popular && (
                <span className="absolute right-4 top-4 flex items-center gap-1 rounded-full bg-[#4f8cff]/15 px-2.5 py-1 text-[9px] font-bold text-[#4f8cff]">
                  <Sparkles size={11} /> POPULAR
                </span>
              )}

              <div className="flex items-center gap-2">
                {plan.id === "ULTIMATE" ? (
                  <Crown size={19} className="text-[#ffad32]" />
                ) : (
                  <WalletCards size={19} className="text-[#00d9b5]" />
                )}
                <h2 className="text-lg font-bold">{getPlanLabel(plan.id)}</h2>
              </div>

              <div className="mt-4 flex items-end justify-between border-t border-[#1d2c45] pt-4">
                <div>
                  <p className="text-xl font-bold text-[#00d9b5]">{plan.price}</p>
                  <p className="text-[9px] text-[#8294af]">planned monthly price</p>
                </div>
                <div className="text-right">
                  <p className="text-lg font-bold">{plan.accounts}</p>
                  <p className="text-[9px] text-[#8294af]">
                    MT5 account{plan.accounts === 1 ? "" : "s"}
                  </p>
                </div>
              </div>

              <div className="mt-4 space-y-2">
                {plan.features.map((feature) => (
                  <div key={feature} className="flex items-center gap-2">
                    <CheckCircle2 size={14} className="shrink-0 text-[#00d9b5]" />
                    <span className="text-[10px] text-[#b7c3d4]">{feature}</span>
                  </div>
                ))}
              </div>

              <button
                type="button"
                disabled
                className={`mt-5 flex h-11 w-full cursor-default items-center justify-center rounded-xl text-sm font-bold ${
                  isCurrent
                    ? "bg-[#00d9b5] text-[#04120f]"
                    : "bg-[#263650] text-[#8294af]"
                }`}
              >
                {isCurrent ? "Current Plan" : "Billing Connection Required"}
              </button>
            </section>
          );
        })}
      </div>

      <div className="mt-5 flex items-start gap-3 rounded-[20px] border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4">
        <ShieldCheck size={19} className="mt-0.5 shrink-0 text-[#4f8cff]" />
        <p className="text-[10px] leading-5 text-[#8294af]">
          Every plan can choose up to 10 simultaneous AI trades per account.
          Plans change the number of AI account slots and may unlock additional
          validated tools; they never guarantee higher profit. Automated execution remains blocked for any
          strategy that has not passed backtest, walk-forward/OOS, and isolated
          demo validation. Plan changes stay disabled until verified billing
          webhooks are connected.
        </p>
      </div>
    </div>
  );
}
