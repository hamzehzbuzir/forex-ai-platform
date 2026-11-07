"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { useLocalization } from "@/components/providers/localization-provider";
import { useAuth } from "@/lib/auth-context";
import {
  apiErrorText,
  apiRequest,
  safeGet,
  safeRemove,
  safeSet,
  type MT5Account,
  type MT5AccountListResponse,
} from "@/lib/forex-api";
import { subscribeToRealtime } from "@/lib/realtime";

// The runner touches the account row on every sync, so 'accounts' events can
// arrive in bursts. One reload per window is enough.
const REALTIME_REFRESH_INTERVAL_MS = 5_000;

type SelectedAccountContextValue = {
  accounts: MT5Account[];
  selectedAccount: MT5Account | null;
  selectedAccountId: string | null;

  used: number;
  limit: number;

  isLoading: boolean;
  errorMessage: string;

  selectAccount: (accountId: string) => void;
  /** silent: reload without the loading state (after a change elsewhere). */
  refreshAccounts: (silent?: boolean) => Promise<void>;
};

const SelectedAccountContext =
  createContext<SelectedAccountContextValue | null>(null);

function storageKey(userId: string) {
  return `forex-ai-selected-mt5-account:${userId}`;
}

export function SelectedAccountProvider({
  children,
}: {
  children: ReactNode;
}) {
  const { user, isAuthenticated } = useAuth();
  const { t } = useLocalization();
  // Keyed on the id, not the user object, so a token refresh or a profile
  // save does not trigger a full reload of the accounts.
  const userId = user?.id ?? null;

  const [accounts, setAccounts] = useState<MT5Account[]>([]);
  const [selectedAccountId, setSelectedAccountId] =
    useState<string | null>(null);

  const [used, setUsed] = useState(0);
  const [limit, setLimit] = useState(0);

  const [isLoading, setIsLoading] = useState(false);
  // The failed load's error, translated at render time so a language switch
  // also changes the message and the loader does not depend on t.
  const [loadError, setLoadError] = useState<{ error: unknown } | null>(
    null,
  );

  // Only the latest request may write state, so a slow response never
  // overwrites a newer one (or lands after a sign-out).
  const requestIdRef = useRef(0);
  // Which user the accounts in state belong to.
  const accountsOwnerRef = useRef<string | null>(null);

  const selectAccount = useCallback(
    (accountId: string) => {
      if (!userId) return;

      const exists = accounts.some(
        (account) => account.id === accountId,
      );

      if (!exists) return;

      setSelectedAccountId(accountId);

      safeSet(storageKey(userId), accountId);
    },
    [accounts, userId],
  );

  const refreshAccounts = useCallback(async (silent = false) => {
    const requestId = ++requestIdRef.current;

    if (!userId || !isAuthenticated) {
      accountsOwnerRef.current = null;
      setAccounts([]);
      setSelectedAccountId(null);
      setUsed(0);
      setLimit(0);
      setLoadError(null);
      setIsLoading(false);
      return;
    }

    if (accountsOwnerRef.current !== userId) {
      // A different user signed in: never show the previous user's
      // accounts, not even while this load runs or after it fails.
      accountsOwnerRef.current = userId;
      setAccounts([]);
      setSelectedAccountId(null);
      setUsed(0);
      setLimit(0);
    }

    if (!silent) {
      setIsLoading(true);
      setLoadError(null);
    }

    try {
      const data =
        await apiRequest<MT5AccountListResponse>(
          "/mt5-accounts",
        );

      if (requestId !== requestIdRef.current) return;

      setLoadError(null);
      setAccounts(data.accounts);
      setUsed(data.used);
      setLimit(data.limit);

      const savedId = safeGet(storageKey(userId));

      const savedStillExists =
        savedId &&
        data.accounts.some(
          (account) => account.id === savedId,
        );

      let nextId: string | null = null;

      if (savedStillExists) {
        nextId = savedId;
      } else {
        const firstConnected = data.accounts.find(
          (account) =>
            account.connection_status === "CONNECTED",
        );

        nextId =
          firstConnected?.id ??
          data.accounts[0]?.id ??
          null;
      }

      setSelectedAccountId(nextId);

      if (nextId) {
        safeSet(storageKey(userId), nextId);
      } else {
        safeRemove(storageKey(userId));
      }
    } catch (error) {
      if (requestId !== requestIdRef.current) return;

      // The accounts already on screen stay; the error is reported next to
      // them instead of replacing them with an empty list.
      setLoadError({ error });
    } finally {
      // The latest request always ends the loading state, even when a silent
      // refresh replaced a visible one that was still running.
      if (requestId === requestIdRef.current) {
        setIsLoading(false);
      }
    }
  }, [isAuthenticated, userId]);

  useEffect(() => {
    void refreshAccounts();

    let lastRealtimeRefresh = Date.now();
    let trailingTimer: number | undefined;

    const runRealtimeRefresh = () => {
      trailingTimer = undefined;
      lastRealtimeRefresh = Date.now();
      void refreshAccounts(true);
    };

    const unsubscribe = subscribeToRealtime(["accounts"], () => {
      // A reload is already queued and will pick this change up too.
      if (trailingTimer !== undefined) return;

      const wait =
        REALTIME_REFRESH_INTERVAL_MS - (Date.now() - lastRealtimeRefresh);

      if (wait <= 0) {
        runRealtimeRefresh();
      } else {
        trailingTimer = window.setTimeout(runRealtimeRefresh, wait);
      }
    });

    return () => {
      unsubscribe();
      if (trailingTimer !== undefined) {
        window.clearTimeout(trailingTimer);
      }
    };
  }, [refreshAccounts]);

  useEffect(() => {
    if (!userId) return;

    const handleStorage = (event: StorageEvent) => {
      if (event.key !== storageKey(userId)) {
        return;
      }

      const nextId = event.newValue;

      if (
        nextId &&
        accounts.some(
          (account) => account.id === nextId,
        )
      ) {
        setSelectedAccountId(nextId);
      }
    };

    window.addEventListener(
      "storage",
      handleStorage,
    );

    return () => {
      window.removeEventListener(
        "storage",
        handleStorage,
      );
    };
  }, [accounts, userId]);

  const errorMessage = loadError
    ? apiErrorText(loadError.error, t, t("settingsPage.error.loadAccounts"))
    : "";

  const selectedAccount = useMemo(
    () =>
      accounts.find(
        (account) =>
          account.id === selectedAccountId,
      ) ?? null,
    [accounts, selectedAccountId],
  );

  const value =
    useMemo<SelectedAccountContextValue>(
      () => ({
        accounts,
        selectedAccount,
        selectedAccountId,
        used,
        limit,
        isLoading,
        errorMessage,
        selectAccount,
        refreshAccounts,
      }),
      [
        accounts,
        selectedAccount,
        selectedAccountId,
        used,
        limit,
        isLoading,
        errorMessage,
        selectAccount,
        refreshAccounts,
      ],
    );

  return (
    <SelectedAccountContext.Provider value={value}>
      {children}
    </SelectedAccountContext.Provider>
  );
}

export function useSelectedAccount() {
  const context = useContext(
    SelectedAccountContext,
  );

  if (!context) {
    throw new Error(
      "useSelectedAccount must be used inside SelectedAccountProvider.",
    );
  }

  return context;
}
