"use client";

import {
  useCallback,
  useEffect,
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

  const loadAnalytics = useCallback(
    async (silent = false) => {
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

        setAnalytics(response);
      } catch (err) {
        setAnalytics(null);

        setError(
          err instanceof Error
            ? err.message
            : "Unable to load MT5 analytics.",
        );
      } finally {
        if (!silent) {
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
