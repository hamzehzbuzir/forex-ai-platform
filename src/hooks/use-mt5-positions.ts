"use client";

import {
  useCallback,
  useEffect,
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

  const loadPositions = useCallback(async (silent = false) => {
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

      setPositions(response.positions);
      setCount(response.count);
      setLastSyncedAt(
        response.last_synced_at,
      );
    } catch (err) {
      setPositions([]);
      setCount(0);

      setError(
        err instanceof Error
          ? err.message
          : "Unable to load MT5 positions.",
      );
    } finally {
      if (!silent) {
        setIsLoading(false);
      }
    }
  }, [accountId]);

  useEffect(() => {
    void loadPositions();

    return subscribeToRealtime(
      ["positions"],
      () => void loadPositions(true),
    );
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
