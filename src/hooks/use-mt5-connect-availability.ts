"use client";

import { useEffect, useState } from "react";

import { apiRequest } from "@/lib/forex-api";
import { subscribeToRealtime } from "@/lib/realtime";

// GET /health. mt5_connect_available is missing on backends older than the
// pilot change, which is treated the same as "not available".
type HealthStatus = {
  mt5_connect_available?: boolean;
};

export type ConnectAvailability = {
  /**
   * true: users can link MT5 accounts themselves in Settings.
   * false: the backend said no (pilot: the ForexAI team connects accounts).
   * null: not known yet. A failed or timed-out /health check is not an
   * answer, so it stays null and is retried; screens show a neutral state
   * instead of the pilot policy.
   */
  available: boolean | null;
  /** The last check failed and another one is scheduled. */
  checkFailed: boolean;
};

const RETRY_BASE_DELAY_MS = 3_000;
const RETRY_MAX_DELAY_MS = 60_000;

// One shared answer for every screen (Settings, dashboard first-run card,
// Trades, Analytics, the header). The value only changes with a backend
// deploy, and a sign-out reloads the page, so it is never reset.
let state: ConnectAvailability = { available: null, checkFailed: false };
let inFlight = false;
let failures = 0;
let retryTimer: number | undefined;
const listeners = new Set<(next: ConnectAvailability) => void>();

function publish(next: ConnectAvailability) {
  state = next;
  for (const listener of listeners) listener(next);
}

function clearRetry() {
  if (retryTimer !== undefined) {
    window.clearTimeout(retryTimer);
    retryTimer = undefined;
  }
}

function scheduleRetry() {
  if (retryTimer !== undefined || listeners.size === 0) return;
  const delay = Math.min(
    RETRY_MAX_DELAY_MS,
    RETRY_BASE_DELAY_MS * 2 ** Math.max(0, failures - 1),
  );
  retryTimer = window.setTimeout(() => {
    retryTimer = undefined;
    // A hidden tab waits for the next foreground or resync trigger.
    if (document.visibilityState !== "hidden") void check();
  }, delay);
}

async function check() {
  if (inFlight || state.available !== null) return;
  inFlight = true;
  clearRetry();
  try {
    const health = await apiRequest<HealthStatus>("/health");
    failures = 0;
    publish({
      available: health.mt5_connect_available === true,
      checkFailed: false,
    });
  } catch {
    // Timeout, cold start, network: unknown, not "not available".
    failures += 1;
    publish({ available: null, checkFailed: true });
    scheduleRetry();
  } finally {
    inFlight = false;
  }
}

function checkNowIfUnknown() {
  if (state.available !== null) return;
  clearRetry();
  void check();
}

/**
 * Whether this backend lets users link MT5 accounts themselves. Until /health
 * has answered, `available` is null. The check is retried with a growing
 * delay, and at once when the app reconnects (auth recovery and realtime
 * resyncs dispatch an 'accounts' update), the network returns or the tab
 * comes back to the foreground.
 */
export function useMt5ConnectAvailability(): ConnectAvailability {
  const [current, setCurrent] = useState(state);

  useEffect(() => {
    listeners.add(setCurrent);
    setCurrent(state);
    checkNowIfUnknown();

    const unsubscribe = subscribeToRealtime(["accounts"], checkNowIfUnknown);
    const handleVisibility = () => {
      if (document.visibilityState === "visible") checkNowIfUnknown();
    };
    window.addEventListener("online", checkNowIfUnknown);
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      listeners.delete(setCurrent);
      unsubscribe();
      window.removeEventListener("online", checkNowIfUnknown);
      document.removeEventListener("visibilitychange", handleVisibility);
      if (listeners.size === 0) clearRetry();
    };
  }, []);

  return current;
}
