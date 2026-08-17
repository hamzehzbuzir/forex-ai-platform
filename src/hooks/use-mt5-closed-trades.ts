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
  const refreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastRealtimeRefreshRef = useRef(0);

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

    const scheduleRealtimeRefresh = () => {
      if (refreshTimerRef.current !== null) return;

      const elapsed = Date.now() - lastRealtimeRefreshRef.current;
      const delay = Math.max(0, 1000 - elapsed);

      refreshTimerRef.current = setTimeout(() => {
        refreshTimerRef.current = null;
        lastRealtimeRefreshRef.current = Date.now();
        void loadTrades(true);
      }, delay);
    };

    const unsubscribe = subscribeToRealtime(
      ["accounts", "trades", "positions"],
      scheduleRealtimeRefresh,
    );

    return () => {
      unsubscribe();
      if (refreshTimerRef.current !== null) {
        clearTimeout(refreshTimerRef.current);
        refreshTimerRef.current = null;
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
