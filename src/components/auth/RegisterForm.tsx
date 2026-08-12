"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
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

import {
  ForexApiError,
  registerAccount,
  saveAuthResponse,
} from "@/lib/forex-api";

export default function RegisterForm() {
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [acceptedTerms, setAcceptedTerms] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage("");

    if (fullName.trim().length < 3) {
      setErrorMessage("Full name must contain at least 3 characters.");
      return;
    }

    if (password.length < 8) {
      setErrorMessage("Password must contain at least 8 characters.");
      return;
    }

    if (!/[A-Z]/.test(password)) {
      setErrorMessage("Password must include an uppercase letter.");
      return;
    }

    if (!/[0-9]/.test(password)) {
      setErrorMessage("Password must include a number.");
      return;
    }

    if (password !== confirmPassword) {
      setErrorMessage("The passwords do not match.");
      return;
    }

    if (!acceptedTerms) {
      setErrorMessage("Please accept the terms and trading-risk notice.");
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
      router.replace("/");
      router.refresh();
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Registration failed. Please try again.",
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="w-full">
      <div className="mb-6 flex items-center justify-center">
        <span className="flex h-14 w-14 items-center justify-center rounded-2xl border border-[#00d9b5]/25 bg-[#00d9b5]/10 text-[#00d9b5]">
          <ShieldCheck size={27} />
        </span>
      </div>

      <div className="text-center">
        <h1 className="text-2xl font-extrabold text-white">
          Create your account
        </h1>
        <p className="mt-2 text-sm leading-6 text-[#8294af]">
          Start with a secure multi-account ForexAI profile.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="mt-7 space-y-4">
        <Field
          label="Full name"
          icon={<UserRound size={17} />}
          value={fullName}
          onChange={setFullName}
          placeholder="Your full name"
          autoComplete="name"
        />

        <Field
          label="Email address"
          icon={<Mail size={17} />}
          value={email}
          onChange={setEmail}
          placeholder="name@example.com"
          autoComplete="email"
          type="email"
        />

        <div className="rounded-xl border border-[#00d9b5]/20 bg-[#00d9b5]/5 p-3">
          <p className="text-xs font-semibold text-white">Starter access</p>
          <p className="mt-1 text-[10px] leading-5 text-[#8294af]">
            Every new account starts securely on Starter. Paid plans are
            activated only after verified checkout.
          </p>
        </div>

        <label className="block">
          <span className="text-xs font-semibold text-[#b7c3d4]">Password</span>
          <div className="relative mt-2">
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
              aria-label={showPassword ? "Hide password" : "Show password"}
              onClick={() => setShowPassword((current) => !current)}
              className="absolute right-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
            >
              {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
            </button>
          </div>
        </label>

        <label className="block">
          <span className="text-xs font-semibold text-[#b7c3d4]">
            Confirm password
          </span>
          <input
            type={showPassword ? "text" : "password"}
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
            autoComplete="new-password"
            required
            className="mt-2 h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-4 text-sm text-white outline-none focus:border-[#00d9b5]/60"
          />
        </label>

        <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-[#1d2c45] bg-[#091323] p-3">
          <input
            type="checkbox"
            checked={acceptedTerms}
            onChange={(event) => setAcceptedTerms(event.target.checked)}
            className="mt-0.5 accent-[#00d9b5]"
          />
          <span className="text-[10px] leading-5 text-[#8294af]">
            I accept the terms, privacy notice, and understand that Forex and
            automated trading involve risk.
          </span>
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
              Creating account...
            </>
          ) : (
            <>
              Create Account
              <ArrowRight size={17} />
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
          The backend hashes the platform password. MT5 passwords are not
          stored.
        </p>
      </div>

      <p className="mt-6 text-center text-xs text-[#8294af]">
        Already registered?{" "}
        <Link href="/login" className="font-bold text-[#00d9b5]">
          Sign in
        </Link>
      </p>
    </div>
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
      <div className="relative mt-2">
        <span className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]">
          {icon}
        </span>
        <input
          type={type}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          autoComplete={autoComplete}
          placeholder={placeholder}
          required
          className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-4 text-sm text-white outline-none placeholder:text-[#55657d] focus:border-[#00d9b5]/60"
        />
      </div>
    </label>
  );
}
