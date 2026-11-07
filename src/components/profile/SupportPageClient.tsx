"use client";

import { useState } from "react";
import {
  ChevronDown,
  Headphones,
  LifeBuoy,
  Mail,
  MessageCircle,
  MessageSquareText,
} from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useLocalization } from "@/components/providers/localization-provider";
import { useAuth } from "@/lib/auth-context";

export type SupportContact = {
  email: string | null;
  whatsapp: string | null;
};

/**
 * The public support channel, configured per deployment through
 * NEXT_PUBLIC_SUPPORT_EMAIL and NEXT_PUBLIC_SUPPORT_WHATSAPP (international
 * number, digits only after cleaning). Both are optional. Next.js inlines
 * them at build time, so they must be read with these literal names.
 */
export function getSupportContact(): SupportContact {
  const email = (process.env.NEXT_PUBLIC_SUPPORT_EMAIL ?? "").trim();
  const whatsapp = (process.env.NEXT_PUBLIC_SUPPORT_WHATSAPP ?? "").replace(
    /\D/g,
    "",
  );

  return {
    email: /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ? email : null,
    whatsapp: whatsapp.length >= 8 ? whatsapp : null,
  };
}

export function whatsappHref(number: string, text: string): string {
  return `https://wa.me/${number}?text=${encodeURIComponent(text)}`;
}

export function mailtoHref(
  email: string,
  subject: string,
  body: string,
): string {
  return `mailto:${email}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}

/**
 * WhatsApp and email buttons that open the user's own app with the message
 * ready. Nothing is sent from ForexAI. When no channel is configured, it says
 * so instead of showing a form that goes nowhere.
 */
export function SupportContactLinks({
  subject,
  message,
  noContactText,
}: {
  subject: string;
  message: string;
  noContactText?: string;
}) {
  const { t } = useLocalization();
  const contact = getSupportContact();

  if (!contact.email && !contact.whatsapp) {
    return (
      <p className="rounded-xl border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4 text-xs leading-5 text-[#a8b5c8]">
        {noContactText ?? t("support.noContact")}
      </p>
    );
  }

  return (
    <div className="space-y-3">
      {contact.whatsapp && (
        <a
          href={whatsappHref(contact.whatsapp, message)}
          target="_blank"
          rel="noopener noreferrer"
          className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] transition hover:bg-[#18e7c5]"
        >
          <MessageCircle size={18} />
          {t("support.whatsapp")}
        </a>
      )}

      {contact.email && (
        <a
          href={mailtoHref(contact.email, subject, message)}
          className="flex h-12 w-full items-center justify-center gap-2 rounded-xl border border-[#4f8cff]/30 bg-[#4f8cff]/5 text-sm font-bold text-[#8eb4ff] transition hover:bg-[#4f8cff]/10"
        >
          <Mail size={18} />
          {t("support.email")}
        </a>
      )}

      <p className="text-[10px] leading-5 text-[#8294af]">
        {t("support.opensApp")}
      </p>
    </div>
  );
}

const faqs = [
  { question: "support.faqFundsQuestion", answer: "support.faqFundsAnswer" },
  { question: "support.faqMt5Question", answer: "support.faqMt5Answer" },
  {
    question: "support.faqAccountsQuestion",
    answer: "support.faqAccountsAnswer",
  },
];

const categories = [
  "support.categoryTechnical",
  "support.categoryAccount",
  "support.categoryMt5",
  "support.categoryTrading",
  "support.categoryOther",
];

export default function SupportPageClient() {
  const { user } = useAuth();
  const { t } = useLocalization();
  const [category, setCategory] = useState(categories[0]);
  const [subject, setSubject] = useState("");

  if (!user) return null;

  const contact = getSupportContact();
  const hasContact = Boolean(contact.email || contact.whatsapp);
  const categoryLabel = t(category);
  const subjectText = subject.trim();
  const mailSubject = [t("support.mailSubject"), categoryLabel, subjectText]
    .filter(Boolean)
    .join(" - ");
  const message = [
    t("support.messageGreeting"),
    `${t("support.category")}: ${categoryLabel}`,
    `${t("support.subject")}: ${subjectText}`,
    `${t("support.messageDetails")} `,
  ].join("\n");

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title={t("support.title")}
        subtitle={t("support.subtitle")}
      />

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <LifeBuoy size={19} className="text-[#4f8cff]" />
          <h2 className="font-bold">{t("support.faqTitle")}</h2>
        </div>
        <div className="mt-4 space-y-3">
          {faqs.map((item) => (
            <details key={item.question} className="group rounded-2xl bg-[#091323] p-4">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-3 text-sm font-semibold">
                <span>{t(item.question)}</span>
                <ChevronDown
                  size={16}
                  className="shrink-0 text-[#8294af] transition group-open:rotate-180"
                />
              </summary>
              <p className="mt-3 text-[11px] leading-5 text-[#8294af]">
                {t(item.answer)}
              </p>
            </details>
          ))}
        </div>
      </section>

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <Headphones size={19} className="text-[#00d9b5]" />
          <h2 className="font-bold">{t("support.contactTitle")}</h2>
        </div>

        {/* Category and subject only prefill the WhatsApp or email message,
            so they are hidden when no support channel is configured. */}
        {hasContact && (
          <div className="mt-5 space-y-4">
            <label className="block">
              <span className="text-xs font-semibold text-[#b7c3d4]">
                {t("support.category")}
              </span>
              <select
                value={category}
                onChange={(event) => setCategory(event.target.value)}
                className="mt-2 h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-4 text-sm text-white outline-none focus:border-[#00d9b5]/60"
              >
                {categories.map((key) => (
                  <option key={key} value={key}>
                    {t(key)}
                  </option>
                ))}
              </select>
            </label>

            <label className="block">
              <span className="text-xs font-semibold text-[#b7c3d4]">
                {t("support.subject")}
              </span>
              <div className="relative mt-2">
                <MessageSquareText
                  size={17}
                  className="pointer-events-none absolute start-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
                />
                <input
                  value={subject}
                  onChange={(event) => setSubject(event.target.value)}
                  placeholder={t("support.subjectPlaceholder")}
                  className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] ps-11 pe-4 text-sm text-white outline-none placeholder:text-[#55657d] focus:border-[#00d9b5]/60"
                />
              </div>
            </label>
          </div>
        )}

        <div className="mt-5">
          <SupportContactLinks subject={mailSubject} message={message} />
        </div>
      </section>
    </div>
  );
}
