"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import {
  getMt5TradeAnalytics,
  type MT5TradeAnalytics,
} from "@/lib/forex-api";
import { subscribeToRealtime } from "@/lib/realtime";


export function useMt5TradeAnalytics(
  accountId: string | null | undefined,
) {
  const [analytics, setAnalytics] =
    useState<MT5TradeAnalytics | null>(null);

  const [isLoading, setIsLoading] =
    useState(false);

  const [error, setError] =
    useState<string | null>(null);

  // See use-mt5-positions: guards against a stale in-flight response for a
  // previously selected account resolving last and overwriting current data.
  const requestIdRef = useRef(0);

  const loadAnalytics = useCallback(
    async (silent = false) => {
      const requestId = ++requestIdRef.current;
      const isCurrent = () =>
        requestIdRef.current === requestId;

      if (!accountId) {
        setAnalytics(null);
        setError(null);
        return;
      }

      if (!silent) {
        setIsLoading(true);
      }
      setError(null);

      try {
        const response =
          await getMt5TradeAnalytics(
            accountId,
          );

        if (!isCurrent()) return;

        setAnalytics(response);
      } catch (err) {
        if (!isCurrent()) return;

        setAnalytics(null);

        setError(
          err instanceof Error
            ? err.message
            : "Unable to load MT5 analytics.",
        );
      } finally {
        if (!silent && isCurrent()) {
          setIsLoading(false);
        }
      }
    },
    [accountId],
  );

  useEffect(() => {
    void loadAnalytics();

    return subscribeToRealtime(
      ["analytics"],
      () => void loadAnalytics(true),
    );
  }, [loadAnalytics]);

  return {
    analytics,
    isLoading,
    error,
    refreshAnalytics: loadAnalytics,
  };
}
