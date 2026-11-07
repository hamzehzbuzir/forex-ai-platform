"use client";

import { ShieldCheck, WalletCards } from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useLocalization } from "@/components/providers/localization-provider";
import { useAuth } from "@/lib/auth-context";

export default function SubscriptionPageClient() {
  const { user } = useAuth();
  const { t } = useLocalization();
  if (!user) return null;

  const accountLimitText = (
    user.account_limit === 1
      ? t("subscription.accountLimitOne")
      : t("subscription.accountLimitMany")
  ).replace("{count}", String(user.account_limit));

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title={t("profile.subscription")}
        subtitle={t("subscription.subtitle")}
      />

      <section className="mt-5 rounded-[24px] border border-[#00d9b5]/25 bg-[#00d9b5]/5 p-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-xs text-[#8294af]">{t("subscription.yourAccess")}</p>
            <div className="mt-1 flex items-center gap-2">
              <WalletCards size={19} className="shrink-0 text-[#00d9b5]" />
              <h2 className="text-xl font-bold">{t("subscription.earlyAccess")}</h2>
            </div>
            <p className="mt-2 text-sm text-[#b7c3d4]">
              {t("subscription.earlyAccessTerms")}
            </p>
            <p className="mt-2 text-[10px] text-[#8294af]">{accountLimitText}</p>
          </div>
          <span className="shrink-0 rounded-full bg-[#00d9b5]/10 px-3 py-1 text-[10px] font-bold text-[#00d9b5]">
            {t(`settings.status.${user.status.toLowerCase()}`)}
          </span>
        </div>
      </section>

      <div className="mt-5 flex items-start gap-3 rounded-[20px] border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4">
        <ShieldCheck size={19} className="mt-0.5 shrink-0 text-[#4f8cff]" />
        <p className="text-[10px] leading-5 text-[#8294af]">
          {t("subscription.validationNotice")}
        </p>
      </div>
    </div>
  );
}
