"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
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
  Save,
  Server,
  ShieldCheck,
  SlidersHorizontal,
  Square,
  Trash2,
  Unplug,
  UserRound,
  WalletCards,
  X,
} from "lucide-react";
import { navigateTo, replaceWith } from "@/lib/hard-navigation";

import { useAuth } from "@/lib/auth-context";
import { useLocalization } from "@/components/providers/localization-provider";
import {
  ForexApiError,
  apiRequest,
  getPlanLabel,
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

const defaultSettings: StoredSettings = {
  aiTradingEnabled: false,
  riskPerTrade: 0.25,
  dailyLossLimit: 2,
  maximumOpenTrades: 1,
};

const MAXIMUM_OPEN_TRADES_PER_ACCOUNT = 10;

export default function SettingsPageClient() {
  const { user, signOut } = useAuth();
  const { t } = useLocalization();

  const [settings, setSettings] = useState(defaultSettings);
  const [accountsData, setAccountsData] = useState<MT5AccountListResponse>({
    accounts: [],
    used: 0,
    limit: 0,
  });
  const [selectedAccount, setSelectedAccount] = useState<MT5Account | null>(null);
  const [showAddModal, setShowAddModal] = useState(false);
  const [showDetailsModal, setShowDetailsModal] = useState(false);
  const [showReconnectModal, setShowReconnectModal] = useState(false);

  const [accountName, setAccountName] = useState("");
  const [brokerName, setBrokerName] = useState("");
  const [serverName, setServerName] = useState("");
  const [accountNumber, setAccountNumber] = useState("");
  const [accountPassword, setAccountPassword] = useState("");
  const [tradingMode, setTradingMode] = useState<TradingMode>("DEMO");
  const [reconnectPassword, setReconnectPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showReconnectPassword, setShowReconnectPassword] = useState(false);

  const [message, setMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [isLoading, setIsLoading] = useState(true);

  const [runnerStatuses, setRunnerStatuses] = useState<
    Record<string, RunnerStatus>
  >({});
  const [workingRunnerAccountIds, setWorkingRunnerAccountIds] = useState<
    Set<string>
  >(new Set());
  const [isWorking, setIsWorking] = useState(false);

  const settingsKey = user ? `forex-ai-trading-settings:${user.id}` : "";
  const connectedCount = useMemo(
    () =>
      accountsData.accounts.filter(
        (account) => account.connection_status === "CONNECTED",
      ).length,
    [accountsData],
  );

  const syncLegacyConnectionIndicator = useCallback((accounts: MT5Account[]) => {
    const connected = accounts.some(
      (account) => account.connection_status === "CONNECTED",
    );

    if (connected) {
      window.localStorage.setItem("forex-ai-connected", "true");
    } else {
      window.localStorage.removeItem("forex-ai-connected");
    }

    window.dispatchEvent(new Event("forex-ai-connection-change"));
  }, []);

  const loadAccounts = useCallback(async () => {
    try {
      const response = await apiRequest<MT5AccountListResponse>("/mt5-accounts");
      setAccountsData(response);
      syncLegacyConnectionIndicator(response.accounts);

      // maximumOpenTrades is safety-critical.
      // PostgreSQL is the source of truth.
      if (response.accounts.length > 0) {
        const backendAccount = response.accounts[0];

        setSettings((current) => ({
          ...current,
          maximumOpenTrades: Math.min(
            backendAccount.maximum_open_trades,
            MAXIMUM_OPEN_TRADES_PER_ACCOUNT,
          ),
          riskPerTrade: backendAccount.risk_per_trade_percent,
          dailyLossLimit: backendAccount.maximum_daily_loss_percent,
          aiTradingEnabled: backendAccount.ai_trading_enabled,
        }));
      }
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Could not load MT5 accounts.",
      );
    } finally {
      setIsLoading(false);
    }
  }, [syncLegacyConnectionIndicator]);

  useEffect(() => {
    if (!user) return;

    const stored = window.localStorage.getItem(
      `forex-ai-trading-settings:${user.id}`,
    );

    if (stored) {
      try {
        const parsed = {
          ...defaultSettings,
          ...(JSON.parse(stored) as Partial<StoredSettings>),
        };
        setSettings({
          ...parsed,
          maximumOpenTrades: Math.min(
            Math.max(1, Math.trunc(parsed.maximumOpenTrades)),
            MAXIMUM_OPEN_TRADES_PER_ACCOUNT,
          ),
        });
      } catch {
        window.localStorage.removeItem(`forex-ai-trading-settings:${user.id}`);
      }
    }

    void loadAccounts();
  }, [loadAccounts, user]);

  const loadRunnerStatus = useCallback(async () => {
    try {
      const statuses = await apiRequest<RunnerStatus[]>(
        "/runner/status/all",
      );
      const byAccountId: Record<string, RunnerStatus> = {};
      for (const status of statuses) {
        if (status.account_id) byAccountId[status.account_id] = status;
      }
      setRunnerStatuses(byAccountId);
    } catch {
      // Silent: the cloud-deployed backend has no local runner to report
      // on, and a transient poll failure shouldn't flash an error banner.
    }
  }, []);

  useEffect(() => {
    if (!user) return;

    void loadRunnerStatus();
    const interval = window.setInterval(() => void loadRunnerStatus(), 5000);
    return () => window.clearInterval(interval);
  }, [loadRunnerStatus, user]);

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
      showSuccess("Runner started");
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError || error instanceof Error
          ? error.message
          : "Could not start the runner.",
      );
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
      showSuccess("Runner stopped");
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError || error instanceof Error
          ? error.message
          : "Could not stop the runner.",
      );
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
    setSettings((current) => ({ ...current, [key]: value }));
  }

  async function setAutomatedTrading(enabled: boolean) {
    if (isWorking) return;

    const previous = settings.aiTradingEnabled;
    setSettings((current) => ({ ...current, aiTradingEnabled: enabled }));
    setIsWorking(true);
    setErrorMessage("");

    try {
      const latestAccounts = await apiRequest<MT5AccountListResponse>(
        "/mt5-accounts",
      );

      if (latestAccounts.accounts.length === 0) {
        throw new Error("Connect an MT5 Demo account before starting the AI.");
      }

      await Promise.all(
        latestAccounts.accounts.map((account) =>
          apiRequest<MT5Account>(`/mt5-accounts/${account.id}`, {
            method: "PATCH",
            body: JSON.stringify({ ai_trading_enabled: enabled }),
          }),
        ),
      );

      if (settingsKey) {
        window.localStorage.setItem(
          settingsKey,
          JSON.stringify({ ...settings, aiTradingEnabled: enabled }),
        );
      }
      await loadAccounts();
      showSuccess(enabled ? "AI trading started" : "AI trading paused");
    } catch (error) {
      setSettings((current) => ({
        ...current,
        aiTradingEnabled: previous,
      }));
      setErrorMessage(
        error instanceof ForexApiError || error instanceof Error
          ? error.message
          : "Could not change AI trading status.",
      );
    } finally {
      setIsWorking(false);
    }
  }

  function showSuccess(text: string) {
    setMessage(text);
    window.setTimeout(() => setMessage(""), 2500);
  }

  async function saveSettings() {
    if (!settingsKey) return;

    const maximumOpenTrades = Math.trunc(
      settings.maximumOpenTrades,
    );

    if (
      maximumOpenTrades < 1 ||
      maximumOpenTrades > MAXIMUM_OPEN_TRADES_PER_ACCOUNT
    ) {
      setErrorMessage(
        `Maximum simultaneous open trades must be between 1 and ${MAXIMUM_OPEN_TRADES_PER_ACCOUNT}.`,
      );
      return;
    }

    setIsWorking(true);
    setErrorMessage("");

    try {
      // Current Settings UX is global, therefore
      // apply the same trader limit to every saved
      // MT5 account. Each account still stores its
      // own durable value in PostgreSQL.
      // Always fetch the latest account list before saving.
      // Do not rely on possibly stale React account state.
      const latestAccounts =
        await apiRequest<MT5AccountListResponse>(
          "/mt5-accounts",
        );

      await Promise.all(
        latestAccounts.accounts.map((account) =>
          apiRequest<MT5Account>(
            `/mt5-accounts/${account.id}`,
            {
              method: "PATCH",
              body: JSON.stringify({
                maximum_open_trades:
                  maximumOpenTrades,
                risk_per_trade_percent:
                  settings.riskPerTrade,
                maximum_daily_loss_percent:
                  settings.dailyLossLimit,
                ai_trading_enabled:
                  settings.aiTradingEnabled,
              }),
            },
          ),
        ),
      );

      window.localStorage.setItem(
        settingsKey,
        JSON.stringify({
          ...settings,
          maximumOpenTrades,
        }),
      );

      await loadAccounts();

      showSuccess(
        t("settings.savedSuccessfully"),
      );
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Could not save trading settings.",
      );
    } finally {
      setIsWorking(false);
    }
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

  async function handleAddAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage("");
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
          maximum_open_trades:
            settings.maximumOpenTrades,
          risk_per_trade_percent:
            settings.riskPerTrade,
          maximum_daily_loss_percent:
            settings.dailyLossLimit,
          ai_trading_enabled:
            settings.aiTradingEnabled,
          trading_password: accountPassword,
        }),
      });

      resetAddForm();
      setShowAddModal(false);
      await loadAccounts();
      showSuccess("MT5 account added successfully");
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Could not add the MT5 account.",
      );
    } finally {
      setAccountPassword("");
      setIsWorking(false);
    }
  }

  async function disconnectAccount(account: MT5Account) {
    setIsWorking(true);
    setErrorMessage("");
    try {
      await apiRequest<MT5Account>(
        `/mt5-accounts/${account.id}/disconnect`,
        { method: "POST", body: JSON.stringify({}) },
      );
      await loadAccounts();
      setSelectedAccount({ ...account, connection_status: "DISCONNECTED" });
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Could not disconnect the account.",
      );
    } finally {
      setIsWorking(false);
    }
  }

  async function handleReconnect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedAccount) return;

    setIsWorking(true);
    setErrorMessage("");
    try {
      const updated = await apiRequest<MT5Account>(
        `/mt5-accounts/${selectedAccount.id}/connect`,
        {
          method: "POST",
          body: JSON.stringify({ trading_password: reconnectPassword }),
        },
      );
      setSelectedAccount(updated);
      setReconnectPassword("");
      setShowReconnectModal(false);
      setShowDetailsModal(true);
      await loadAccounts();
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Could not reconnect the account.",
      );
    } finally {
      setReconnectPassword("");
      setIsWorking(false);
    }
  }

  async function removeAccount(account: MT5Account) {
    if (!window.confirm(`Remove ${account.account_name} from ForexAI?`)) return;

    setIsWorking(true);
    setErrorMessage("");
    try {
      await apiRequest<MessageResponse>(`/mt5-accounts/${account.id}`, {
        method: "DELETE",
      });
      setSelectedAccount(null);
      setShowDetailsModal(false);
      await loadAccounts();
      showSuccess("MT5 account removed");
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Could not remove the account.",
      );
    } finally {
      setIsWorking(false);
    }
  }

  if (!user) return null;

  const canAddAccount = accountsData.used < user.account_limit;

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
          <div className="rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs leading-5 text-[#ff9aa5]">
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
                {t("settings.subscriptionAccess")}
              </p>
              <p className="mt-1 text-sm font-semibold">{t(`settings.plan.${user.plan.toLowerCase()}`)}</p>
            </div>
            <span className="rounded-full bg-[#00d9b5]/10 px-2.5 py-1 text-[9px] font-bold text-[#00d9b5]">
              {user.account_limit} {t(user.account_limit === 1 ? "settings.account" : "settings.accounts")}
            </span>
          </div>

          {isLoading ? (
            <div className="mt-4 h-32 animate-pulse rounded-2xl bg-[#091323]" />
          ) : accountsData.accounts.length > 0 ? (
            <div className="mt-4 space-y-3">
              {accountsData.accounts.map((account) => (
                <button
                  key={account.id}
                  type="button"
                  onClick={() => {
                    setSelectedAccount(account);
                    setShowDetailsModal(true);
                  }}
                  className="flex w-full items-center gap-3 rounded-2xl border border-[#1d2c45] bg-[#091323] p-3 text-left transition hover:border-[#00d9b5]/40"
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
                        {account.connection_status}
                      </span>
                    </div>
                    <p className="mt-1 truncate text-[10px] text-[#8294af]">
                      {account.broker_name} · {account.server_name}
                    </p>
                    <p className="mt-1 text-[10px] text-[#8294af]">
                      {account.masked_account_number} · {account.trading_mode}
                    </p>
                  </div>
                  <ChevronRight size={17} className="shrink-0 text-[#8294af]" />
                </button>
              ))}
            </div>
          ) : (
            <div className="mt-4 rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] px-4 py-8 text-center">
              <Unplug size={26} className="mx-auto text-[#55657d]" />
              <p className="mt-3 text-sm font-semibold">{t("settings.noAccounts")}</p>
              <p className="mt-1 text-xs text-[#8294af]">
                {t("settings.addFirstAccount")}
              </p>
            </div>
          )}

          <button
            type="button"
            disabled={!canAddAccount}
            onClick={() => setShowAddModal(true)}
            className="mt-4 flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-not-allowed disabled:bg-[#263650] disabled:text-[#8294af]"
          >
            <Plus size={17} /> {t("settings.addMt5")}
          </button>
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
            enabled={settings.aiTradingEnabled}
            onToggle={() =>
              void setAutomatedTrading(!settings.aiTradingEnabled)
            }
          />
          <button
            type="button"
            onClick={() => void setAutomatedTrading(false)}
            disabled={!settings.aiTradingEnabled || isWorking}
            className="mt-3 flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#ffad32]/30 bg-[#ffad32]/10 text-sm font-semibold text-[#ffad32] disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Pause size={17} />
            {settings.aiTradingEnabled ? t("settings.pauseAi") : t("settings.aiPaused")}
          </button>

          <div className="mt-4 border-t border-[#1d2c45] pt-4">
            <span className="text-xs font-semibold text-[#8294af]">
              Runner process
            </span>
            <p className="mt-1 text-[10px] leading-4 text-[#8294af]">
              Starts or stops the actual AI trading process for an
              account on this machine. Only works when this backend is
              running locally with MT5 installed, not on the cloud
              deployment. Each account below runs (or doesn&apos;t) fully
              independently of the others.
            </p>

            {accountsData.accounts.length === 0 ? (
              <p className="mt-3 text-[10px] text-[#8294af]">
                Connect an MT5 account before starting a runner.
              </p>
            ) : (
              <div className="mt-3 space-y-3">
                {accountsData.accounts.map((account) => {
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
                            ? `RUNNING (PID ${status.pid})`
                            : "STOPPED"}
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
                          {isWorkingThisAccount ? "Stopping..." : "Stop Runner"}
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => void startRunner(account.id)}
                          disabled={isWorkingThisAccount}
                          className="mt-2 flex h-10 w-full items-center justify-center gap-2 rounded-xl border border-[#00d9b5]/30 bg-[#00d9b5]/10 text-sm font-semibold text-[#00d9b5] disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <Play size={16} />
                          {isWorkingThisAccount ? "Starting..." : "Run Runner"}
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </section>

        <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
          <div className="flex items-center gap-2">
            <ShieldCheck size={19} className="text-[#4f8cff]" />
            <h2 className="text-base font-bold">{t("settings.riskManagement")}</h2>
          </div>
          <RangeSetting
            title={t("settings.riskPerTrade")}
            value={`${settings.riskPerTrade.toFixed(2)}%`}
            min={0.25}
            max={1}
            step={0.25}
            numberValue={settings.riskPerTrade}
            onChange={(value) => updateSetting("riskPerTrade", value)}
          />
          <RangeSetting
            title={t("settings.dailyLossLimit")}
            value={`${settings.dailyLossLimit.toFixed(1)}%`}
            min={1}
            max={10}
            step={0.5}
            numberValue={settings.dailyLossLimit}
            onChange={(value) => updateSetting("dailyLossLimit", value)}
          />
          <RangeSetting
            title={t("settings.maxOpenTrades")}
            value={String(settings.maximumOpenTrades)}
            min={1}
            max={10}
            step={1}
            numberValue={settings.maximumOpenTrades}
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
            {t("settings.riskLimitsEnforced")}
          </p>
          <p className="mt-1 text-[10px] leading-5 text-[#ffad32]">
            {t("settings.goldMinimumRule")}
          </p>
        </section>

        <section className="rounded-[22px] border border-[#1d2c45] bg-[#0c1628] p-4">
          <div className="flex items-center gap-2">
            <WalletCards size={19} className="text-[#00d9b5]" />
            <h2 className="text-base font-bold">{t("settings.subscription")}</h2>
          </div>
          <div className="mt-4 rounded-2xl border border-[#00d9b5]/20 bg-[#00d9b5]/5 p-4">
            <div className="flex items-start justify-between">
              <div>
                <p className="text-xs text-[#8294af]">{t("settings.currentPlan")}</p>
                <p className="mt-1 text-lg font-bold">{t(`settings.plan.${user.plan.toLowerCase()}`)}</p>
              </div>
              <span className="rounded-full bg-[#00d9b5]/10 px-3 py-1 text-[10px] font-bold text-[#00d9b5]">
                {t(`settings.status.${user.status.toLowerCase()}`)}
              </span>
            </div>
            <button
              type="button"
              onClick={() => navigateTo("/profile/subscription")}
              className="mt-4 flex h-10 w-full items-center justify-center gap-1 border-t border-[#1d2c45] pt-4 text-xs font-semibold text-[#4f8cff]"
            >
              {t("settings.viewSubscription")} <ChevronRight size={14} />
            </button>
          </div>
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
            label={t("settings.signOut")}
            danger
            onClick={async () => {
              await signOut();
              replaceWith("/login");
            }}
          />
        </section>

        <button
          type="button"
          onClick={saveSettings}
          disabled={isWorking}
          className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-wait disabled:opacity-60"
        >
          {message ? (
            <>
              <Check size={18} /> {message}
            </>
          ) : (
            <>
              <Save size={18} /> {t("settings.saveSettings")}
            </>
          )}
        </button>
      </section>

      {showAddModal && (
        <Modal
          title="Add MT5 Account"
          subtitle={`Your ${getPlanLabel(user.plan)} plan allows up to ${user.account_limit} accounts.`}
          onClose={() => {
            setShowAddModal(false);
            resetAddForm();
          }}
        >
          <form onSubmit={handleAddAccount} className="space-y-4">
            <div>
              <span className="text-xs font-semibold">Account type</span>
              <div className="mt-2 grid grid-cols-2 gap-2">
                {(["DEMO", "LIVE"] as TradingMode[]).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => setTradingMode(mode)}
                    className={`h-11 rounded-xl border text-sm font-semibold ${
                      tradingMode === mode
                        ? "border-[#00d9b5] bg-[#00d9b5]/10 text-[#00d9b5]"
                        : "border-[#1d2c45] bg-[#091323] text-[#8294af]"
                    }`}
                  >
                    {mode}
                  </button>
                ))}
              </div>
            </div>

            <TextField
              label="Account name"
              value={accountName}
              onChange={setAccountName}
              placeholder="Main Gold Account"
            />
            <TextField
              label="Broker name"
              value={brokerName}
              onChange={setBrokerName}
              placeholder="IC Markets"
            />
            <TextField
              label="MT5 server"
              value={serverName}
              onChange={setServerName}
              placeholder="Broker-Demo"
              icon={<Server size={17} />}
            />
            <TextField
              label="MT5 account number"
              value={accountNumber}
              onChange={(value) => setAccountNumber(value.replace(/\D/g, ""))}
              placeholder="Enter login number"
              inputMode="numeric"
              icon={<UserRound size={17} />}
            />
            <PasswordInput
              label="Trading password"
              value={accountPassword}
              onChange={setAccountPassword}
              visible={showPassword}
              onToggle={() => setShowPassword((current) => !current)}
            />

            <button
              type="submit"
              disabled={isWorking}
              className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-wait disabled:opacity-70"
            >
              {isWorking ? "Connecting..." : "Connect and Save Account"}
            </button>
          </form>
        </Modal>
      )}

      {showDetailsModal && selectedAccount && (
        <Modal
          title={selectedAccount.account_name}
          subtitle={`${selectedAccount.broker_name} · ${selectedAccount.server_name}`}
          onClose={() => setShowDetailsModal(false)}
        >
          <div className="grid grid-cols-2 gap-3">
            <Detail label="Account" value={selectedAccount.masked_account_number} />
            <Detail label="Mode" value={selectedAccount.trading_mode} />
            <Detail label="Status" value={selectedAccount.connection_status} />
            <Detail
              label="Last connected"
              value={
                selectedAccount.last_connected_at
                  ? new Date(selectedAccount.last_connected_at).toLocaleString()
                  : "Never"
              }
            />
            <Detail
              label="Balance"
              value={
                selectedAccount.balance == null
                  ? "Unavailable"
                  : `${selectedAccount.balance.toFixed(2)} ${selectedAccount.currency ?? ""}`.trim()
              }
            />
            <Detail
              label="Equity"
              value={
                selectedAccount.equity == null
                  ? "Unavailable"
                  : `${selectedAccount.equity.toFixed(2)} ${selectedAccount.currency ?? ""}`.trim()
              }
            />
            <Detail
              label="Simultaneous AI trades"
              value={`${selectedAccount.maximum_open_trades} / ${MAXIMUM_OPEN_TRADES_PER_ACCOUNT}`}
            />
            <Detail
              label="Gold access"
              value={
                selectedAccount.currency !== "USD"
                  ? "USD verification required"
                  : selectedAccount.balance != null &&
                      selectedAccount.equity != null &&
                      selectedAccount.balance >= 200 &&
                      selectedAccount.equity >= 200
                    ? "Eligible"
                    : "Blocked below $200"
              }
            />
          </div>

          <div className="mt-4 space-y-2">
            {selectedAccount.connection_status === "CONNECTED" ? (
              <button
                type="button"
                disabled={isWorking}
                onClick={() => void disconnectAccount(selectedAccount)}
                className="flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#ffad32]/30 bg-[#ffad32]/10 text-sm font-semibold text-[#ffad32]"
              >
                <Unplug size={17} /> Disconnect Account
              </button>
            ) : (
              <button
                type="button"
                onClick={() => {
                  setShowDetailsModal(false);
                  setShowReconnectModal(true);
                }}
                className="flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f]"
              >
                <Link2 size={17} /> Reconnect Account
              </button>
            )}
            <button
              type="button"
              disabled={isWorking}
              onClick={() => void removeAccount(selectedAccount)}
              className="flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#ff5263]/30 bg-[#ff5263]/10 text-sm font-semibold text-[#ff5263]"
            >
              <Trash2 size={17} /> Remove Account
            </button>
          </div>
        </Modal>
      )}

      {showReconnectModal && selectedAccount && (
        <Modal
          title="Reconnect MT5 Account"
          subtitle="Enter the trading password. It will not be stored."
          onClose={() => {
            setReconnectPassword("");
            setShowReconnectModal(false);
          }}
        >
          <form onSubmit={handleReconnect} className="space-y-4">
            <Detail label="Account" value={selectedAccount.masked_account_number} />
            <PasswordInput
              label="Trading password"
              value={reconnectPassword}
              onChange={setReconnectPassword}
              visible={showReconnectPassword}
              onToggle={() => setShowReconnectPassword((current) => !current)}
            />
            <button
              type="submit"
              disabled={isWorking}
              className="flex h-12 w-full items-center justify-center rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] disabled:cursor-wait disabled:opacity-70"
            >
              {isWorking ? "Reconnecting..." : "Reconnect Account"}
            </button>
          </form>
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
  onToggle,
}: {
  icon: ReactNode;
  title: string;
  subtitle: string;
  enabled: boolean;
  onToggle: () => void;
}) {
  return (
    <div className="mt-4 flex items-center justify-between gap-3 rounded-2xl bg-[#091323] p-3">
      <div className="flex items-center gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#00d9b5]/10 text-[#00d9b5]">
          {icon}
        </span>
        <div>
          <p className="text-sm font-semibold">{title}</p>
          <p className="mt-0.5 text-[10px] leading-4 text-[#8294af]">{subtitle}</p>
        </div>
      </div>
      <button
        type="button"
        aria-pressed={enabled}
        onClick={onToggle}
        className={`relative h-7 w-12 shrink-0 rounded-full ${
          enabled ? "bg-[#00d9b5]" : "bg-[#263650]"
        }`}
      >
        <span
          className={`absolute top-1 h-5 w-5 rounded-full bg-white transition-all ${
            enabled ? "left-6" : "left-1"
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
  onChange,
}: {
  title: string;
  value: string;
  min: number;
  max: number;
  step: number;
  numberValue: number;
  onChange: (value: number) => void;
}) {
  return (
    <label className="mt-3 block rounded-2xl bg-[#091323] p-3">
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
        onChange={(event) => onChange(Number(event.target.value))}
        className="mt-4 w-full accent-[#4f8cff]"
      />
    </label>
  );
}

function AccountButton({
  icon,
  label,
  onClick,
  danger = false,
}: {
  icon: ReactNode;
  label: string;
  onClick: () => void;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex w-full items-center justify-between border-b border-[#1d2c45] p-4 last:border-b-0 ${
        danger ? "text-[#ff5263]" : ""
      }`}
    >
      <div className="flex items-center gap-3">
        {icon}
        <span className="text-sm font-semibold">{label}</span>
      </div>
      <ChevronRight size={17} />
    </button>
  );
}

function Modal({
  title,
  subtitle,
  onClose,
  children,
}: {
  title: string;
  subtitle: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <div className="fixed inset-0 z-[80] flex items-end justify-center bg-black/70 backdrop-blur-sm sm:items-center sm:p-4">
      <div className="max-h-[92vh] w-full max-w-[500px] overflow-y-auto rounded-t-[28px] border border-[#1d2c45] bg-[#0c1628] p-5 text-white sm:rounded-[28px]">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-xl font-bold">{title}</h2>
            <p className="mt-1 text-xs leading-5 text-[#8294af]">{subtitle}</p>
          </div>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#091323] text-[#8294af]"
          >
            <X size={18} />
          </button>
        </div>
        <div className="mt-5">{children}</div>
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
          aria-label={visible ? "Hide password" : "Show password"}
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
