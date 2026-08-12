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
    // GLOBAL LIVE 1S - loadPositions
    //
    // First load shows the normal loading state.
    // Background refreshes are silent so the UI
    // never flashes or returns to a skeleton every
    // second.

    let active = true;
    let timer: number | undefined;

    const poll = async () => {
      await loadPositions(true);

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

    void loadPositions().finally(() => {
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
