"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import {
  getMt5ClosedTrades,
  type MT5ClosedTrade,
} from "@/lib/forex-api";
import { subscribeToRealtime } from "@/lib/realtime";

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

  // See use-mt5-positions: guards against a stale in-flight response for a
  // previously selected account resolving last and overwriting current data.
  const requestIdRef = useRef(0);

  const loadTrades = useCallback(async (silent = false) => {
    const requestId = ++requestIdRef.current;
    const isCurrent = () =>
      requestIdRef.current === requestId;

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

      if (!isCurrent()) return;

      setTrades(response.trades);
      setCount(response.count);
      setLastSyncedAt(
        response.last_synced_at,
      );
    } catch (err) {
      if (!isCurrent()) return;

      setTrades([]);
      setCount(0);

      setError(
        err instanceof Error
          ? err.message
          : "Unable to load MT5 trade history.",
      );
    } finally {
      if (!silent && isCurrent()) {
        setIsLoading(false);
      }
    }
  }, [accountId]);

  useEffect(() => {
    void loadTrades();

    return subscribeToRealtime(
      ["trades"],
      () => void loadTrades(true),
    );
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
