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

  // See use-mt5-positions: start loading when there is an account, so the
  // first paint does not claim the account has no closed trades.
  const [isLoading, setIsLoading] = useState(
    Boolean(accountId),
  );

  const [error, setError] = useState<
    string | null
  >(null);

  // See use-mt5-positions: drop the previous account's trades in the same
  // render when the selected account changes.
  const [dataAccountId, setDataAccountId] =
    useState(accountId);

  if (dataAccountId !== accountId) {
    setDataAccountId(accountId);
    setTrades([]);
    setCount(0);
    setLastSyncedAt(null);
    setError(null);
    setIsLoading(Boolean(accountId));
  }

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
      setIsLoading(false);
      return;
    }

    if (!silent) {
      setIsLoading(true);
      setError(null);
    }

    try {
      const response = await getMt5ClosedTrades(
        accountId,
      );

      if (!isCurrent()) return;

      // Never paint trades that belong to another account.
      if (response.account_id !== accountId) return;

      setTrades(response.trades);
      setCount(response.count);
      setLastSyncedAt(
        response.last_synced_at,
      );
      setError(null);
    } catch (err) {
      if (!isCurrent()) return;

      // A failed background refresh keeps the last good history on screen
      // and only reports the error.
      if (!silent) {
        setTrades([]);
        setCount(0);
      }

      setError(
        err instanceof Error
          ? err.message
          : "Unable to load MT5 trade history.",
      );
    } finally {
      // See use-mt5-positions: the current request owns the loading flag,
      // whether or not it is silent.
      if (isCurrent()) {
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

    // Closed-trade history only changes when deals change, which the stream
    // reports as "trades". Account and position ticks (as often as every
    // 0.75 s while a position is open) would otherwise rebuild the full deal
    // history on every tick.
    const unsubscribe = subscribeToRealtime(
      ["trades"],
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
