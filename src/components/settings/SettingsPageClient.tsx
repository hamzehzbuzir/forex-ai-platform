"use client";

import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  AlertTriangle,
  Bot,
  BrainCircuit,
  Check,
  ChevronRight,
  Eye,
  EyeOff,
  KeyRound,
  Link2,
  LockKeyhole,
  LogOut,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Save,
  Server,
  ShieldCheck,
  SlidersHorizontal,
  Square,
  Trash2,
  Unplug,
  UserRound,
  X,
} from "lucide-react";
import { navigateTo, replaceWith } from "@/lib/hard-navigation";

import { useAuth } from "@/lib/auth-context";
import {
  ConnectCheckNote,
  PilotConnectNotice,
} from "@/components/accounts/AccountSetup";
import { useLocalization } from "@/components/providers/localization-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { useMt5ConnectAvailability } from "@/hooks/use-mt5-connect-availability";
import {
  ForexApiError,
  apiErrorText,
  apiRequest,
  safeGet,
  safeRemove,
  safeSet,
  type MT5Account,
  type MT5AccountListResponse,
  type MessageResponse,
  type RunnerStatus,
  type TradingMode,
} from "@/lib/forex-api";

type StoredSettings = {
  aiTradingEnabled: boolean;
  riskPerTrade: number;
  dailyLossLimit: number;
  maximumOpenTrades: number;
};


type ActiveModal =
  | { kind: "add" }
  | {
      kind: "details" | "reconnect" | "disconnect" | "remove";
      accountId: string;
    }
  | {
      kind: "enableAi";
      // Connected demo accounts only: the ones this confirmation turns on.
      demoAccounts: MT5Account[];
      skippedLiveAccounts: MT5Account[];
      skippedDisconnectedAccounts: MT5Account[];
    }
  | null;

const defaultSettings: StoredSettings = {
  aiTradingEnabled: false,
  riskPerTrade: 0.25,
  dailyLossLimit: 2,
  maximumOpenTrades: 1,
};

const MAXIMUM_OPEN_TRADES_PER_ACCOUNT = 10;
const RISK_PER_TRADE_RANGE = { min: 0.25, max: 1, step: 0.25 };
const DAILY_LOSS_RANGE = { min: 1, max: 10, step: 0.5 };
const ADD_FORM_ID = "settings-add-account-form";
const RECONNECT_FORM_ID = "settings-reconnect-account-form";

function clampToStep(
  value: unknown,
  range: { min: number; max: number; step: number },
  fallback: number,
) {
  const numeric = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(numeric)) return fallback;

  const stepped =
    range.min + Math.round((numeric - range.min) / range.step) * range.step;
  const clamped = Math.min(range.max, Math.max(range.min, stepped));
  return Number(clamped.toFixed(2));
}

function readStoredSettings(raw: string): StoredSettings {
  const parsed = JSON.parse(raw) as Partial<Record<keyof StoredSettings, unknown>>;

  // Older builds allowed up to 3% risk per trade; never send those back.
  return {
    aiTradingEnabled: parsed.aiTradingEnabled === true,
    riskPerTrade: clampToStep(
      parsed.riskPerTrade,
      RISK_PER_TRADE_RANGE,
      defaultSettings.riskPerTrade,
    ),
    dailyLossLimit: clampToStep(
      parsed.dailyLossLimit,
      DAILY_LOSS_RANGE,
      defaultSettings.dailyLossLimit,
    ),
    maximumOpenTrades: clampToStep(
      parsed.maximumOpenTrades,
      { min: 1, max: MAXIMUM_OPEN_TRADES_PER_ACCOUNT, step: 1 },
      defaultSettings.maximumOpenTrades,
    ),
  };
}

function patchStoredSettings(key: string, patch: Partial<StoredSettings>) {
  if (!key) return;

  let current: Partial<StoredSettings> = {};
  try {
    const raw = safeGet(key);
    if (raw) current = JSON.parse(raw) as Partial<StoredSettings>;
  } catch {
    current = {};
  }

  // Browser storage is only a cache; PostgreSQL holds the real values. A
  // failed write (blocked storage, full quota) is ignored by safeSet, so it
  // never looks like a failed account load.
  safeSet(key, JSON.stringify({ ...current, ...patch }));
}

function fill(template: string, values: Record<string, string | number>) {
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    name in values ? String(values[name]) : match,
  );
}

export default function SettingsPageClient() {
  const { user, signOut } = useAuth();
  const { t, locale } = useLocalization();
  // The account list the header and every other page share. Settings
  // changes accounts through its own requests, so it tells the shared list
  // to reload after each change instead of waiting for a realtime event
  // (deleting an account may not move any of the realtime markers).
  const { refreshAccounts: refreshSharedAccounts } = useSelectedAccount();
  const { available: connectAvailable, checkFailed: connectCheckFailed } =
    useMt5ConnectAvailability();
  const userId = user?.id;
  const isAdmin = user?.role === "ADMIN";

  // Codes from the API client (timeouts, waking server, ...) are shown in
  // the current language; backend validation text as written.
  const errorText = (error: unknown, fallback: string) =>
    apiErrorText(error, t, fallback);
  const syncSharedAccounts = () => void refreshSharedAccounts(true);

  const [settings, setSettings] = useState(defaultSettings);
  const [isDirty, setIsDirty] = useState(false);
  const dirtyRef = useRef(false);
  const [accountsData, setAccountsData] = useState<MT5AccountListResponse>({
    accounts: [],
    used: 0,
    limit: 0,
  });
  const [activeModal, setActiveModal] = useState<ActiveModal>(null);

  const [accountName, setAccountName] = useState("");
  const [brokerName, setBrokerName] = useState("");
  const [serverName, setServerName] = useState("");
  const [accountNumber, setAccountNumber] = useState("");
  const [accountPassword, setAccountPassword] = useState("");
  const [tradingMode, setTradingMode] = useState<TradingMode>("DEMO");
  const [reconnectPassword, setReconnectPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showReconnectPassword, setShowReconnectPassword] = useState(false);
  const [removeConfirmText, setRemoveConfirmText] = useState("");

  const [errorMessage, setErrorMessage] = useState("");
  const [modalError, setModalError] = useState("");
  const [aiError, setAiError] = useState("");
  const [saveError, setSaveError] = useState("");
  // The failed load's error, translated at render time so loadAccounts does
  // not depend on t.
  const [loadError, setLoadError] = useState<{ error: unknown } | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const [toast, setToast] = useState("");
  const [saveConfirmed, setSaveConfirmed] = useState(false);
  const timers = useRef({ toast: 0, save: 0 });

  const [runnerStatuses, setRunnerStatuses] = useState<
    Record<string, RunnerStatus>
  >({});
  const [runnerUnavailable, setRunnerUnavailable] = useState(false);
  const [workingRunnerAccountIds, setWorkingRunnerAccountIds] = useState<
    Set<string>
  >(new Set());
  const [isWorking, setIsWorking] = useState(false);
  const [isSigningOut, setIsSigningOut] = useState(false);

  const settingsKey = userId ? `forex-ai-trading-settings:${userId}` : "";
  const accounts = accountsData.accounts;
  const connectedCount = useMemo(
    () =>
      accounts.filter((account) => account.connection_status === "CONNECTED")
        .length,
    [accounts],
  );
  const aiEnabledCount = useMemo(
    () => accounts.filter((account) => account.ai_trading_enabled).length,
    [accounts],
  );
  const anyAiEnabled = aiEnabledCount > 0;
  const aiMixed = anyAiEnabled && aiEnabledCount < accounts.length;
  const controlsDisabled = isLoading || loadError !== null;
  // The AI state is only known after the latest account load succeeded.
  // Until then (loading, or a failed load) the page must not claim "paused"
  // and the Pause button stays usable: pauseAi fetches its own list.
  const aiStateKnown = !controlsDisabled;
  const aiConfirmedPaused = aiStateKnown && !anyAiEnabled;

  const modalAccount =
    activeModal && "accountId" in activeModal
      ? (accounts.find((account) => account.id === activeModal.accountId) ??
        null)
      : null;

  useEffect(() => {
    const pending = timers.current;
    return () => {
      window.clearTimeout(pending.toast);
      window.clearTimeout(pending.save);
    };
  }, []);

  function showToast(text: string) {
    window.clearTimeout(timers.current.toast);
    setToast(text);
    timers.current.toast = window.setTimeout(() => setToast(""), 3500);
  }

  function showSaveConfirmation() {
    window.clearTimeout(timers.current.save);
    setSaveConfirmed(true);
    timers.current.save = window.setTimeout(
      () => setSaveConfirmed(false),
      2500,
    );
  }

  function setDirty(next: boolean) {
    dirtyRef.current = next;
    setIsDirty(next);
  }

  const loadAccounts = useCallback(async () => {
    try {
      const response = await apiRequest<MT5AccountListResponse>("/mt5-accounts");
      setAccountsData(response);
      setLoadError(null);

      // The AI switch reflects every account, not only the newest one.
      const anyEnabled = response.accounts.some(
        (account) => account.ai_trading_enabled,
      );
      patchStoredSettings(settingsKey, { aiTradingEnabled: anyEnabled });

      // maximumOpenTrades is safety-critical.
      // PostgreSQL is the source of truth, but never overwrite risk values
      // the user has edited and not saved yet.
      if (response.accounts.length > 0) {
        const backendAccount = response.accounts[0];

        setSettings((current) =>
          dirtyRef.current
            ? { ...current, aiTradingEnabled: anyEnabled }
            : {
                ...current,
                maximumOpenTrades: Math.min(
                  backendAccount.maximum_open_trades,
                  MAXIMUM_OPEN_TRADES_PER_ACCOUNT,
                ),
                riskPerTrade: backendAccount.risk_per_trade_percent,
                dailyLossLimit: backendAccount.maximum_daily_loss_percent,
                aiTradingEnabled: anyEnabled,
              },
        );
      } else {
        setSettings((current) => ({ ...current, aiTradingEnabled: false }));
      }
    } catch (error) {
      setLoadError({ error });
    } finally {
      setIsLoading(false);
    }
  }, [settingsKey]);

  useEffect(() => {
    if (!userId) return;

    const storageKey = `forex-ai-trading-settings:${userId}`;
    const stored = safeGet(storageKey);
    setDirty(false);

    if (stored) {
      try {
        setSettings(readStoredSettings(stored));
      } catch {
        safeRemove(storageKey);
      }
    }

    void loadAccounts();
    // Keyed on the user id, not the user object: a token refresh or a
    // cross-tab storage event creates a new user object and must not
    // reload (and overwrite) the sliders.
  }, [loadAccounts, userId]);


  // Returns false when polling should stop (the user is not allowed to
  // read runner status).
  const loadRunnerStatus = useCallback(async () => {
    try {
      const statuses = await apiRequest<RunnerStatus[]>("/runner/status/all");
      const byAccountId: Record<string, RunnerStatus> = {};
      for (const status of statuses) {
        if (status.account_id) byAccountId[status.account_id] = status;
      }
      setRunnerStatuses(byAccountId);
      return true;
    } catch (error) {
      if (error instanceof ForexApiError && error.status === 403) {
        setRunnerUnavailable(true);
        return false;
      }
      // Silent: the cloud-deployed backend has no local runner to report
      // on, and a transient poll failure shouldn't flash an error banner.
      return true;
    }
  }, []);

  useEffect(() => {
    if (!isAdmin) return;

    let interval: number | undefined;
    const poll = async () => {
      const keepPolling = await loadRunnerStatus();
      if (!keepPolling && interval !== undefined) {
        window.clearInterval(interval);
        interval = undefined;
      }
    };

    void poll();
    interval = window.setInterval(() => void poll(), 5000);
    return () => {
      if (interval !== undefined) window.clearInterval(interval);
    };
  }, [isAdmin, loadRunnerStatus]);

  async function startRunner(accountId: string) {
    if (workingRunnerAccountIds.has(accountId)) return;

    setWorkingRunnerAccountIds((prev) => new Set(prev).add(accountId));
    setErrorMessage("");

    try {
      const status = await apiRequest<RunnerStatus>("/runner/start", {
        method: "POST",
        body: JSON.stringify({ account_id: accountId }),
      });
      setRunnerStatuses((prev) => ({ ...prev, [accountId]: status }));
      showToast(t("settingsPage.runner.startedToast"));
    } catch (error) {
      setErrorMessage(errorText(error, t("settingsPage.runner.startFailed")));
    } finally {
      setWorkingRunnerAccountIds((prev) => {
        const next = new Set(prev);
        next.delete(accountId);
        return next;
      });
    }
  }

  async function stopRunner(accountId: string) {
    if (workingRunnerAccountIds.has(accountId)) return;

    setWorkingRunnerAccountIds((prev) => new Set(prev).add(accountId));
    setErrorMessage("");

    try {
      const status = await apiRequest<RunnerStatus>("/runner/stop", {
        method: "POST",
        body: JSON.stringify({ account_id: accountId }),
      });
      setRunnerStatuses((prev) => ({ ...prev, [accountId]: status }));
      showToast(t("settingsPage.runner.stoppedToast"));
    } catch (error) {
      setErrorMessage(errorText(error, t("settingsPage.runner.stopFailed")));
    } finally {
      setWorkingRunnerAccountIds((prev) => {
        const next = new Set(prev);
        next.delete(accountId);
        return next;
      });
    }
  }

  function updateSetting<Key extends keyof StoredSettings>(
    key: Key,
    value: StoredSettings[Key],
  ) {
    setDirty(true);
    setSaveConfirmed(false);
    setSettings((current) => ({ ...current, [key]: value }));
  }

  function resetAddForm() {
    setAccountName("");
    setBrokerName("");
    setServerName("");
    setAccountNumber("");
    setAccountPassword("");
    setTradingMode("DEMO");
    setShowPassword(false);
  }

  // Every modal transition goes through here, so a stale error or a typed
  // password never survives into the next dialog.
  function switchModal(next: ActiveModal) {
    setModalError("");
    resetAddForm();
    setReconnectPassword("");
    setShowReconnectPassword(false);
    setRemoveConfirmText("");
    setActiveModal(next);
  }

  async function retryLoad() {
    setIsLoading(true);
    setLoadError(null);
    await loadAccounts();
  }

  // Turning the AI on always goes through a confirmation sheet that lists
  // exactly which accounts change and with which limits. Only connected
  // demo accounts are turned on: a disconnected account was paused on
  // purpose (Disconnect pauses first), and the trading worker does not
  // re-check the connection once it runs, so turning it on would trade an
  // account the user marked disconnected.
  async function requestEnableAi() {
    if (isWorking || controlsDisabled) return;

    setIsWorking(true);
    setAiError("");

    try {
      const latest = await apiRequest<MT5AccountListResponse>("/mt5-accounts");
      const demo = latest.accounts.filter(
        (account) => account.trading_mode !== "LIVE",
      );
      const demoAccounts = demo.filter(
        (account) => account.connection_status === "CONNECTED",
      );
      const skippedDisconnectedAccounts = demo.filter(
        (account) => account.connection_status !== "CONNECTED",
      );
      const skippedLiveAccounts = latest.accounts.filter(
        (account) => account.trading_mode === "LIVE",
      );

      if (demoAccounts.length === 0) {
        setAiError(
          t(
            skippedDisconnectedAccounts.length > 0
              ? "settingsPage.ai.needConnectedDemo"
              : "settingsPage.ai.needDemo",
          ),
        );
        return;
      }

      switchModal({
        kind: "enableAi",
        demoAccounts,
        skippedLiveAccounts,
        skippedDisconnectedAccounts,
      });
    } catch (error) {
      setAiError(errorText(error, t("settingsPage.ai.statusFailed")));
    } finally {
      setIsWorking(false);
    }
  }

  async function confirmEnableAi() {
    if (activeModal?.kind !== "enableAi" || isWorking) return;

    const targets = activeModal.demoAccounts;
    setIsWorking(true);
    setAiError("");

    try {
      const results = await Promise.allSettled(
        targets.map((account) =>
          apiRequest<MT5Account>(`/mt5-accounts/${account.id}`, {
            method: "PATCH",
            body: JSON.stringify({ ai_trading_enabled: true }),
          }),
        ),
      );
      const failures = targets.flatMap((account, index) => {
        const result = results[index];
        return result.status === "rejected"
          ? [
              `${account.account_name} (${errorText(
                result.reason,
                t("settingsPage.ai.statusFailed"),
              )})`,
            ]
          : [];
      });

      switchModal(null);
      await loadAccounts();
      syncSharedAccounts();

      if (failures.length > 0) {
        setAiError(`${t("settingsPage.ai.enableFailed")} ${failures.join("; ")}`);
      }
      if (failures.length < targets.length) {
        showToast(t("settingsPage.ai.enabledWaiting"));
      }
    } finally {
      setIsWorking(false);
    }
  }

  // Pausing stays one tap and is applied to every account, LIVE included.
  async function pauseAi() {
    if (isWorking) return;

    setIsWorking(true);
    setAiError("");

    try {
      let source = accountsData.accounts;
      let fetched = false;
      try {
        source = (
          await apiRequest<MT5AccountListResponse>("/mt5-accounts")
        ).accounts;
        fetched = true;
      } catch {
        // Fall back to the last loaded list so pausing still works.
      }

      // No fresh list and nothing loaded earlier: the accounts are unknown,
      // so nothing can be paused. Never report "paused" in that case.
      if (!fetched && source.length === 0) {
        setAiError(t("settingsPage.ai.pauseUnreachable"));
        return;
      }

      if (source.length === 0) {
        setSettings((current) => ({ ...current, aiTradingEnabled: false }));
        patchStoredSettings(settingsKey, { aiTradingEnabled: false });
        await loadAccounts();
        showToast(t("settingsPage.ai.paused"));
        return;
      }

      const results = await Promise.allSettled(
        source.map((account) =>
          apiRequest<MT5Account>(`/mt5-accounts/${account.id}`, {
            method: "PATCH",
            body: JSON.stringify({ ai_trading_enabled: false }),
          }),
        ),
      );
      const failures = source.flatMap((account, index) => {
        const result = results[index];
        return result.status === "rejected"
          ? [
              `${account.account_name} (${errorText(
                result.reason,
                t("settingsPage.ai.statusFailed"),
              )})`,
            ]
          : [];
      });

      await loadAccounts();
      syncSharedAccounts();

      if (failures.length > 0) {
        setAiError(`${t("settingsPage.ai.pauseFailed")} ${failures.join("; ")}`);
      } else {
        showToast(t("settingsPage.ai.paused"));
      }
    } finally {
      setIsWorking(false);
    }
  }

  async function saveSettings() {
    if (!settingsKey || controlsDisabled) return;

    const maximumOpenTrades = Math.trunc(settings.maximumOpenTrades);

    if (
      maximumOpenTrades < 1 ||
      maximumOpenTrades > MAXIMUM_OPEN_TRADES_PER_ACCOUNT
    ) {
      setSaveError(
        fill(t("settingsPage.error.maxTradesRange"), {
          max: MAXIMUM_OPEN_TRADES_PER_ACCOUNT,
        }),
      );
      return;
    }

    setIsWorking(true);
    setSaveError("");

    try {
      // Current Settings UX is global, therefore
      // apply the same trader limit to every saved
      // MT5 account. Each account still stores its
      // own durable value in PostgreSQL.
      // Always fetch the latest account list before saving.
      // Do not rely on possibly stale React account state.
      // ai_trading_enabled is deliberately not sent: only the AI switch
      // and Pause may change it, so Save can never resume paused trading.
      const latestAccounts =
        await apiRequest<MT5AccountListResponse>("/mt5-accounts");

      await Promise.all(
        latestAccounts.accounts.map((account) =>
          apiRequest<MT5Account>(`/mt5-accounts/${account.id}`, {
            method: "PATCH",
            body: JSON.stringify({
              maximum_open_trades: maximumOpenTrades,
              risk_per_trade_percent: settings.riskPerTrade,
              maximum_daily_loss_percent: settings.dailyLossLimit,
            }),
          }),
        ),
      );

      patchStoredSettings(settingsKey, {
        riskPerTrade: settings.riskPerTrade,
        dailyLossLimit: settings.dailyLossLimit,
        maximumOpenTrades,
      });

      setDirty(false);
      await loadAccounts();
      showSaveConfirmation();
    } catch (error) {
      setSaveError(errorText(error, t("settingsPage.error.saveFailed")));
    } finally {
      setIsWorking(false);
    }
  }

  async function handleAddAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (connectAvailable !== true || isWorking) return;

    setModalError("");
    setIsWorking(true);

    try {
      await apiRequest<MT5Account>("/mt5-accounts", {
        method: "POST",
        body: JSON.stringify({
          account_name: accountName.trim(),
          broker_name: brokerName.trim(),
          server_name: serverName.trim(),
          account_number: accountNumber.trim(),
          trading_mode: tradingMode,
          maximum_open_trades: settings.maximumOpenTrades,
          risk_per_trade_percent: settings.riskPerTrade,
          maximum_daily_loss_percent: settings.dailyLossLimit,
          // New accounts always start with the AI off; turning it on is
          // an explicit, confirmed step.
          ai_trading_enabled: false,
          trading_password: accountPassword,
        }),
      });

      switchModal(null);
      await loadAccounts();
      syncSharedAccounts();
      showToast(t("settingsPage.add.success"));
    } catch (error) {
      setModalError(errorText(error, t("settingsPage.add.failed")));
    } finally {
      setAccountPassword("");
      setIsWorking(false);
    }
  }

  async function disconnectAccount(account: MT5Account) {
    if (isWorking) return;

    setIsWorking(true);
    setModalError("");

    try {
      // Pause first so "disconnected" never means "still trading".
      if (account.ai_trading_enabled) {
        await apiRequest<MT5Account>(`/mt5-accounts/${account.id}`, {
          method: "PATCH",
          body: JSON.stringify({ ai_trading_enabled: false }),
        });
      }
      await apiRequest<MT5Account>(`/mt5-accounts/${account.id}/disconnect`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      await loadAccounts();
      syncSharedAccounts();
      switchModal({ kind: "details", accountId: account.id });
      showToast(t("settingsPage.disconnect.success"));
    } catch (error) {
      setModalError(errorText(error, t("settingsPage.disconnect.failed")));
      // The pause may have gone through even if the disconnect failed.
      void loadAccounts();
      syncSharedAccounts();
    } finally {
      setIsWorking(false);
    }
  }

  async function handleReconnect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!modalAccount || connectAvailable !== true || isWorking) return;

    const accountId = modalAccount.id;
    setIsWorking(true);
    setModalError("");

    try {
      await apiRequest<MT5Account>(`/mt5-accounts/${accountId}/connect`, {
        method: "POST",
        body: JSON.stringify({ trading_password: reconnectPassword }),
      });
      await loadAccounts();
      syncSharedAccounts();
      switchModal({ kind: "details", accountId });
      showToast(t("settingsPage.reconnect.success"));
    } catch (error) {
      setModalError(errorText(error, t("settingsPage.reconnect.failed")));
    } finally {
      setReconnectPassword("");
      setIsWorking(false);
    }
  }

  async function removeAccount(account: MT5Account) {
    if (isWorking) return;
    if (account.ai_trading_enabled) {
      setModalError(t("settingsPage.remove.aiBlocked"));
      return;
    }
    if (removeConfirmText.trim() !== account.account_name.trim()) return;

    setIsWorking(true);
    setModalError("");

    try {
      await apiRequest<MessageResponse>(`/mt5-accounts/${account.id}`, {
        method: "DELETE",
      });
      switchModal(null);
      await loadAccounts();
      syncSharedAccounts();
      showToast(t("settingsPage.remove.success"));
    } catch (error) {
      setModalError(errorText(error, t("settingsPage.remove.failed")));
    } finally {
      setIsWorking(false);
    }
  }

  if (!user) return null;

  const canAddAccount = accountsData.used < user.account_limit;
  // There are no paid tiers: everyone is on free early access, and the
  // backend plan only sets how many MT5 accounts can be linked. Same wording
  // as the Profile and Subscription pages.
  const accessLabel = t("subscription.earlyAccess");
  const accountLimitText = (
    user.account_limit === 1
      ? t("subscription.accountLimitOne")
      : t("subscription.accountLimitMany")
  ).replace("{count}", String(user.account_limit));
  const statusLabel = (account: MT5Account) =>
    t(`settingsPage.status.${account.connection_status}`);
  const modeLabel = (mode: TradingMode) => t(`settingsPage.mode.${mode}`);

  return (
    <>
      <section className="space-y-5 px-4 py-5">
        <div>
          <div className="flex items-center gap-2">
            <SlidersHorizontal size={23} className="text-[#00d9b5]" />
            <h1 className="text-2xl font-bold tracking-tight">{t("settings.title")}</h1>
          </div>
          <p className="mt-1 text-sm leading-5 text-[#8294af]">
            {t("settings.subtitle")}
          </p>
        </div>

        {errorMessage && (
          <div
            role="alert"
            className="rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs leading-5 text-[#ff9aa5]"
          >
            {errorMessage}
          </div>
        )}

        <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 items-start gap-3">
              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[#00d9b5]/10 text-[#00d9b5]">
                <Link2 size={21} />
              </span>
              <div className="min-w-0">
                <h2 className="text-base font-bold">{t("settings.mt5Accounts")}</h2>
                <p className="mt-1 text-xs leading-5 text-[#8294af]">
                  {t("settings.mt5AccountsSubtitle")}
                </p>
              </div>
            </div>
            <span className="shrink-0 rounded-full border border-[#00d9b5]/30 bg-[#00d9b5]/10 px-2.5 py-1 text-[9px] font-bold text-[#00d9b5]">
              {connectedCount} {t("settings.connected")}
            </span>
          </div>

          <div className="mt-4 flex items-center justify-between rounded-xl border border-[#1d2c45] bg-[#091323] p-3">
            <div>
              <p className="text-[10px] uppercase tracking-wide text-[#8294af]">
                {t("subscription.yourAccess")}
              </p>
              <p className="mt-1 text-sm font-semibold">{accessLabel}</p>
            </div>
            <span className="rounded-full bg-[#00d9b5]/10 px-2.5 py-1 text-[9px] font-bold text-[#00d9b5]">
              {accountLimitText}
            </span>
          </div>

          {isLoading ? (
            <div className="mt-4 h-32 animate-pulse rounded-2xl bg-[#091323]" />
          ) : loadError ? (
            <div
              role="alert"
              className="mt-4 rounded-2xl border border-[#ff5263]/25 bg-[#ff5263]/5 px-4 py-6 text-center"
            >
              <AlertTriangle size={24} className="mx-auto text-[#ff9aa5]" />
              <p className="mt-3 text-sm font-semibold">
                {t("settingsPage.load.failedTitle")}
              </p>
              <p className="mt-1 text-xs leading-5 text-[#8294af]">
                {errorText(loadError.error, t("settingsPage.error.loadAccounts"))}
              </p>
              <p className="mt-1 text-[10px] leading-4 text-[#8294af]">
                {t("settingsPage.load.failedBody")}
              </p>
              <button
                type="button"
                onClick={() => void retryLoad()}
                className="mx-auto mt-4 flex h-10 items-center justify-center gap-2 rounded-xl border border-[#1d2c45] bg-[#091323] px-5 text-sm font-semibold text-white"
              >
                <RefreshCw size={15} /> {t("settingsPage.load.retry")}
              </button>
            </div>
          ) : accounts.length > 0 ? (
            <div className="mt-4 space-y-3">
              {accounts.map((account) => (
                <button
                  key={account.id}
                  type="button"
                  onClick={() =>
                    switchModal({ kind: "details", accountId: account.id })
                  }
                  className="flex w-full items-center gap-3 rounded-2xl border border-[#1d2c45] bg-[#091323] p-3 text-start transition hover:border-[#00d9b5]/40"
                >
                  <span
                    className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${
                      account.connection_status === "CONNECTED"
                        ? "bg-[#00d9b5]/10 text-[#00d9b5]"
                        : "bg-[#ffad32]/10 text-[#ffad32]"
                    }`}
                  >
                    {account.connection_status === "CONNECTED" ? (
                      <Link2 size={18} />
                    ) : (
                      <Unplug size={18} />
                    )}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <p className="truncate text-sm font-semibold">
                        {account.account_name}
                      </p>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[8px] font-bold ${
                          account.connection_status === "CONNECTED"
                            ? "bg-[#00d9b5]/10 text-[#00d9b5]"
                            : "bg-[#8294af]/10 text-[#8294af]"
                        }`}
                      >
                        {statusLabel(account)}
                      </span>
                    </div>
                    <p className="mt-1 truncate text-[10px] text-[#8294af]">
                      {account.broker_name} · {account.server_name}
                    </p>
                    <p className="mt-1 text-[10px] text-[#8294af]">
                      {account.masked_account_number} · {modeLabel(account.trading_mode)}
                    </p>
                  </div>
                  <ChevronRight size={17} className="shrink-0 text-[#8294af] rtl:rotate-180" />
                </button>
              ))}
            </div>
          ) : (
            <div className="mt-4 rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] px-4 py-8 text-center">
              <Unplug size={26} className="mx-auto text-[#55657d]" />
              <p className="mt-3 text-sm font-semibold">{t("settings.noAccounts")}</p>
              {connectAvailable === true && (
                <p className="mt-1 text-xs text-[#8294af]">
                  {t("settings.addFirstAccount")}
                </p>
              )}
            </div>
          )}

          {connectAvailable === false ? (
            <PilotConnectNotice className="mt-4" />
          ) : (
            <>
              <button
                type="button"
                disabled={!canAddAccount || connectAvailable !== true}
                onClick={() => switchModal({ kind: "add" })}
                className="mt-4 flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-not-allowed disabled:bg-[#263650] disabled:text-[#8294af]"
              >
                <Plus size={17} /> {t("settings.addMt5")}
              </button>
              {connectAvailable === null && (
                <ConnectCheckNote
                  checkFailed={connectCheckFailed}
                  className="mt-2"
                />
              )}
            </>
          )}
          <p className="mt-2 text-center text-[10px] text-[#8294af]">
            {accountsData.used} / {user.account_limit} {t("settings.accountsUsed")}
          </p>

          <div className="mt-4 flex items-start gap-2 rounded-xl border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-3">
            <ShieldCheck size={17} className="mt-0.5 shrink-0 text-[#4f8cff]" />
            <p className="text-[10px] leading-5 text-[#8294af]">
              {t("settings.securityNote")}
            </p>
          </div>
        </section>

        <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
          <div className="flex items-center gap-2">
            <BrainCircuit size={19} className="text-[#00d9b5]" />
            <h2 className="text-base font-bold">{t("settings.aiControls")}</h2>
          </div>
          <SettingToggle
            icon={<Bot size={18} />}
            title={t("settings.automatedTrading")}
            subtitle={t("settings.automatedTradingSubtitle")}
            enabled={aiStateKnown && anyAiEnabled}
            unknown={!aiStateKnown}
            disabled={isWorking || controlsDisabled}
            statusText={
              !aiStateKnown
                ? t("settingsPage.ai.statusUnknown")
                : aiMixed
                  ? fill(t("settingsPage.ai.mixed"), {
                      on: aiEnabledCount,
                      total: accounts.length,
                    })
                  : undefined
            }
            onToggle={() =>
              void (anyAiEnabled ? pauseAi() : requestEnableAi())
            }
          />
          <button
            type="button"
            onClick={() => void pauseAi()}
            disabled={aiConfirmedPaused || isWorking}
            className="mt-3 flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#ffad32]/30 bg-[#ffad32]/10 text-sm font-semibold text-[#ffad32] disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Pause size={17} />
            {aiConfirmedPaused ? t("settings.aiPaused") : t("settings.pauseAi")}
          </button>
          {aiError && (
            <div
              role="alert"
              className="mt-3 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs leading-5 text-[#ff9aa5]"
            >
              {aiError}
            </div>
          )}

          {isAdmin && (
            <div className="mt-4 border-t border-[#1d2c45] pt-4">
              <span className="text-xs font-semibold text-[#8294af]">
                {t("settingsPage.runner.title")}
              </span>
              <p className="mt-1 text-[10px] leading-4 text-[#8294af]">
                {t("settingsPage.runner.description")}
              </p>

              {runnerUnavailable ? (
                <p className="mt-3 text-[10px] text-[#ffad32]">
                  {t("settingsPage.runner.unavailable")}
                </p>
              ) : accounts.length === 0 ? (
                <p className="mt-3 text-[10px] text-[#8294af]">
                  {t("settingsPage.runner.noAccounts")}
                </p>
              ) : (
                <div className="mt-3 space-y-3">
                  {accounts.map((account) => {
                    const status = runnerStatuses[account.id];
                    const isWorkingThisAccount =
                      workingRunnerAccountIds.has(account.id);

                    return (
                      <div
                        key={account.id}
                        className="rounded-xl border border-[#1d2c45] bg-[#091323] p-3"
                      >
                        <div className="flex items-center justify-between">
                          <span className="truncate text-xs font-semibold">
                            {account.account_name}
                          </span>
                          <span
                            className={`flex shrink-0 items-center gap-1.5 text-xs font-bold ${
                              status?.running
                                ? "text-[#00d9b5]"
                                : "text-[#8294af]"
                            }`}
                          >
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${
                                status?.running
                                  ? "bg-[#00d9b5]"
                                  : "bg-[#8294af]"
                              }`}
                            />
                            {status?.running
                              ? fill(t("settingsPage.runner.running"), {
                                  pid: status.pid ?? "-",
                                })
                              : t("settingsPage.runner.stopped")}
                          </span>
                        </div>
                        {status?.running ? (
                          <button
                            type="button"
                            onClick={() => void stopRunner(account.id)}
                            disabled={isWorkingThisAccount}
                            className="mt-2 flex h-10 w-full items-center justify-center gap-2 rounded-xl border border-[#ff5c5c]/30 bg-[#ff5c5c]/10 text-sm font-semibold text-[#ff5c5c] disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            <Square size={16} />
                            {isWorkingThisAccount
                              ? t("settingsPage.runner.stopping")
                              : t("settingsPage.runner.stop")}
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => void startRunner(account.id)}
                            disabled={isWorkingThisAccount}
                            className="mt-2 flex h-10 w-full items-center justify-center gap-2 rounded-xl border border-[#00d9b5]/30 bg-[#00d9b5]/10 text-sm font-semibold text-[#00d9b5] disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            <Play size={16} />
                            {isWorkingThisAccount
                              ? t("settingsPage.runner.starting")
                              : t("settingsPage.runner.start")}
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </section>

        <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <ShieldCheck size={19} className="text-[#4f8cff]" />
              <h2 className="text-base font-bold">{t("settings.riskManagement")}</h2>
            </div>
            {isDirty && (
              <span className="shrink-0 rounded-full border border-[#ffad32]/30 bg-[#ffad32]/10 px-2.5 py-1 text-[9px] font-bold text-[#ffad32]">
                {t("settingsPage.unsaved")}
              </span>
            )}
          </div>
          <RangeSetting
            title={t("settings.riskPerTrade")}
            value={`${settings.riskPerTrade.toFixed(2)}%`}
            min={RISK_PER_TRADE_RANGE.min}
            max={RISK_PER_TRADE_RANGE.max}
            step={RISK_PER_TRADE_RANGE.step}
            numberValue={settings.riskPerTrade}
            disabled={controlsDisabled}
            onChange={(value) => updateSetting("riskPerTrade", value)}
          />
          <RangeSetting
            title={t("settings.dailyLossLimit")}
            value={`${settings.dailyLossLimit.toFixed(1)}%`}
            min={DAILY_LOSS_RANGE.min}
            max={DAILY_LOSS_RANGE.max}
            step={DAILY_LOSS_RANGE.step}
            numberValue={settings.dailyLossLimit}
            disabled={controlsDisabled}
            onChange={(value) => updateSetting("dailyLossLimit", value)}
          />
          <RangeSetting
            title={t("settings.maxOpenTrades")}
            value={String(settings.maximumOpenTrades)}
            min={1}
            max={MAXIMUM_OPEN_TRADES_PER_ACCOUNT}
            step={1}
            numberValue={settings.maximumOpenTrades}
            disabled={controlsDisabled}
            onChange={(value) =>
              updateSetting(
                "maximumOpenTrades",
                Math.min(value, MAXIMUM_OPEN_TRADES_PER_ACCOUNT),
              )
            }
          />
          <p className="mt-1 text-[10px] leading-5 text-[#8294af]">
            {t("settings.concurrentTradeRule")}
          </p>
          <p className="mt-1 text-[10px] leading-5 text-[#4f8cff]">
            {t("settingsPage.riskLimitsNote")}
          </p>
          <p className="mt-1 text-[10px] leading-5 text-[#ffad32]">
            {t("settings.goldMinimumRule")}
          </p>
        </section>

        <section className="overflow-hidden rounded-[22px] border border-[#1d2c45] bg-[#0c1628]">
          <AccountButton
            icon={<UserRound size={18} className="text-[#4f8cff]" />}
            label={t("settings.profileInfo")}
            onClick={() => navigateTo("/profile")}
          />
          <AccountButton
            icon={<LockKeyhole size={18} className="text-[#00d9b5]" />}
            label={t("settings.passwordSecurity")}
            onClick={() => navigateTo("/profile/security")}
          />
          <AccountButton
            icon={<LogOut size={18} />}
            label={
              isSigningOut ? t("settings.signingOut") : t("settings.signOut")
            }
            danger
            disabled={isSigningOut}
            onClick={async () => {
              if (isSigningOut) return;
              setIsSigningOut(true);
              await signOut();
              replaceWith("/login");
            }}
          />
        </section>

        {saveError && (
          <div
            role="alert"
            className="rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs leading-5 text-[#ff9aa5]"
          >
            {saveError}
          </div>
        )}
        <button
          type="button"
          onClick={() => void saveSettings()}
          disabled={isWorking || controlsDisabled}
          className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-not-allowed disabled:opacity-60"
        >
          {saveConfirmed ? (
            <>
              <Check size={18} /> {t("settings.savedSuccessfully")}
            </>
          ) : (
            <>
              <Save size={18} /> {t("settings.saveSettings")}
            </>
          )}
        </button>
      </section>

      <div
        role="status"
        aria-live="polite"
        className="pointer-events-none fixed inset-x-0 bottom-24 z-[90] flex justify-center px-4"
      >
        {toast && (
          <div className="flex max-w-[480px] items-center gap-2 rounded-xl border border-[#00d9b5]/30 bg-[#0c1628] px-4 py-3 text-xs font-semibold leading-5 text-[#00d9b5] shadow-lg shadow-black/40">
            <Check size={15} className="shrink-0" />
            {toast}
          </div>
        )}
      </div>

      {activeModal?.kind === "add" && connectAvailable === true && (
        <Modal
          title={t("settings.addMt5")}
          subtitle={fill(t("settingsPage.add.subtitle"), {
            limit: user.account_limit,
          })}
          onClose={() => switchModal(null)}
          errorMessage={modalError}
          actions={
            <button
              type="submit"
              form={ADD_FORM_ID}
              disabled={isWorking}
              className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-wait disabled:opacity-70"
            >
              {isWorking
                ? t("settingsPage.add.connecting")
                : t("settingsPage.add.submit")}
            </button>
          }
        >
          <form id={ADD_FORM_ID} onSubmit={handleAddAccount} className="space-y-4">
            <div>
              <span className="text-xs font-semibold">
                {t("settingsPage.add.accountType")}
              </span>
              <div className="mt-2 grid grid-cols-2 gap-2">
                {(["DEMO", "LIVE"] as TradingMode[]).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    aria-pressed={tradingMode === mode}
                    onClick={() => setTradingMode(mode)}
                    className={`h-11 rounded-xl border text-sm font-semibold ${
                      tradingMode === mode
                        ? "border-[#00d9b5] bg-[#00d9b5]/10 text-[#00d9b5]"
                        : "border-[#1d2c45] bg-[#091323] text-[#8294af]"
                    }`}
                  >
                    {modeLabel(mode)}
                  </button>
                ))}
              </div>
              <p
                className={`mt-2 text-[10px] leading-4 ${
                  tradingMode === "LIVE" ? "text-[#ffad32]" : "text-[#8294af]"
                }`}
              >
                {t("settingsPage.liveViewOnly")}
              </p>
            </div>

            <TextField
              label={t("settingsPage.add.accountName")}
              value={accountName}
              onChange={setAccountName}
              placeholder={t("settingsPage.add.accountNamePlaceholder")}
            />
            <TextField
              label={t("settingsPage.add.brokerName")}
              value={brokerName}
              onChange={setBrokerName}
              placeholder="IC Markets"
            />
            <TextField
              label={t("settingsPage.add.server")}
              value={serverName}
              onChange={setServerName}
              placeholder="Broker-Demo"
              icon={<Server size={17} />}
            />
            <TextField
              label={t("settingsPage.add.accountNumber")}
              value={accountNumber}
              onChange={(value) => setAccountNumber(value.replace(/\D/g, ""))}
              placeholder={t("settingsPage.add.accountNumberPlaceholder")}
              inputMode="numeric"
              icon={<UserRound size={17} />}
            />
            <PasswordInput
              label={t("settingsPage.add.tradingPassword")}
              value={accountPassword}
              onChange={setAccountPassword}
              visible={showPassword}
              onToggle={() => setShowPassword((current) => !current)}
            />
          </form>
        </Modal>
      )}

      {activeModal?.kind === "details" && modalAccount && (
        <Modal
          title={modalAccount.account_name}
          subtitle={`${modalAccount.broker_name} · ${modalAccount.server_name}`}
          onClose={() => switchModal(null)}
          errorMessage={modalError}
          actions={
            <div className="space-y-2">
              {modalAccount.connection_status === "CONNECTED" ? (
                <button
                  type="button"
                  disabled={isWorking}
                  onClick={() =>
                    switchModal({
                      kind: "disconnect",
                      accountId: modalAccount.id,
                    })
                  }
                  className="flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#ffad32]/30 bg-[#ffad32]/10 text-sm font-semibold text-[#ffad32] disabled:opacity-60"
                >
                  <Unplug size={17} /> {t("settingsPage.disconnect.button")}
                </button>
              ) : connectAvailable === false ? (
                <PilotConnectNotice
                  body={t("settingsPage.pilot.reconnectBody")}
                  reconnect
                />
              ) : (
                <>
                  <button
                    type="button"
                    disabled={connectAvailable !== true}
                    onClick={() =>
                      switchModal({
                        kind: "reconnect",
                        accountId: modalAccount.id,
                      })
                    }
                    className="flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-not-allowed disabled:bg-[#263650] disabled:text-[#8294af]"
                  >
                    <Link2 size={17} /> {t("settingsPage.reconnect.button")}
                  </button>
                  {connectAvailable === null && (
                    <ConnectCheckNote checkFailed={connectCheckFailed} />
                  )}
                </>
              )}
              <button
                type="button"
                disabled={isWorking}
                onClick={() =>
                  switchModal({ kind: "remove", accountId: modalAccount.id })
                }
                className="flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#ff5263]/30 bg-[#ff5263]/10 text-sm font-semibold text-[#ff5263] disabled:opacity-60"
              >
                <Trash2 size={17} /> {t("settingsPage.remove.button")}
              </button>
            </div>
          }
        >
          <div className="grid grid-cols-2 gap-3">
            <Detail
              label={t("settingsPage.detail.account")}
              value={modalAccount.masked_account_number}
            />
            <Detail
              label={t("settingsPage.detail.mode")}
              value={modeLabel(modalAccount.trading_mode)}
            />
            <Detail
              label={t("settingsPage.detail.status")}
              value={statusLabel(modalAccount)}
            />
            <Detail
              label={t("settingsPage.detail.aiTrading")}
              value={
                modalAccount.trading_mode === "LIVE"
                  ? t("settingsPage.detail.viewOnly")
                  : modalAccount.ai_trading_enabled
                    ? t("settingsPage.on")
                    : t("settingsPage.off")
              }
            />
            <Detail
              label={t("settingsPage.detail.lastConnected")}
              value={
                modalAccount.last_connected_at
                  ? new Date(modalAccount.last_connected_at).toLocaleString(locale)
                  : t("settingsPage.detail.never")
              }
            />
            <Detail
              label={t("settingsPage.detail.balance")}
              value={
                modalAccount.balance == null
                  ? t("settingsPage.detail.unavailable")
                  : `${modalAccount.balance.toFixed(2)} ${modalAccount.currency ?? ""}`.trim()
              }
            />
            <Detail
              label={t("settingsPage.detail.equity")}
              value={
                modalAccount.equity == null
                  ? t("settingsPage.detail.unavailable")
                  : `${modalAccount.equity.toFixed(2)} ${modalAccount.currency ?? ""}`.trim()
              }
            />
            <Detail
              label={t("settingsPage.detail.maxTrades")}
              value={`${modalAccount.maximum_open_trades} / ${MAXIMUM_OPEN_TRADES_PER_ACCOUNT}`}
            />
            <Detail
              label={t("settingsPage.detail.goldAccess")}
              value={
                modalAccount.currency !== "USD"
                  ? t("settingsPage.detail.goldUsdRequired")
                  : modalAccount.balance != null &&
                      modalAccount.equity != null &&
                      modalAccount.balance >= 200 &&
                      modalAccount.equity >= 200
                    ? t("settingsPage.detail.goldEligible")
                    : t("settingsPage.detail.goldBlocked")
              }
            />
          </div>
        </Modal>
      )}

      {activeModal?.kind === "disconnect" && modalAccount && (
        <Modal
          title={t("settingsPage.disconnect.title")}
          subtitle={modalAccount.account_name}
          onClose={() =>
            switchModal({ kind: "details", accountId: modalAccount.id })
          }
          errorMessage={modalError}
          actions={
            <ConfirmActions
              cancelLabel={t("settingsPage.cancel")}
              onCancel={() =>
                switchModal({ kind: "details", accountId: modalAccount.id })
              }
              confirmLabel={
                isWorking
                  ? t("settingsPage.working")
                  : t("settingsPage.disconnect.confirm")
              }
              confirmTone="warning"
              confirmDisabled={isWorking}
              onConfirm={() => void disconnectAccount(modalAccount)}
            />
          }
        >
          <div className="space-y-3 text-xs leading-5 text-[#c5d0e0]">
            <p>{t("settingsPage.disconnect.body")}</p>
            {connectAvailable === false && (
              <p className="text-[#ffad32]">
                {t("settingsPage.pilot.reconnectBody")}
              </p>
            )}
          </div>
        </Modal>
      )}

      {activeModal?.kind === "remove" && modalAccount && (
        <Modal
          title={t("settingsPage.remove.title")}
          subtitle={modalAccount.account_name}
          onClose={() =>
            switchModal({ kind: "details", accountId: modalAccount.id })
          }
          errorMessage={modalError}
          actions={
            <ConfirmActions
              cancelLabel={t("settingsPage.cancel")}
              onCancel={() =>
                switchModal({ kind: "details", accountId: modalAccount.id })
              }
              confirmLabel={
                isWorking
                  ? t("settingsPage.working")
                  : t("settingsPage.remove.confirm")
              }
              confirmTone="danger"
              confirmDisabled={
                isWorking ||
                modalAccount.ai_trading_enabled ||
                removeConfirmText.trim() !== modalAccount.account_name.trim()
              }
              onConfirm={() => void removeAccount(modalAccount)}
            />
          }
        >
          <div className="space-y-4">
            <div className="flex items-start gap-2 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/5 p-3">
              <AlertTriangle size={17} className="mt-0.5 shrink-0 text-[#ff5263]" />
              <p className="text-xs leading-5 text-[#ff9aa5]">
                {t("settingsPage.remove.warning")}
              </p>
            </div>
            {modalAccount.ai_trading_enabled ? (
              <p className="rounded-xl border border-[#ffad32]/30 bg-[#ffad32]/10 p-3 text-xs leading-5 text-[#ffad32]">
                {t("settingsPage.remove.aiBlocked")}
              </p>
            ) : (
              <label className="block">
                <span className="text-xs font-semibold">
                  {t("settingsPage.remove.typeToConfirm")}{" "}
                  <span dir="auto" className="font-bold text-white">
                    {modalAccount.account_name}
                  </span>
                </span>
                <input
                  value={removeConfirmText}
                  onChange={(event) => setRemoveConfirmText(event.target.value)}
                  autoComplete="off"
                  spellCheck={false}
                  dir="auto"
                  className="mt-2 h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-4 text-sm text-white outline-none focus:border-[#ff5263]/60"
                />
              </label>
            )}
          </div>
        </Modal>
      )}

      {activeModal?.kind === "reconnect" &&
        modalAccount &&
        connectAvailable === true && (
          <Modal
            title={t("settingsPage.reconnect.title")}
            subtitle={t("settingsPage.reconnect.subtitle")}
            onClose={() =>
              switchModal({ kind: "details", accountId: modalAccount.id })
            }
            errorMessage={modalError}
            actions={
              <button
                type="submit"
                form={RECONNECT_FORM_ID}
                disabled={isWorking}
                className="flex h-12 w-full items-center justify-center rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-wait disabled:opacity-70"
              >
                {isWorking
                  ? t("settingsPage.reconnect.reconnecting")
                  : t("settingsPage.reconnect.button")}
              </button>
            }
          >
            <form
              id={RECONNECT_FORM_ID}
              onSubmit={handleReconnect}
              className="space-y-4"
            >
              <Detail
                label={t("settingsPage.detail.account")}
                value={modalAccount.masked_account_number}
              />
              <PasswordInput
                label={t("settingsPage.add.tradingPassword")}
                value={reconnectPassword}
                onChange={setReconnectPassword}
                visible={showReconnectPassword}
                onToggle={() => setShowReconnectPassword((current) => !current)}
              />
            </form>
          </Modal>
        )}

      {activeModal?.kind === "enableAi" && (
        <Modal
          title={t("settingsPage.enable.title")}
          subtitle={t("settingsPage.enable.subtitle")}
          onClose={() => switchModal(null)}
          errorMessage={modalError}
          actions={
            <ConfirmActions
              cancelLabel={t("settingsPage.cancel")}
              onCancel={() => switchModal(null)}
              confirmLabel={
                isWorking
                  ? t("settingsPage.working")
                  : t("settingsPage.enable.confirm")
              }
              confirmTone="primary"
              confirmDisabled={isWorking}
              onConfirm={() => void confirmEnableAi()}
            />
          }
        >
          <div className="space-y-4">
            <div className="flex items-start gap-2 rounded-xl border border-[#ffad32]/30 bg-[#ffad32]/10 p-3">
              <AlertTriangle size={17} className="mt-0.5 shrink-0 text-[#ffad32]" />
              <div className="space-y-1 text-xs leading-5 text-[#ffd59a]">
                <p className="font-semibold">{t("settingsPage.enable.honest")}</p>
                <p>{t("settingsPage.enable.goldNote")}</p>
                <p>{t("settingsPage.enable.noGuarantee")}</p>
                <p>{t("settingsPage.enable.workerNote")}</p>
              </div>
            </div>

            <div>
              <p className="text-xs font-semibold">
                {t("settingsPage.enable.accountsHeading")}
              </p>
              <ul className="mt-2 space-y-2">
                {activeModal.demoAccounts.map((account) => (
                  <li
                    key={account.id}
                    className="rounded-xl border border-[#1d2c45] bg-[#091323] p-3"
                  >
                    <p className="truncate text-sm font-semibold">
                      {account.account_name}
                    </p>
                    <p className="mt-0.5 text-[10px] text-[#8294af]">
                      {account.masked_account_number} ·{" "}
                      {modeLabel(account.trading_mode)} ·{" "}
                      <span className="font-semibold text-[#00d9b5]">
                        {statusLabel(account)}
                      </span>
                    </p>
                    <dl className="mt-2 grid grid-cols-3 gap-2 text-[10px]">
                      <div>
                        <dt className="text-[#8294af]">
                          {t("settingsPage.enable.riskPerTrade")}
                        </dt>
                        <dd className="mt-0.5 font-bold text-white">
                          {account.risk_per_trade_percent.toFixed(2)}%
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[#8294af]">
                          {t("settingsPage.enable.dailyLoss")}
                        </dt>
                        <dd className="mt-0.5 font-bold text-white">
                          {account.maximum_daily_loss_percent.toFixed(1)}%
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[#8294af]">
                          {t("settingsPage.enable.maxTrades")}
                        </dt>
                        <dd className="mt-0.5 font-bold text-white">
                          {account.maximum_open_trades}
                        </dd>
                      </div>
                    </dl>
                  </li>
                ))}
              </ul>
            </div>

            {activeModal.skippedDisconnectedAccounts.length > 0 && (
              <p className="text-[10px] leading-4 text-[#ffad32]">
                {t("settingsPage.enable.disconnectedSkipped")}{" "}
                {activeModal.skippedDisconnectedAccounts
                  .map(
                    (account) =>
                      `${account.account_name} (${statusLabel(account)})`,
                  )
                  .join(", ")}
              </p>
            )}

            {activeModal.skippedLiveAccounts.length > 0 && (
              <p className="text-[10px] leading-4 text-[#8294af]">
                {t("settingsPage.enable.liveSkipped")}{" "}
                {activeModal.skippedLiveAccounts
                  .map((account) => account.account_name)
                  .join(", ")}
              </p>
            )}

            {isDirty && (
              <p className="text-[10px] leading-4 text-[#ffad32]">
                {t("settingsPage.enable.unsavedNote")}
              </p>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}


function SettingToggle({
  icon,
  title,
  subtitle,
  enabled,
  unknown = false,
  disabled = false,
  statusText,
  onToggle,
}: {
  icon: ReactNode;
  title: string;
  subtitle: string;
  enabled: boolean;
  // The real state is not known yet: the knob sits in the middle instead
  // of showing OFF, and statusText says why.
  unknown?: boolean;
  disabled?: boolean;
  statusText?: string;
  onToggle: () => void;
}) {
  const titleId = useId();
  const subtitleId = useId();
  const statusId = useId();

  return (
    <div className="mt-4 flex items-center justify-between gap-3 rounded-2xl bg-[#091323] p-3">
      <div className="flex items-center gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#00d9b5]/10 text-[#00d9b5]">
          {icon}
        </span>
        <div>
          <p id={titleId} className="text-sm font-semibold">
            {title}
          </p>
          <p id={subtitleId} className="mt-0.5 text-[10px] leading-4 text-[#8294af]">
            {subtitle}
          </p>
          {statusText && (
            <span
              id={statusId}
              className="mt-1.5 inline-block rounded-full border border-[#ffad32]/30 bg-[#ffad32]/10 px-2 py-0.5 text-[9px] font-bold text-[#ffad32]"
            >
              {statusText}
            </span>
          )}
        </div>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={enabled}
        aria-labelledby={titleId}
        aria-describedby={statusText ? `${subtitleId} ${statusId}` : subtitleId}
        disabled={disabled}
        onClick={onToggle}
        className={`relative h-7 w-12 shrink-0 rounded-full disabled:cursor-not-allowed disabled:opacity-50 ${
          enabled ? "bg-[#00d9b5]" : "bg-[#263650]"
        }`}
      >
        <span
          className={`absolute top-1 h-5 w-5 rounded-full bg-white transition-all ${
            unknown ? "left-3.5" : enabled ? "left-6" : "left-1"
          }`}
        />
      </button>
    </div>
  );
}

function RangeSetting({
  title,
  value,
  min,
  max,
  step,
  numberValue,
  disabled = false,
  onChange,
}: {
  title: string;
  value: string;
  min: number;
  max: number;
  step: number;
  numberValue: number;
  disabled?: boolean;
  onChange: (value: number) => void;
}) {
  return (
    <label
      className={`mt-3 block rounded-2xl bg-[#091323] p-3 ${
        disabled ? "opacity-60" : ""
      }`}
    >
      <div className="flex items-center justify-between">
        <span className="text-sm font-semibold">{title}</span>
        <span className="text-sm font-bold text-[#4f8cff]">{value}</span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={numberValue}
        disabled={disabled}
        onChange={(event) => onChange(Number(event.target.value))}
        className="mt-4 w-full accent-[#4f8cff] disabled:cursor-not-allowed"
      />
    </label>
  );
}

function AccountButton({
  icon,
  label,
  onClick,
  danger = false,
  disabled = false,
}: {
  icon: ReactNode;
  label: string;
  onClick: () => void;
  danger?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-busy={disabled || undefined}
      className={`flex w-full items-center justify-between border-b border-[#1d2c45] p-4 last:border-b-0 disabled:cursor-wait disabled:opacity-60 ${
        danger ? "text-[#ff5263]" : ""
      }`}
    >
      <div className="flex items-center gap-3">
        {icon}
        <span className="text-sm font-semibold">{label}</span>
      </div>
      <ChevronRight size={17} className="rtl:rotate-180" />
    </button>
  );
}

function ConfirmActions({
  cancelLabel,
  onCancel,
  confirmLabel,
  confirmTone,
  confirmDisabled,
  onConfirm,
}: {
  cancelLabel: string;
  onCancel: () => void;
  confirmLabel: string;
  confirmTone: "primary" | "warning" | "danger";
  confirmDisabled: boolean;
  onConfirm: () => void;
}) {
  const toneClass = {
    primary: "bg-[#00d9b5] text-[#04120f]",
    warning: "border border-[#ffad32]/40 bg-[#ffad32]/15 text-[#ffad32]",
    danger: "border border-[#ff5263]/40 bg-[#ff5263]/15 text-[#ff5263]",
  }[confirmTone];

  return (
    <div className="grid grid-cols-2 gap-2">
      <button
        type="button"
        onClick={onCancel}
        className="flex h-11 items-center justify-center rounded-xl border border-[#1d2c45] bg-[#091323] text-sm font-semibold text-[#c5d0e0]"
      >
        {cancelLabel}
      </button>
      <button
        type="button"
        disabled={confirmDisabled}
        onClick={onConfirm}
        className={`flex h-11 items-center justify-center rounded-xl text-sm font-bold disabled:cursor-not-allowed disabled:opacity-50 ${toneClass}`}
      >
        {confirmLabel}
      </button>
    </div>
  );
}

function Modal({
  title,
  subtitle,
  onClose,
  errorMessage,
  actions,
  children,
}: {
  title: string;
  subtitle: string;
  onClose: () => void;
  errorMessage?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const { t } = useLocalization();
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    }

    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  useEffect(() => {
    const previouslyFocused =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    panelRef.current?.focus();
    return () => previouslyFocused?.focus();
  }, []);

  return (
    <div className="fixed inset-0 z-[80] flex items-end justify-center bg-black/70 backdrop-blur-sm sm:items-center sm:p-4">
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="max-h-[92vh] w-full max-w-[500px] overflow-y-auto rounded-t-[28px] border border-[#1d2c45] bg-[#0c1628] p-5 text-white outline-none sm:rounded-[28px]"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id={titleId} className="break-words text-xl font-bold">
              {title}
            </h2>
            <p className="mt-1 text-xs leading-5 text-[#8294af]">{subtitle}</p>
          </div>
          <button
            type="button"
            aria-label={t("settingsPage.closeDialog")}
            onClick={onClose}
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#091323] text-[#8294af]"
          >
            <X size={18} />
          </button>
        </div>
        <div className="mt-5">{children}</div>
        {errorMessage && (
          <div
            role="alert"
            className="mt-4 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs leading-5 text-[#ff9aa5]"
          >
            {errorMessage}
          </div>
        )}
        {actions && <div className="mt-4">{actions}</div>}
      </div>
    </div>
  );
}

function TextField({
  label,
  value,
  onChange,
  placeholder,
  icon,
  inputMode,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  icon?: ReactNode;
  inputMode?: "text" | "numeric";
}) {
  return (
    <label className="block">
      <span className="text-xs font-semibold">{label}</span>
      <div className="relative mt-2">
        {icon && (
          <span className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]">
            {icon}
          </span>
        )}
        <input
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder={placeholder}
          inputMode={inputMode}
          required
          className={`h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pr-4 text-sm text-white outline-none placeholder:text-[#55657d] focus:border-[#00d9b5]/60 ${
            icon ? "pl-11" : "pl-4"
          }`}
        />
      </div>
    </label>
  );
}

function PasswordInput({
  label,
  value,
  onChange,
  visible,
  onToggle,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  visible: boolean;
  onToggle: () => void;
}) {
  const { t } = useLocalization();

  return (
    <label className="block">
      <span className="text-xs font-semibold">{label}</span>
      <div className="relative mt-2">
        <KeyRound
          size={17}
          className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
        />
        <input
          type={visible ? "text" : "password"}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          autoComplete="off"
          required
          className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-12 text-sm text-white outline-none focus:border-[#00d9b5]/60"
        />
        <button
          type="button"
          aria-label={
            visible
              ? t("settingsPage.hidePassword")
              : t("settingsPage.showPassword")
          }
          onClick={onToggle}
          className="absolute right-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
        >
          {visible ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
    </label>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl bg-[#091323] p-3">
      <p className="text-[9px] uppercase text-[#8294af]">{label}</p>
      <p className="mt-1 break-words text-xs font-semibold">{value}</p>
    </div>
  );
}
