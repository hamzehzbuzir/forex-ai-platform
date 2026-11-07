"use client";

import { useEffect } from "react";
import {
  ArrowLeft,
  FileText,
  LockKeyhole,
  Scale,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";

import { AuthLanguageToggle } from "@/components/auth/LoginForm";
import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useLocalization } from "@/components/providers/localization-provider";
import { useAuth } from "@/lib/auth-context";

const riskPoints = [
  "legal.riskLoss",
  "legal.riskLeverage",
  "legal.riskRetail",
  "legal.riskResults",
  "legal.riskSwapFree",
  "legal.riskNotAdvice",
  "legal.riskResponsibility",
];

/**
 * Legal, privacy and risk notice. The "public" variant is served at /legal so
 * signed-out visitors can read what they accept at registration; the
 * "profile" variant keeps the in-app /profile/legal page.
 */
export default function LegalPageClient({
  variant = "profile",
}: {
  variant?: "public" | "profile";
}) {
  const { t } = useLocalization();
  const { isAuthenticated } = useAuth();

  useEffect(() => {
    // AuthGate renders this page only after the session check, which is after
    // the browser's own jump to #risk or #terms, so jump again once mounted.
    const id = window.location.hash.slice(1);
    if (id) {
      document.getElementById(id)?.scrollIntoView();
    }
  }, []);

  return (
    <div className="pb-10">
      {variant === "public" ? (
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h1 className="text-xl font-bold text-white">{t("legal.title")}</h1>
            <p className="mt-0.5 text-xs leading-5 text-[#8294af]">
              {t("legal.subtitle")}
            </p>
          </div>
          <AuthLanguageToggle />
        </div>
      ) : (
        <ProfilePageHeader
          title={t("legal.title")}
          subtitle={t("legal.subtitle")}
        />
      )}

      <section className="mt-5 rounded-[20px] border border-[#ffad32]/40 bg-[#ffad32]/10 p-4">
        <div className="flex items-start gap-3">
          <TriangleAlert size={19} className="mt-0.5 shrink-0 text-[#ffad32]" />
          <div>
            <h2 className="text-sm font-bold text-[#ffd08a]">
              {t("legal.draftLabel")}
            </h2>
            <p className="mt-1 text-[11px] leading-5 text-[#d8c7a8]">
              {t("legal.draftBody")}
            </p>
          </div>
        </div>
      </section>

      <section
        id="risk"
        className="mt-5 scroll-mt-4 rounded-[24px] border border-[#ffad32]/25 bg-[#ffad32]/5 p-5"
      >
        <div className="flex items-start gap-3">
          <ShieldAlert
            size={21}
            className="mt-0.5 shrink-0 text-[#ffad32]"
          />

          <div>
            <h2 className="font-bold">
              {t("legal.riskTitle")}
            </h2>
            <ul className="mt-2 list-disc space-y-1.5 ps-4 text-[11px] leading-6 text-[#b7c3d4]">
              {riskPoints.map((key) => (
                <li key={key}>{t(key)}</li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      <LegalSection
        id="role"
        icon={<Scale size={19} />}
        title={t("legal.roleTitle")}
      >
        {t("legal.roleBody")}
      </LegalSection>

      <LegalSection
        id="terms"
        icon={<FileText size={19} />}
        title={t("legal.termsTitle")}
      >
        {t("legal.termsBody")}
      </LegalSection>

      <LegalSection
        id="privacy"
        icon={<LockKeyhole size={19} />}
        title={t("legal.privacyTitle")}
      >
        {t("legal.privacyBody")}
      </LegalSection>

      <LegalSection
        id="signals"
        icon={<ShieldCheck size={19} />}
        title={t("legal.signalsTitle")}
      >
        {t("legal.signalsBody")}
      </LegalSection>

      <div className="mt-5 rounded-[20px] border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4">
        <p className="text-[11px] font-bold text-[#b7c3d4]">
          {t("legal.draftLabel")}
        </p>
        <p className="mt-1 text-[10px] leading-5 text-[#8294af]">
          {t("legal.reviewNote")}
        </p>
      </div>

      {variant === "public" && (
        <a
          href={isAuthenticated ? "/dashboard" : "/login"}
          className="mt-6 flex h-12 w-full items-center justify-center gap-2 rounded-xl border border-[#1d2c45] bg-[#0c1628] text-sm font-bold text-white transition hover:border-[#4f8cff]/50"
        >
          <ArrowLeft size={17} className="rtl:rotate-180" />
          {isAuthenticated ? t("legal.backToApp") : t("legal.backToSignIn")}
        </a>
      )}
    </div>
  );
}

type LegalSectionProps = {
  id: string;
  icon: React.ReactNode;
  title: string;
  children: React.ReactNode;
};

function LegalSection({
  id,
  icon,
  title,
  children,
}: LegalSectionProps) {
  return (
    <section
      id={id}
      className="mt-5 scroll-mt-4 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5"
    >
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
