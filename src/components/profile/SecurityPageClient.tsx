"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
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
import { useAuth } from "@/lib/auth-context";
import {
  ForexApiError,
  apiRequest,
  clearApiSession,
  type MessageResponse,
} from "@/lib/forex-api";

export default function SecurityPageClient() {
  const router = useRouter();
  const { user, signOut } = useAuth();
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
      setErrorMessage("The new password must contain at least 8 characters.");
      return;
    }
    if (!/[A-Z]/.test(newPassword)) {
      setErrorMessage("The new password must include an uppercase letter.");
      return;
    }
    if (!/[0-9]/.test(newPassword)) {
      setErrorMessage("The new password must include a number.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMessage("The new passwords do not match.");
      return;
    }

    setIsSubmitting(true);
    try {
      const response = await apiRequest<MessageResponse>(
        "/users/me/change-password",
        {
          method: "POST",
          body: JSON.stringify({
            current_password: currentPassword,
            new_password: newPassword,
          }),
        },
      );

      setMessage(response.message);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");

      window.setTimeout(() => {
        clearApiSession();
        router.replace("/login");
        router.refresh();
      }, 1500);
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Password change failed.",
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  if (!user) return null;

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title="Password and Security"
        subtitle="Protect your backend ForexAI account."
      />

      <form
        onSubmit={handleChangePassword}
        className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5"
      >
        <div className="flex items-center gap-2">
          <KeyRound size={19} className="text-[#00d9b5]" />
          <h2 className="font-bold">Change Password</h2>
        </div>

        <div className="mt-5 space-y-4">
          <PasswordField
            label="Current password"
            value={currentPassword}
            setValue={setCurrentPassword}
            visible={showCurrent}
            setVisible={setShowCurrent}
            autoComplete="current-password"
          />
          <PasswordField
            label="New password"
            value={newPassword}
            setValue={setNewPassword}
            visible={showNew}
            setVisible={setShowNew}
            autoComplete="new-password"
          />
          <PasswordField
            label="Confirm new password"
            value={confirmPassword}
            setValue={setConfirmPassword}
            visible={showConfirm}
            setVisible={setShowConfirm}
            autoComplete="new-password"
          />
        </div>

        <p className="mt-3 text-[10px] leading-5 text-[#8294af]">
          Use at least 8 characters, one uppercase letter, and one number.
          Changing the password revokes all refresh sessions.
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
              Updating...
            </>
          ) : (
            <>
              <LockKeyhole size={18} />
              Update Password
            </>
          )}
        </button>
      </form>

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <ShieldCheck size={19} className="text-[#4f8cff]" />
          <h2 className="font-bold">Account Protection</h2>
        </div>
        <div className="mt-4 rounded-2xl bg-[#091323] p-4">
          <p className="text-sm font-semibold">Password hashing</p>
          <p className="mt-1 text-[10px] leading-5 text-[#8294af]">
            Your platform password is verified by the backend and stored only
            as an Argon2 password hash.
          </p>
        </div>
        <div className="mt-3 rounded-2xl bg-[#091323] p-4">
          <p className="text-sm font-semibold">Two-factor authentication</p>
          <p className="mt-1 text-[10px] leading-5 text-[#ffad32]">
            Backend 2FA enrollment will be added before production launch.
          </p>
        </div>
      </section>

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <Laptop size={19} className="text-[#00d9b5]" />
          <h2 className="font-bold">Current Session</h2>
        </div>
        <div className="mt-4 flex items-start gap-3 rounded-2xl bg-[#091323] p-4">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#4f8cff]/10 text-[#4f8cff]">
            <Smartphone size={18} />
          </span>
          <div className="min-w-0">
            <p className="text-sm font-semibold">Current browser</p>
            <p className="mt-1 truncate text-[10px] text-[#8294af]">
              {user.email}
            </p>
            <p className="mt-1 text-[10px] text-[#8294af]">
              Last backend login:{" "}
              {user.last_login_at
                ? new Date(user.last_login_at).toLocaleString()
                : "Not available"}
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={async () => {
            await signOut();
            router.replace("/login");
            router.refresh();
          }}
          className="mt-4 flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#ff5263]/30 bg-[#ff5263]/10 text-sm font-semibold text-[#ff5263]"
        >
          <LogOut size={17} />
          Sign Out from This Browser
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
}: {
  label: string;
  value: string;
  setValue: (value: string) => void;
  visible: boolean;
  setVisible: (visible: boolean) => void;
  autoComplete: string;
}) {
  return (
    <label className="block">
      <span className="text-xs font-semibold text-[#b7c3d4]">{label}</span>
      <div className="relative mt-2">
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
          aria-label={visible ? `Hide ${label}` : `Show ${label}`}
          onClick={() => setVisible(!visible)}
          className="absolute right-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
        >
          {visible ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
    </label>
  );
}
