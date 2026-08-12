"use client";

import {
  useCallback,
  useEffect,
  useState,
} from "react";

import {
  getMt5ClosedTrades,
  type MT5ClosedTrade,
} from "@/lib/forex-api";

export function useMt5ClosedTrades(
  accountId: string | null | undefined,
) {
  const [trades, setTrades] = useState<
    MT5ClosedTrade[]
  >([]);

  const [count, setCount] = useState(0);

  const [lastSyncedAt, setLastSyncedAt] = useState<
    string | null
  >(null);

  const [isLoading, setIsLoading] = useState(false);

  const [error, setError] = useState<
    string | null
  >(null);

  const loadTrades = useCallback(async (silent = false) => {
    if (!accountId) {
      setTrades([]);
      setCount(0);
      setLastSyncedAt(null);
      setError(null);
      return;
    }

    if (!silent) {
      setIsLoading(true);
    }
    setError(null);

    try {
      const response = await getMt5ClosedTrades(
        accountId,
      );

      setTrades(response.trades);
      setCount(response.count);
      setLastSyncedAt(
        response.last_synced_at,
      );
    } catch (err) {
      setTrades([]);
      setCount(0);

      setError(
        err instanceof Error
          ? err.message
          : "Unable to load MT5 trade history.",
      );
    } finally {
      if (!silent) {
        setIsLoading(false);
      }
    }
  }, [accountId]);

  useEffect(() => {
    // GLOBAL LIVE 1S - loadTrades
    //
    // First load shows the normal loading state.
    // Background refreshes are silent so the UI
    // never flashes or returns to a skeleton every
    // second.

    let active = true;
    let timer: number | undefined;

    const poll = async () => {
      await loadTrades(true);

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

    void loadTrades().finally(() => {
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
  }, [loadTrades]);

  return {
    trades,
    count,
    lastSyncedAt,
    isLoading,
    error,
    refreshTrades: loadTrades,
  };
}
