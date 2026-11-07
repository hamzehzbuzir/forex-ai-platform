"use client";

import { LifeBuoy, Settings, WalletCards } from "lucide-react";

import { SupportContactLinks } from "@/components/profile/SupportPageClient";
import { useLocalization } from "@/components/providers/localization-provider";

// The support page lists the real support channels (WhatsApp and email,
// configured per deployment) next to the FAQ.
export const SUPPORT_PATH = "/profile/support";

/**
 * Shown when this backend does not let users link MT5 accounts themselves
 * (GET /health says mt5_connect_available is false): during the pilot the
 * ForexAI team connects accounts. Offers the support channels directly, with
 * a message that is ready to send. Never shown while that answer is unknown.
 */
export function PilotConnectNotice({
  body,
  reconnect = false,
  className = "",
}: {
  body?: string;
  reconnect?: boolean;
  className?: string;
}) {
  const { t } = useLocalization();

  return (
    <div
      className={`rounded-2xl border border-[#4f8cff]/25 bg-[#4f8cff]/5 p-4 text-start ${className}`}
    >
      <p className="text-sm font-semibold">{t("settingsPage.pilot.title")}</p>
      <p className="mt-1 text-xs leading-5 text-[#8294af]">
        {body ?? t("settingsPage.pilot.body")}
      </p>
      <div className="mt-3">
        <SupportContactLinks
          subject={t("settingsPage.pilot.mailSubject")}
          message={t(
            reconnect
              ? "settingsPage.pilot.reconnectMessage"
              : "settingsPage.pilot.message",
          )}
        />
      </div>
      <a
        href={SUPPORT_PATH}
        className="mt-3 flex min-h-10 items-center justify-center gap-2 text-xs font-semibold text-[#8fb5ff] underline-offset-2 hover:underline"
      >
        <LifeBuoy size={15} /> {t("settingsPage.pilot.helpLink")}
      </a>
    </div>
  );
}

/**
 * Neutral line while it is not known yet whether accounts can be added here:
 * a failed /health check is retried, never presented as the pilot policy.
 */
export function ConnectCheckNote({
  checkFailed,
  className = "",
}: {
  checkFailed: boolean;
  className?: string;
}) {
  const { t } = useLocalization();

  return (
    <p
      role="status"
      className={`text-center text-[10px] leading-4 text-[#8294af] ${className}`}
    >
      {checkFailed
        ? t("settingsPage.connect.checkFailed")
        : t("settingsPage.connect.checking")}
    </p>
  );
}

/**
 * Trades and Analytics with no MT5 account to show. Sends the user to
 * Settings only when they can actually add an account there.
 */
export function NoAccountState({
  accountsLoading,
  hasAccounts,
  loadFailed,
  connectAvailable,
}: {
  accountsLoading: boolean;
  hasAccounts: boolean;
  loadFailed: boolean;
  connectAvailable: boolean | null;
}) {
  const { t } = useLocalization();

  let title: string;
  let hint: string | null = null;
  let action: { href: string; label: string; icon: "settings" | "support" } | null =
    null;

  if (accountsLoading) {
    title = t("header.loadingAccount");
  } else if (loadFailed) {
    title = t("status.accountsLoadFailed");
  } else if (hasAccounts) {
    title = t("header.noAccountSelected");
    hint = t("trades.selectAccountHint");
    action = {
      href: "/settings",
      label: t("trades.openSettings"),
      icon: "settings",
    };
  } else {
    title = t("header.noAccounts");
    if (connectAvailable === true) {
      hint = t("trades.selectAccountHint");
      action = {
        href: "/settings",
        label: t("trades.openSettings"),
        icon: "settings",
      };
    } else if (connectAvailable === false) {
      hint = t("accounts.pilotHint");
      action = {
        href: SUPPORT_PATH,
        label: t("accounts.contactSupport"),
        icon: "support",
      };
    } else {
      hint = t("accounts.noAccountYet");
    }
  }

  return (
    <div className="mt-5 rounded-[22px] border border-dashed border-[#1d2c45] bg-[#0c1628] p-7 text-center">
      <WalletCards size={30} className="mx-auto text-[#4f8cff]" />

      <p className="mt-3 text-sm font-semibold text-white">{title}</p>

      {hint && (
        <p className="mx-auto mt-2 max-w-[330px] text-xs leading-5 text-[#8294af]">
          {hint}
        </p>
      )}

      {action && (
        <a
          href={action.href}
          className="mt-4 inline-flex items-center gap-2 rounded-xl border border-[#1d2c45] bg-[#091323] px-4 py-2 text-xs font-semibold text-[#00d9b5]"
        >
          {action.icon === "settings" ? (
            <Settings size={14} />
          ) : (
            <LifeBuoy size={14} />
          )}
          {action.label}
        </a>
      )}
    </div>
  );
}
