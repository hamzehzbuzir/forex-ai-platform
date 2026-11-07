"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Eye,
  EyeOff,
  KeyRound,
  CirclePause,
  RefreshCw,
  ShieldAlert,
  Trash2,
} from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useLocalization } from "@/components/providers/localization-provider";
import { replaceWith } from "@/lib/hard-navigation";
import { useAuth } from "@/lib/auth-context";
import {
  ForexApiError,
  apiRequest,
  clearApiSession,
  type MessageResponse,
  type MT5Account,
  type MT5AccountListResponse,
} from "@/lib/forex-api";

// Deleting the user does not stop orders the runner already manages at the
// broker, so deletion stays blocked while any linked account still has
// automated trading switched on, or while that cannot be checked.
type AutomationCheck =
  | { status: "checking" }
  | { status: "failed" }
  | { status: "ready"; activeAccounts: MT5Account[] };

async function loadAccountsWithAutomation(): Promise<MT5Account[] | null> {
  try {
    const response =
      await apiRequest<MT5AccountListResponse>("/mt5-accounts");
    return response.accounts.filter((account) => account.ai_trading_enabled);
  } catch {
    return null;
  }
}

export default function DeleteAccountPageClient() {
  const { user } = useAuth();
  const { t } = useLocalization();
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [isDeleting, setIsDeleting] = useState(false);
  const [automation, setAutomation] = useState<AutomationCheck>({
    status: "checking",
  });

  const checkAutomation = useCallback(async () => {
    setAutomation({ status: "checking" });
    const activeAccounts = await loadAccountsWithAutomation();
    setAutomation(
      activeAccounts === null
        ? { status: "failed" }
        : { status: "ready", activeAccounts },
    );
    return activeAccounts;
  }, []);

  const userId = user?.id;

  useEffect(() => {
    if (!userId) return;
    void checkAutomation();
  }, [userId, checkAutomation]);

  async function handleDelete(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage("");

    if (confirmation.trim() !== "DELETE") {
      setErrorMessage(t("deleteAccount.typeError"));
      return;
    }

    // Check again right before deleting: automation may have been switched
    // on in another tab since the page loaded.
    const activeAccounts = await checkAutomation();
    if (activeAccounts === null || activeAccounts.length > 0) {
      return;
    }

    if (!window.confirm(t("deleteAccount.confirmDialog"))) {
      return;
    }

    setIsDeleting(true);
    try {
      await apiRequest<MessageResponse>("/users/me", {
        method: "DELETE",
        body: JSON.stringify({ password, confirmation: "DELETE" }),
      });
      clearApiSession();
      replaceWith("/register");
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : t("deleteAccount.failed"),
      );
    } finally {
      setIsDeleting(false);
    }
  }

  if (!user) return null;

  const blockedByAutomation =
    automation.status === "ready" && automation.activeAccounts.length > 0;
  const canDelete = automation.status === "ready" && !blockedByAutomation;

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title={t("deleteAccount.title")}
        subtitle={t("deleteAccount.subtitle")}
      />

      <section className="mt-5 rounded-[24px] border border-[#ff5263]/30 bg-[#ff5263]/10 p-5">
        <div className="flex items-start gap-3">
          <ShieldAlert size={22} className="mt-0.5 shrink-0 text-[#ff5263]" />
          <div>
            <h2 className="font-bold text-[#ff9aa5]">
              {t("deleteAccount.warningTitle")}
            </h2>
            <p className="mt-2 text-[11px] leading-6 text-[#b7c3d4]">
              {t("deleteAccount.warningBody")}
            </p>
            <p className="mt-2 text-[11px] leading-6 text-[#b7c3d4]">
              {t("deleteAccount.positionsWarning")}
            </p>
          </div>
        </div>
      </section>

      {automation.status === "checking" && (
        <p className="mt-5 flex items-center gap-2 text-xs text-[#8294af]">
          <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#263650] border-t-[#00d9b5]" />
          {t("deleteAccount.checking")}
        </p>
      )}

      {automation.status === "failed" && (
        <section className="mt-5 rounded-[24px] border border-[#ffad32]/30 bg-[#ffad32]/10 p-5">
          <p className="text-[11px] leading-6 text-[#f3d9b0]">
            {t("deleteAccount.checkFailed")}
          </p>
          <button
            type="button"
            onClick={() => void checkAutomation()}
            className="mt-3 flex h-10 items-center gap-2 rounded-xl border border-[#ffad32]/40 px-4 text-xs font-bold text-[#ffad32]"
          >
            <RefreshCw size={15} />
            {t("deleteAccount.retry")}
          </button>
        </section>
      )}

      {automation.status === "ready" && blockedByAutomation && (
        <section className="mt-5 rounded-[24px] border border-[#ffad32]/30 bg-[#ffad32]/10 p-5">
          <div className="flex items-start gap-3">
            <CirclePause size={22} className="mt-0.5 shrink-0 text-[#ffad32]" />
            <div className="min-w-0">
              <h2 className="font-bold text-[#ffd08a]">
                {t("deleteAccount.pauseFirst")}
              </h2>
              <p className="mt-2 text-[11px] leading-6 text-[#f3d9b0]">
                {t("deleteAccount.pauseFirstBody")}
              </p>
              <ul className="mt-2 list-disc space-y-1 ps-4 text-[11px] text-[#f3d9b0]">
                {automation.activeAccounts.map((account) => (
                  <li key={account.id}>
                    {account.account_name}{" "}
                    <span dir="ltr">({account.masked_account_number})</span>
                  </li>
                ))}
              </ul>
              <a
                href="/settings"
                className="mt-3 inline-flex h-10 items-center rounded-xl bg-[#ffad32] px-4 text-xs font-bold text-[#1a1203]"
              >
                {t("deleteAccount.openSettings")}
              </a>
            </div>
          </div>
        </section>
      )}

      <form
        onSubmit={handleDelete}
        className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5"
      >
        <div>
          <p className="text-xs text-[#8294af]">{t("deleteAccount.account")}</p>
          <p className="mt-1 text-sm font-semibold">{user.email}</p>
        </div>

        <label className="mt-5 block">
          <span className="text-xs font-semibold text-[#b7c3d4]">
            {t("deleteAccount.password")}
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
              autoComplete="current-password"
              required
              className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-12 text-sm text-white outline-none focus:border-[#ff5263]/60"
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

        <label className="mt-4 block">
          <span className="text-xs font-semibold text-[#b7c3d4]">
            {t("deleteAccount.typeConfirm")}
          </span>
          <input
            dir="ltr"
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
          disabled={isDeleting || !canDelete}
          className="mt-5 flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#ff5263] text-sm font-bold text-white disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isDeleting ? (
            <>
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
              {t("deleteAccount.deleting")}
            </>
          ) : (
            <>
              <Trash2 size={18} /> {t("deleteAccount.submit")}
            </>
          )}
        </button>
      </form>
    </div>
  );
}
