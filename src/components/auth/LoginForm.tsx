"use client";

import { useState, type FormEvent } from "react";
import {
  ArrowRight,
  Download,
  Eye,
  EyeOff,
  FileText,
  KeyRound,
  LockKeyhole,
  Mail,
  ShieldCheck,
} from "lucide-react";

import { useLocalization } from "@/components/providers/localization-provider";
import {
  apiErrorText,
  loginAccount,
  saveAuthResponse,
} from "@/lib/forex-api";
import { getLanguageCode } from "@/lib/localization";

/**
 * EN / Arabic switch for the signed-out screens (login, register, password
 * recovery and the public legal page), where the Profile language setting
 * cannot be reached yet.
 */
export function AuthLanguageToggle() {
  const { locale, setLanguagePreference, t } = useLocalization();
  const isArabic = getLanguageCode(locale) === "ar";

  const baseClass =
    "h-8 min-w-12 rounded-lg px-3 text-xs font-bold transition";
  const activeClass = "bg-[#00d9b5] text-[#04120f]";
  const idleClass = "text-[#8294af] hover:text-white";

  return (
    <div
      role="group"
      aria-label={t("auth.language")}
      className="inline-flex gap-1 rounded-xl border border-[#1d2c45] bg-[#091323] p-1"
    >
      <button
        type="button"
        lang="en"
        aria-pressed={!isArabic}
        onClick={() => setLanguagePreference("en-US")}
        className={`${baseClass} ${isArabic ? idleClass : activeClass}`}
      >
        EN
      </button>
      <button
        type="button"
        lang="ar"
        aria-pressed={isArabic}
        onClick={() => setLanguagePreference("ar-JO")}
        className={`${baseClass} ${isArabic ? activeClass : idleClass}`}
      >
        عربي
      </button>
    </div>
  );
}

export default function LoginForm() {
  const { t } = useLocalization();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  // The raw error, translated at render time: the language can still be
  // switched on this screen after a failed sign-in.
  const [submitError, setSubmitError] = useState<{ error: unknown } | null>(
    null,
  );
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitError(null);
    setIsSubmitting(true);

    try {
      const response = await loginAccount({
        email: email.trim().toLowerCase(),
        password,
      });

      saveAuthResponse(response);
      window.location.replace("/dashboard");
    } catch (error) {
      setSubmitError({ error });
    } finally {
      setIsSubmitting(false);
    }
  }

  const errorMessage = submitError
    ? apiErrorText(submitError.error, t, t("login.failed"))
    : "";

  return (
    <div className="w-full">
      <div className="mb-4 flex justify-end">
        <AuthLanguageToggle />
      </div>

      <div className="mb-6 flex items-center justify-center">
        <span className="flex h-14 w-14 items-center justify-center rounded-2xl border border-[#00d9b5]/25 bg-[#00d9b5]/10 text-[#00d9b5]">
          <ShieldCheck size={27} />
        </span>
      </div>

      <div className="text-center">
        <h1 className="text-2xl font-extrabold text-white">
          {t("login.title")}
        </h1>
        <p className="mt-2 text-sm leading-6 text-[#8294af]">
          {t("login.subtitle")}
        </p>
      </div>

      <form onSubmit={handleSubmit} className="mt-7 space-y-4">
        <label className="block">
          <span className="text-xs font-semibold text-[#b7c3d4]">
            {t("auth.email")}
          </span>
          <div dir="ltr" className="relative mt-2">
            <Mail
              size={17}
              className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
            />
            <input
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="email"
              placeholder="name@example.com"
              required
              className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-4 text-sm text-white outline-none placeholder:text-[#55657d] focus:border-[#00d9b5]/60"
            />
          </div>
        </label>

        <label className="block">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#b7c3d4]">
              {t("auth.password")}
            </span>
            <a
              href="/forgot-password"
              className="text-[10px] font-semibold text-[#4f8cff]"
            >
              {t("login.forgot")}
            </a>
          </div>

          <div dir="ltr" className="relative mt-2">
            <KeyRound
              size={17}
              className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
            />
            <input
              type={showPassword ? "text" : "password"}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              required
              className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-12 text-sm text-white outline-none focus:border-[#00d9b5]/60"
            />
            <button
              type="button"
              aria-label={
                showPassword
                  ? t("auth.hidePassword")
                  : t("auth.showPassword")
              }
              onClick={() => setShowPassword((current) => !current)}
              className="absolute right-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
            >
              {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
            </button>
          </div>
        </label>

        {errorMessage && (
          <div className="rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs leading-5 text-[#ff9aa5]">
            {errorMessage}
          </div>
        )}

        <button
          type="submit"
          disabled={isSubmitting}
          className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] transition hover:bg-[#18e7c5] disabled:cursor-wait disabled:opacity-70"
        >
          {isSubmitting ? (
            <>
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#04120f]/30 border-t-[#04120f]" />
              {t("login.submitting")}
            </>
          ) : (
            <>
              {t("login.submit")}
              <ArrowRight size={17} className="rtl:rotate-180" />
            </>
          )}
        </button>
      </form>

      <div className="mt-5 flex items-start gap-2 rounded-xl border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-3">
        <LockKeyhole
          size={16}
          className="mt-0.5 shrink-0 text-[#4f8cff]"
        />
        <p className="text-[10px] leading-5 text-[#8294af]">
          {t("auth.passwordSafety")}
        </p>
      </div>

      <p className="mt-6 text-center text-xs text-[#8294af]">
        {t("login.newHere")}{" "}
        <a href="/register" className="font-bold text-[#00d9b5]">
          {t("login.createAccount")}
        </a>
      </p>

      <a
        href="/install"
        className="mt-4 flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#4f8cff]/30 bg-[#4f8cff]/5 text-xs font-bold text-[#8eb4ff] transition hover:bg-[#4f8cff]/10"
      >
        <Download size={16} />
        {t("login.install")}
      </a>

      <p className="mt-5 text-center">
        <a
          href="/legal"
          className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-[#8294af] underline-offset-4 hover:text-white hover:underline"
        >
          <FileText size={13} />
          {t("auth.legalLink")}
        </a>
      </p>
    </div>
  );
}
