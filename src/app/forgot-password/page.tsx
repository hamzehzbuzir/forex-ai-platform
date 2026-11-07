"use client";

import { ArrowLeft, KeyRound, ShieldCheck } from "lucide-react";

import { AuthLanguageToggle } from "@/components/auth/LoginForm";
import {
  SupportContactLinks,
  getSupportContact,
} from "@/components/profile/SupportPageClient";
import { useLocalization } from "@/components/providers/localization-provider";

export default function ForgotPasswordPage() {
  const { t } = useLocalization();
  const contact = getSupportContact();
  const hasContact = Boolean(contact.email || contact.whatsapp);

  return (
    <main className="min-h-screen bg-[#060d1a] px-4 py-8 text-white">
      <div className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -right-28 -top-28 h-72 w-72 rounded-full bg-[#00d9b5]/10 blur-[100px]" />
        <div className="absolute -bottom-32 -left-28 h-80 w-80 rounded-full bg-[#4f8cff]/10 blur-[110px]" />
      </div>

      <div className="relative mx-auto flex min-h-[calc(100vh-4rem)] w-full max-w-[440px] flex-col justify-center">
        <div className="mb-4 flex justify-end">
          <AuthLanguageToggle />
        </div>

        <section className="w-full text-center" aria-labelledby="recovery-title">
          <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-[#ffad32]/25 bg-[#ffad32]/10 text-[#ffad32]">
            <KeyRound size={27} />
          </span>

          <h1 id="recovery-title" className="mt-6 text-2xl font-extrabold">
            {t("forgot.title")}
          </h1>
          <p className="mt-3 text-sm leading-6 text-[#8294af]">
            {t("forgot.body")}
          </p>

          <div className="mt-6 text-start">
            {hasContact && (
              <p className="mb-3 text-xs leading-5 text-[#b7c3d4]">
                {t("forgot.contactPrompt")}
              </p>
            )}
            <SupportContactLinks
              subject={t("forgot.mailSubject")}
              message={t("forgot.message")}
              noContactText={t("forgot.noContact")}
            />
          </div>

          <div className="mt-5 flex items-start gap-3 rounded-xl border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4 text-start">
            <ShieldCheck size={18} className="mt-0.5 shrink-0 text-[#4f8cff]" />
            <p className="text-xs leading-5 text-[#a8b5c8]">
              {t("forgot.neverSharePassword")}
            </p>
          </div>

          <a
            href="/login"
            className="mt-7 flex h-12 w-full items-center justify-center gap-2 rounded-xl border border-[#1d2c45] bg-[#0c1628] text-sm font-bold text-white transition hover:border-[#4f8cff]/50"
          >
            <ArrowLeft size={17} className="rtl:rotate-180" />
            {t("forgot.back")}
          </a>
        </section>
      </div>
    </main>
  );
}
