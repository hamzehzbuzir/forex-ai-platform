"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Mail,
  ShieldCheck,
  UserRound,
} from "lucide-react";

import { AuthLanguageToggle } from "@/components/auth/LoginForm";
import { useLocalization } from "@/components/providers/localization-provider";
import {
  apiErrorText,
  registerAccount,
  saveAuthResponse,
} from "@/lib/forex-api";

export default function RegisterForm() {
  const { t } = useLocalization();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [acceptedTerms, setAcceptedTerms] = useState(false);
  // A translation key (form checks) or the raw request error, both
  // translated at render time so a language switch changes them too.
  const [formError, setFormError] = useState<
    { key: string } | { error: unknown } | null
  >(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);

    if (fullName.trim().length < 3) {
      setFormError({ key: "register.errorName" });
      return;
    }

    if (password.length < 8) {
      setFormError({ key: "register.errorLength" });
      return;
    }

    if (!/[A-Z]/.test(password)) {
      setFormError({ key: "register.errorUppercase" });
      return;
    }

    if (!/[0-9]/.test(password)) {
      setFormError({ key: "register.errorNumber" });
      return;
    }

    if (password !== confirmPassword) {
      setFormError({ key: "register.errorMismatch" });
      return;
    }

    if (!acceptedTerms) {
      setFormError({ key: "register.errorTerms" });
      return;
    }

    setIsSubmitting(true);

    try {
      const response = await registerAccount({
        full_name: fullName.trim(),
        email: email.trim().toLowerCase(),
        password,
      });

      saveAuthResponse(response);
      window.location.replace("/dashboard");
    } catch (error) {
      setFormError({ error });
    } finally {
      setIsSubmitting(false);
    }
  }

  const errorMessage = !formError
    ? ""
    : "key" in formError
      ? t(formError.key)
      : apiErrorText(formError.error, t, t("register.failed"));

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
          {t("register.title")}
        </h1>
        <p className="mt-2 text-sm leading-6 text-[#8294af]">
          {t("register.subtitle")}
        </p>
      </div>

      <form onSubmit={handleSubmit} className="mt-7 space-y-4">
        <Field
          label={t("register.fullName")}
          icon={<UserRound size={17} />}
          value={fullName}
          onChange={setFullName}
          placeholder={t("register.fullNamePlaceholder")}
          autoComplete="name"
        />

        <Field
          label={t("auth.email")}
          icon={<Mail size={17} />}
          value={email}
          onChange={setEmail}
          placeholder="name@example.com"
          autoComplete="email"
          type="email"
        />

        <div className="rounded-xl border border-[#00d9b5]/20 bg-[#00d9b5]/5 p-3">
          <p className="text-xs font-semibold text-white">
            {t("register.previewTitle")}
          </p>
          <p className="mt-1 text-[10px] leading-5 text-[#8294af]">
            {t("register.previewBody")}
          </p>
        </div>

        <label className="block">
          <span className="text-xs font-semibold text-[#b7c3d4]">
            {t("auth.password")}
          </span>
          <div dir="ltr" className="relative mt-2">
            <KeyRound
              size={17}
              className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
            />
            <input
              type={showPassword ? "text" : "password"}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="new-password"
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

        <label className="block">
          <span className="text-xs font-semibold text-[#b7c3d4]">
            {t("register.confirmPassword")}
          </span>
          <input
            dir="ltr"
            type={showPassword ? "text" : "password"}
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
            autoComplete="new-password"
            required
            className="mt-2 h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-4 text-sm text-white outline-none focus:border-[#00d9b5]/60"
          />
        </label>

        <div className="flex items-start gap-3 rounded-xl border border-[#1d2c45] bg-[#091323] p-3">
          <input
            id="register-accept-terms"
            type="checkbox"
            checked={acceptedTerms}
            onChange={(event) => setAcceptedTerms(event.target.checked)}
            className="mt-0.5 shrink-0 accent-[#00d9b5]"
          />
          <label
            htmlFor="register-accept-terms"
            className="cursor-pointer text-[10px] leading-5 text-[#8294af]"
          >
            {t("register.termsBefore")}
            <LegalLink href="/legal#terms" newTabLabel={t("register.opensInNewTab")}>
              {t("register.termsLink")}
            </LegalLink>
            {t("register.termsMiddle")}
            <LegalLink href="/legal#risk" newTabLabel={t("register.opensInNewTab")}>
              {t("register.riskLink")}
            </LegalLink>
            {t("register.termsAfter")}
          </label>
        </div>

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
              {t("register.submitting")}
            </>
          ) : (
            <>
              {t("register.submit")}
              <ArrowRight size={17} className="rtl:rotate-180" />
            </>
          )}
        </button>
      </form>

      <div className="mt-5 flex items-start gap-2 rounded-xl border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-3">
        <CheckCircle2
          size={16}
          className="mt-0.5 shrink-0 text-[#4f8cff]"
        />
        <p className="text-[10px] leading-5 text-[#8294af]">
          {t("register.passwordSafety")}
        </p>
      </div>

      <p className="mt-6 text-center text-xs text-[#8294af]">
        {t("register.haveAccount")}{" "}
        <a href="/login" className="font-bold text-[#00d9b5]">
          {t("register.signIn")}
        </a>
      </p>
    </div>
  );
}

function LegalLink({
  href,
  newTabLabel,
  children,
}: {
  href: string;
  newTabLabel: string;
  children: ReactNode;
}) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="font-semibold text-[#4f8cff] underline underline-offset-2"
    >
      {children}
      <span className="sr-only"> {newTabLabel}</span>
    </a>
  );
}

function Field({
  label,
  icon,
  value,
  onChange,
  placeholder,
  autoComplete,
  type = "text",
}: {
  label: string;
  icon: ReactNode;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  autoComplete: string;
  type?: "text" | "email";
}) {
  return (
    <label className="block">
      <span className="text-xs font-semibold text-[#b7c3d4]">{label}</span>
      {/* Email addresses are always left-to-right; names follow the page direction. */}
      <div dir={type === "email" ? "ltr" : undefined} className="relative mt-2">
        <span className="pointer-events-none absolute start-3.5 top-1/2 -translate-y-1/2 text-[#8294af]">
          {icon}
        </span>
        <input
          type={type}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          autoComplete={autoComplete}
          placeholder={placeholder}
          required
          className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] ps-11 pe-4 text-sm text-white outline-none placeholder:text-[#55657d] focus:border-[#00d9b5]/60"
        />
      </div>
    </label>
  );
}
