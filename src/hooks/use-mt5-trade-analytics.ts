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
    // GLOBAL LIVE 1S - loadAnalytics
    //
    // First load shows the normal loading state.
    // Background refreshes are silent so the UI
    // never flashes or returns to a skeleton every
    // second.

    let active = true;
    let timer: number | undefined;

    const poll = async () => {
      await loadAnalytics(true);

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

    void loadAnalytics().finally(() => {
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
  }, [loadAnalytics]);

  return {
    analytics,
    isLoading,
    error,
    refreshAnalytics: loadAnalytics,
  };
}
