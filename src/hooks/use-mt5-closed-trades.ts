"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import { useLocalization } from "@/components/providers/localization-provider";
import {
  apiErrorText,
  getMt5ClosedTrades,
  type MT5ClosedTrade,
} from "@/lib/forex-api";
import { subscribeToRealtime } from "@/lib/realtime";

// A deal change reaches the stream as "trades"; refresh soon after one.
const TRADES_REFRESH_INTERVAL_MS = 1000;

// The stream never replays a change made while it was disconnected: on
// reconnect the server takes the current markers as its new baseline and
// sends only "ready". A deal closed during a gap (a backgrounded phone, a
// proxy timeout, a network blip) would then never produce a "trades" event.
// Account ticks keep arriving while the runner syncs, so they drive a slow
// catch-up refresh; 10 s keeps it from rebuilding the full deal history on
// every 0.75 s tick.
const FALLBACK_REFRESH_INTERVAL_MS = 10_000;

export function useMt5ClosedTrades(
  accountId: string | null | undefined,
) {
  const { t } = useLocalization();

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

  // The raw error; the translated message is built at render time, so
  // it follows the current language.
  const [loadError, setError] = useState<{
    error: unknown;
  } | null>(null);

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
  const refreshDueAtRef = useRef(0);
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

      setError({ error: err });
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

    // One timer serves every trigger. A request that wants a refresh sooner
    // than the pending one moves it earlier; a later one is already covered.
    const scheduleRealtimeRefresh = (minIntervalMs: number) => {
      const now = Date.now();
      const dueAt = Math.max(
        now,
        lastRealtimeRefreshRef.current + minIntervalMs,
      );

      if (refreshTimerRef.current !== null) {
        if (refreshDueAtRef.current <= dueAt) return;
        clearTimeout(refreshTimerRef.current);
      }

      refreshDueAtRef.current = dueAt;
      refreshTimerRef.current = setTimeout(() => {
        refreshTimerRef.current = null;
        lastRealtimeRefreshRef.current = Date.now();
        void loadTrades(true);
      }, dueAt - now);
    };

    // Closed-trade history only changes when deals change, which the stream
    // reports as "trades". Account and position ticks (as often as every
    // 0.75 s while a position is open) would otherwise rebuild the full deal
    // history on every tick, so they only drive the slow catch-up refresh.
    const unsubscribeTrades = subscribeToRealtime(
      ["trades"],
      () => scheduleRealtimeRefresh(TRADES_REFRESH_INTERVAL_MS),
    );
    const unsubscribeFallback = subscribeToRealtime(
      ["accounts"],
      () => scheduleRealtimeRefresh(FALLBACK_REFRESH_INTERVAL_MS),
    );

    // Coming back to a backgrounded tab or phone is when a missed close is
    // most likely, so catch up right away instead of waiting for a tick.
    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") {
        scheduleRealtimeRefresh(TRADES_REFRESH_INTERVAL_MS);
      }
    };
    document.addEventListener(
      "visibilitychange",
      handleVisibilityChange,
    );

    return () => {
      unsubscribeTrades();
      unsubscribeFallback();
      document.removeEventListener(
        "visibilitychange",
        handleVisibilityChange,
      );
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
    error: loadError
      ? apiErrorText(loadError.error, t, t("trades.historyLoadFailed"))
      : null,
    refreshTrades: loadTrades,
  };
}
