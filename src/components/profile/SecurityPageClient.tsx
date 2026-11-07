"use client";

import { useState, type FormEvent } from "react";
import {
  Check,
  Eye,
  EyeOff,
  KeyRound,
  Laptop,
  LockKeyhole,
  LogOut,
  ShieldCheck,
  Smartphone,
} from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useLocalization } from "@/components/providers/localization-provider";
import { replaceWith } from "@/lib/hard-navigation";
import { useAuth } from "@/lib/auth-context";
import {
  apiErrorText,
  apiRequest,
  clearApiSession,
  type MessageResponse,
} from "@/lib/forex-api";

export default function SecurityPageClient() {
  const { user, signOut } = useAuth();
  const { locale, t } = useLocalization();
  const [isSigningOut, setIsSigningOut] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [message, setMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleChangePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setMessage("");
    setErrorMessage("");

    if (newPassword.length < 8) {
      setErrorMessage(t("security.errorLength"));
      return;
    }
    if (!/[A-Z]/.test(newPassword)) {
      setErrorMessage(t("security.errorUppercase"));
      return;
    }
    if (!/[0-9]/.test(newPassword)) {
      setErrorMessage(t("security.errorNumber"));
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMessage(t("security.errorMismatch"));
      return;
    }

    setIsSubmitting(true);
    try {
      await apiRequest<MessageResponse>(
        "/users/me/change-password",
        {
          method: "POST",
          body: JSON.stringify({
            current_password: currentPassword,
            new_password: newPassword,
          }),
        },
      );

      setMessage(t("security.changed"));
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");

      window.setTimeout(() => {
        clearApiSession();
        replaceWith("/login");
      }, 1500);
    } catch (error) {
      setErrorMessage(
        apiErrorText(error, t, t("security.failed")),
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  if (!user) return null;

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title={t("security.title")}
        subtitle={t("security.subtitle")}
      />

      <form
        onSubmit={handleChangePassword}
        className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5"
      >
        <div className="flex items-center gap-2">
          <KeyRound size={19} className="text-[#00d9b5]" />
          <h2 className="font-bold">{t("security.changeTitle")}</h2>
        </div>

        <div className="mt-5 space-y-4">
          <PasswordField
            label={t("security.currentPassword")}
            value={currentPassword}
            setValue={setCurrentPassword}
            visible={showCurrent}
            setVisible={setShowCurrent}
            autoComplete="current-password"
            showLabel={t("security.show")}
            hideLabel={t("security.hide")}
          />
          <PasswordField
            label={t("security.newPassword")}
            value={newPassword}
            setValue={setNewPassword}
            visible={showNew}
            setVisible={setShowNew}
            autoComplete="new-password"
            showLabel={t("security.show")}
            hideLabel={t("security.hide")}
          />
          <PasswordField
            label={t("security.confirmPassword")}
            value={confirmPassword}
            setValue={setConfirmPassword}
            visible={showConfirm}
            setVisible={setShowConfirm}
            autoComplete="new-password"
            showLabel={t("security.show")}
            hideLabel={t("security.hide")}
          />
        </div>

        <p className="mt-3 text-[10px] leading-5 text-[#8294af]">
          {t("security.rules")}
        </p>

        {errorMessage && (
          <div className="mt-4 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs text-[#ff9aa5]">
            {errorMessage}
          </div>
        )}

        <button
          type="submit"
          disabled={isSubmitting}
          className="mt-5 flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-wait disabled:opacity-70"
        >
          {message ? (
            <>
              <Check size={18} />
              {message}
            </>
          ) : isSubmitting ? (
            <>
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#04120f]/30 border-t-[#04120f]" />
              {t("security.updating")}
            </>
          ) : (
            <>
              <LockKeyhole size={18} />
              {t("security.update")}
            </>
          )}
        </button>
      </form>

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <ShieldCheck size={19} className="text-[#4f8cff]" />
          <h2 className="font-bold">{t("security.protectionTitle")}</h2>
        </div>
        <div className="mt-4 rounded-2xl bg-[#091323] p-4">
          <p className="text-sm font-semibold">{t("security.storageTitle")}</p>
          <p className="mt-1 text-[10px] leading-5 text-[#8294af]">
            {t("security.storageBody")}
          </p>
        </div>
        <div className="mt-3 rounded-2xl bg-[#091323] p-4">
          <p className="text-sm font-semibold">{t("security.twoStepTitle")}</p>
          <p className="mt-1 text-[10px] leading-5 text-[#ffad32]">
            {t("security.twoStepBody")}
          </p>
        </div>
      </section>

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <Laptop size={19} className="text-[#00d9b5]" />
          <h2 className="font-bold">{t("security.sessionTitle")}</h2>
        </div>
        <div className="mt-4 flex items-start gap-3 rounded-2xl bg-[#091323] p-4">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#4f8cff]/10 text-[#4f8cff]">
            <Smartphone size={18} />
          </span>
          <div className="min-w-0">
            <p className="text-sm font-semibold">{t("security.currentBrowser")}</p>
            <p className="mt-1 truncate text-[10px] text-[#8294af]">
              {user.email}
            </p>
            <p className="mt-1 text-[10px] text-[#8294af]">
              {t("security.lastSignIn")}{" "}
              {user.last_login_at
                ? new Date(user.last_login_at).toLocaleString(locale)
                : t("security.notAvailable")}
            </p>
          </div>
        </div>

        <button
          type="button"
          disabled={isSigningOut}
          aria-busy={isSigningOut || undefined}
          onClick={async () => {
            if (isSigningOut) return;
            setIsSigningOut(true);
            await signOut();
            replaceWith("/login");
          }}
          className="mt-4 flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#ff5263]/30 bg-[#ff5263]/10 text-sm font-semibold text-[#ff5263] disabled:cursor-wait disabled:opacity-60"
        >
          <LogOut size={17} />
          {isSigningOut ? t("security.signingOut") : t("security.signOut")}
        </button>
      </section>
    </div>
  );
}

function PasswordField({
  label,
  value,
  setValue,
  visible,
  setVisible,
  autoComplete,
  showLabel,
  hideLabel,
}: {
  label: string;
  value: string;
  setValue: (value: string) => void;
  visible: boolean;
  setVisible: (visible: boolean) => void;
  autoComplete: string;
  showLabel: string;
  hideLabel: string;
}) {
  return (
    <label className="block">
      <span className="text-xs font-semibold text-[#b7c3d4]">{label}</span>
      <div dir="ltr" className="relative mt-2">
        <KeyRound
          size={17}
          className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
        />
        <input
          type={visible ? "text" : "password"}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          autoComplete={autoComplete}
          required
          className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-12 text-sm text-white outline-none focus:border-[#00d9b5]/60"
        />
        <button
          type="button"
          aria-label={`${visible ? hideLabel : showLabel}: ${label}`}
          onClick={() => setVisible(!visible)}
          className="absolute right-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
        >
          {visible ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
    </label>
  );
}
