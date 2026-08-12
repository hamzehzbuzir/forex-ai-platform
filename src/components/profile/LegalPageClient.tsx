"use client";

import {
  FileText,
  LockKeyhole,
  Scale,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";

export default function LegalPageClient() {
  return (
    <div className="pb-10">
      <ProfilePageHeader
        title="Legal and Risk"
        subtitle="Review the platform role, privacy, and trading-risk notice."
      />

      <section className="mt-5 rounded-[24px] border border-[#ffad32]/25 bg-[#ffad32]/5 p-5">
        <div className="flex items-start gap-3">
          <ShieldAlert
            size={21}
            className="mt-0.5 shrink-0 text-[#ffad32]"
          />

          <div>
            <h2 className="font-bold">
              Trading Risk Warning
            </h2>
            <p className="mt-2 text-[11px] leading-6 text-[#b7c3d4]">
              Forex and leveraged trading involve a
              substantial risk of loss. AI confidence,
              historical performance, signals, and
              backtests do not guarantee future
              results. Users remain responsible for
              broker selection, account funding, risk
              limits, and trading decisions.
            </p>
          </div>
        </div>
      </section>

      <LegalSection
        icon={<Scale size={19} />}
        title="Platform Role"
      >
        ForexAI is a software platform, not a broker,
        bank, investment adviser, or custodian. The
        platform does not hold client funds. Orders are
        intended to be transmitted to MetaTrader 5
        accounts connected by the user.
      </LegalSection>

      <LegalSection
        icon={<FileText size={19} />}
        title="Terms of Use"
      >
        Users must provide accurate account information,
        keep their platform credentials secure, comply
        with their broker&apos;s rules, and use the
        system only for lawful trading activities.
        Subscription access may be suspended for abuse,
        non-payment, security incidents, or violation of
        platform rules.
      </LegalSection>

      <LegalSection
        icon={<LockKeyhole size={19} />}
        title="Privacy"
      >
        The production system should collect only the
        data required for authentication, subscriptions,
        MT5 integration, risk controls, trading records,
        support, and security. Passwords must not be
        stored as readable text. Sensitive secrets must
        be protected by the secure backend.
      </LegalSection>

      <LegalSection
        icon={<ShieldCheck size={19} />}
        title="AI and Automated Trading"
      >
        Automated trading must remain subject to user
        risk limits, account permissions, safety gates,
        market conditions, broker execution, and system
        availability. A displayed AI score is an
        internal model assessment and not a promise of
        profit.
      </LegalSection>

      <div className="mt-5 rounded-[20px] border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4">
        <p className="text-[10px] leading-5 text-[#8294af]">
          These sections are product-development drafts,
          not final legal documents. Before commercial
          launch, qualified legal and regulatory review
          is required for the target countries and
          payment model.
        </p>
      </div>
    </div>
  );
}

type LegalSectionProps = {
  icon: React.ReactNode;
  title: string;
  children: React.ReactNode;
};

function LegalSection({
  icon,
  title,
  children,
}: LegalSectionProps) {
  return (
    <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
      <div className="flex items-center gap-2 text-[#4f8cff]">
        {icon}
        <h2 className="font-bold text-white">
          {title}
        </h2>
      </div>

      <p className="mt-3 text-[11px] leading-6 text-[#8294af]">
        {children}
      </p>
    </section>
  );
}
