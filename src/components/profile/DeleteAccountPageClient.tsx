"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { Eye, EyeOff, KeyRound, ShieldAlert, Trash2 } from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useAuth } from "@/lib/auth-context";
import {
  ForexApiError,
  apiRequest,
  clearApiSession,
  type MessageResponse,
} from "@/lib/forex-api";

export default function DeleteAccountPageClient() {
  const router = useRouter();
  const { user } = useAuth();
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [isDeleting, setIsDeleting] = useState(false);

  async function handleDelete(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage("");

    if (confirmation.trim() !== "DELETE") {
      setErrorMessage('Type "DELETE" exactly to confirm.');
      return;
    }

    if (!window.confirm("Permanently delete this ForexAI account and all linked backend data?")) {
      return;
    }

    setIsDeleting(true);
    try {
      await apiRequest<MessageResponse>("/users/me", {
        method: "DELETE",
        body: JSON.stringify({ password, confirmation: "DELETE" }),
      });
      clearApiSession();
      router.replace("/register");
      router.refresh();
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Account deletion failed.",
      );
    } finally {
      setIsDeleting(false);
    }
  }

  if (!user) return null;

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title="Delete Account"
        subtitle="Permanently remove your PostgreSQL user and linked data."
      />

      <section className="mt-5 rounded-[24px] border border-[#ff5263]/30 bg-[#ff5263]/10 p-5">
        <div className="flex items-start gap-3">
          <ShieldAlert size={22} className="mt-0.5 shrink-0 text-[#ff5263]" />
          <div>
            <h2 className="font-bold text-[#ff9aa5]">This action cannot be undone</h2>
            <p className="mt-2 text-[11px] leading-6 text-[#b7c3d4]">
              Deleting the account removes the backend user, refresh sessions,
              and linked MT5 account metadata through database cascade deletion.
            </p>
          </div>
        </div>
      </section>

      <form
        onSubmit={handleDelete}
        className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5"
      >
        <div>
          <p className="text-xs text-[#8294af]">Account</p>
          <p className="mt-1 text-sm font-semibold">{user.email}</p>
        </div>

        <label className="mt-5 block">
          <span className="text-xs font-semibold text-[#b7c3d4]">Account password</span>
          <div className="relative mt-2">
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
              className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-12 text-sm text-white outline-none focus:border-[#ff5263]/60"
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

        <label className="mt-4 block">
          <span className="text-xs font-semibold text-[#b7c3d4]">
            Type DELETE to confirm
          </span>
          <input
            value={confirmation}
            onChange={(event) => setConfirmation(event.target.value)}
            placeholder="DELETE"
            required
            className="mt-2 h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-4 text-sm text-white outline-none placeholder:text-[#55657d] focus:border-[#ff5263]/60"
          />
        </label>

        {errorMessage && (
          <div className="mt-4 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs text-[#ff9aa5]">
            {errorMessage}
          </div>
        )}

        <button
          type="submit"
          disabled={isDeleting}
          className="mt-5 flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#ff5263] text-sm font-bold text-white disabled:cursor-wait disabled:opacity-70"
        >
          {isDeleting ? (
            <>
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
              Deleting...
            </>
          ) : (
            <>
              <Trash2 size={18} /> Permanently Delete Account
            </>
          )}
        </button>
      </form>
    </div>
  );
}
