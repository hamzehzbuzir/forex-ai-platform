"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { useAuth } from "@/lib/auth-context";
import {
  ForexApiError,
  apiRequest,
  type MT5Account,
  type MT5AccountListResponse,
} from "@/lib/forex-api";

type SelectedAccountContextValue = {
  accounts: MT5Account[];
  selectedAccount: MT5Account | null;
  selectedAccountId: string | null;

  used: number;
  limit: number;

  isLoading: boolean;
  errorMessage: string;

  selectAccount: (accountId: string) => void;
  refreshAccounts: () => Promise<void>;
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

  const [accounts, setAccounts] = useState<MT5Account[]>([]);
  const [selectedAccountId, setSelectedAccountId] =
    useState<string | null>(null);

  const [used, setUsed] = useState(0);
  const [limit, setLimit] = useState(0);

  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");

  const selectAccount = useCallback(
    (accountId: string) => {
      if (!user) return;

      const exists = accounts.some(
        (account) => account.id === accountId,
      );

      if (!exists) return;

      setSelectedAccountId(accountId);

      window.localStorage.setItem(
        storageKey(user.id),
        accountId,
      );
    },
    [accounts, user],
  );

  const refreshAccounts = useCallback(async (silent = false) => {
    if (!user || !isAuthenticated) {
      setAccounts([]);
      setSelectedAccountId(null);
      setUsed(0);
      setLimit(0);
      setErrorMessage("");
      setIsLoading(false);
      return;
    }

    if (!silent) {
      setIsLoading(true);
    }
    setErrorMessage("");

    try {
      const data =
        await apiRequest<MT5AccountListResponse>(
          "/mt5-accounts",
        );

      setAccounts(data.accounts);
      setUsed(data.used);
      setLimit(data.limit);

      const savedId = window.localStorage.getItem(
        storageKey(user.id),
      );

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
        window.localStorage.setItem(
          storageKey(user.id),
          nextId,
        );
      } else {
        window.localStorage.removeItem(
          storageKey(user.id),
        );
      }
    } catch (error) {
      setErrorMessage(
        error instanceof ForexApiError
          ? error.message
          : "Could not load MT5 accounts.",
      );
    } finally {
      if (!silent) {
        setIsLoading(false);
      }
    }
  }, [isAuthenticated, user]);

  useEffect(() => {
    // GLOBAL LIVE 1S - refreshAccounts
    //
    // Balance, equity, margin, account profit,
    // leverage and broker/account state refresh
    // silently once per second.

    let active = true;
    let timer: number | undefined;

    const poll = async () => {
      await refreshAccounts(true);

      if (!active) {
        return;
      }

      timer = window.setTimeout(
        () => {
          void poll();
        },
        1000,
      );
    };

    void refreshAccounts().finally(() => {
      if (!active) {
        return;
      }

      timer = window.setTimeout(
        () => {
          void poll();
        },
        1000,
      );
    });

    return () => {
      active = false;

      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [refreshAccounts]);

  useEffect(() => {
    if (!user) return;

    const handleStorage = (event: StorageEvent) => {
      if (event.key !== storageKey(user.id)) {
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
  }, [accounts, user]);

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
