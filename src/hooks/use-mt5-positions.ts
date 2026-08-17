"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import {
  getMt5Positions,
  type MT5Position,
} from "@/lib/forex-api";
import { subscribeToRealtime } from "@/lib/realtime";

export function useMt5Positions(
  accountId: string | null | undefined,
) {
  const [positions, setPositions] = useState<
    MT5Position[]
  >([]);

  const [count, setCount] = useState(0);

  const [lastSyncedAt, setLastSyncedAt] = useState<
    string | null
  >(null);

  const [isLoading, setIsLoading] = useState(false);

  const [error, setError] = useState<
    string | null
  >(null);

  // Requests are not cancelled, and realtime ticks can start a new one while
  // an earlier is in flight. Without this guard a slow response for the
  // previously selected account can resolve last and paint another account's
  // positions over the current ones.
  const requestIdRef = useRef(0);
  const refreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastRealtimeRefreshRef = useRef(0);

  const loadPositions = useCallback(async (silent = false) => {
    const requestId = ++requestIdRef.current;
    const isCurrent = () =>
      requestIdRef.current === requestId;

    if (!accountId) {
      setPositions([]);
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
      const response = await getMt5Positions(
        accountId,
      );

      if (!isCurrent()) return;

      setPositions(response.positions);
      setCount(response.count);
      setLastSyncedAt(
        response.last_synced_at,
      );
    } catch (err) {
      if (!isCurrent()) return;

      setPositions([]);
      setCount(0);

      setError(
        err instanceof Error
          ? err.message
          : "Unable to load MT5 positions.",
      );
    } finally {
      if (!silent && isCurrent()) {
        setIsLoading(false);
      }
    }
  }, [accountId]);

  useEffect(() => {
    void loadPositions();

    const scheduleRealtimeRefresh = () => {
      if (refreshTimerRef.current !== null) return;

      const elapsed = Date.now() - lastRealtimeRefreshRef.current;
      const delay = Math.max(0, 1000 - elapsed);

      refreshTimerRef.current = setTimeout(() => {
        refreshTimerRef.current = null;
        lastRealtimeRefreshRef.current = Date.now();
        void loadPositions(true);
      }, delay);
    };

    const unsubscribe = subscribeToRealtime(
      ["accounts", "positions", "trades"],
      scheduleRealtimeRefresh,
    );

    return () => {
      unsubscribe();
      if (refreshTimerRef.current !== null) {
        clearTimeout(refreshTimerRef.current);
        refreshTimerRef.current = null;
      }
    };
  }, [loadPositions]);

  return {
    positions,
    count,
    lastSyncedAt,
    isLoading,
    error,
    refreshPositions: loadPositions,
  };
}
