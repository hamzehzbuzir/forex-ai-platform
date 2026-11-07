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
  getMt5TradeAnalytics,
  type MT5TradeAnalytics,
} from "@/lib/forex-api";
import { subscribeToRealtime } from "@/lib/realtime";

// Analytics rebuilds the whole deal history on the server, and the stream can
// report account changes every 0.75 s while a position is open. Refreshing at
// most every 5 s keeps the page current without a request storm.
const REALTIME_REFRESH_INTERVAL_MS = 5000;


export function useMt5TradeAnalytics(
  accountId: string | null | undefined,
) {
  const { t } = useLocalization();

  const [analytics, setAnalytics] =
    useState<MT5TradeAnalytics | null>(null);

  // See use-mt5-positions: start loading when there is an account, so the
  // first paint does not show an empty analytics state.
  const [isLoading, setIsLoading] =
    useState(Boolean(accountId));

  // The raw error; the translated message is built at render time, so
  // it follows the current language.
  const [loadError, setError] = useState<{
    error: unknown;
  } | null>(null);

  // See use-mt5-positions: drop the previous account's analytics in the same
  // render when the selected account changes.
  const [dataAccountId, setDataAccountId] =
    useState(accountId);

  if (dataAccountId !== accountId) {
    setDataAccountId(accountId);
    setAnalytics(null);
    setError(null);
    setIsLoading(Boolean(accountId));
  }

  // See use-mt5-positions: guards against a stale in-flight response for a
  // previously selected account resolving last and overwriting current data.
  const requestIdRef = useRef(0);
  const refreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastRealtimeRefreshRef = useRef(0);

  const loadAnalytics = useCallback(
    async (silent = false) => {
      const requestId = ++requestIdRef.current;
      const isCurrent = () =>
        requestIdRef.current === requestId;

      if (!accountId) {
        setAnalytics(null);
        setError(null);
        setIsLoading(false);
        return;
      }

      if (!silent) {
        setIsLoading(true);
        setError(null);
      }

      try {
        const response =
          await getMt5TradeAnalytics(
            accountId,
          );

        if (!isCurrent()) return;

        // Never show analytics that belong to another account.
        if (response.account_id !== accountId) return;

        setAnalytics(response);
        setError(null);
      } catch (err) {
        if (!isCurrent()) return;

        // A failed background refresh keeps the last good analytics on
        // screen and only reports the error.
        if (!silent) {
          setAnalytics(null);
        }

        setError({ error: err });
      } finally {
        // See use-mt5-positions: the current request owns the loading flag,
        // whether or not it is silent.
        if (isCurrent()) {
          setIsLoading(false);
        }
      }
    },
    [accountId],
  );

  useEffect(() => {
    void loadAnalytics();

    const scheduleRealtimeRefresh = () => {
      if (refreshTimerRef.current !== null) return;

      const elapsed = Date.now() - lastRealtimeRefreshRef.current;
      const delay = Math.max(
        0,
        REALTIME_REFRESH_INTERVAL_MS - elapsed,
      );

      refreshTimerRef.current = setTimeout(() => {
        refreshTimerRef.current = null;
        lastRealtimeRefreshRef.current = Date.now();
        void loadAnalytics(true);
      }, delay);
    };

    // "accounts" stays because the analytics response uses the account
    // balance; "positions" is dropped because open positions do not change
    // closed-trade analytics.
    const unsubscribe = subscribeToRealtime(
      ["trades", "analytics", "accounts"],
      scheduleRealtimeRefresh,
    );

    return () => {
      unsubscribe();
      if (refreshTimerRef.current !== null) {
        clearTimeout(refreshTimerRef.current);
        refreshTimerRef.current = null;
      }
    };
  }, [loadAnalytics]);

  return {
    analytics,
    isLoading,
    error: loadError
      ? apiErrorText(loadError.error, t, t("analytics.loadFailed"))
      : null,
    refreshAnalytics: loadAnalytics,
  };
}
