"use client";

import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { useAuth } from "@/lib/auth-context";
import {
  connectRealtimeStream,
  dispatchRealtimeResync,
} from "@/lib/realtime";

type RealtimeStatus =
  | "offline"
  | "connecting"
  | "live";

const RealtimeContext =
  createContext<RealtimeStatus>("offline");

const RECONNECT_BASE_DELAY_MS = 1_000;
const RECONNECT_MAX_DELAY_MS = 15_000;
// A stream has to stay open this long before the reconnect backoff starts
// over. One that sends 'ready' and dies right away (a backend poll error,
// the platform cutting the function) keeps backing off instead of
// reconnecting, and reloading every page, every second or two.
const STABLE_STREAM_MS = 30_000;

export function RealtimeProvider({
  children,
}: {
  children: ReactNode;
}) {
  const { isAuthenticated } = useAuth();
  const [status, setStatus] =
    useState<RealtimeStatus>("offline");

  useEffect(() => {
    if (!isAuthenticated) {
      setStatus("offline");
      return;
    }

    let active = true;
    let reconnectDelay = RECONNECT_BASE_DELAY_MS;
    let reconnectTimer: number | undefined;
    let controller: AbortController | null = null;
    // Set whenever a stream attempt ends or cannot start. The backend takes
    // a fresh baseline on every connection and reports nothing about what
    // changed during the gap, so the next 'ready' tells every page to reload.
    let missedUpdates = false;

    const connect = async () => {
      if (!active || !navigator.onLine) {
        missedUpdates = true;
        setStatus("offline");
        return;
      }

      // Hold the controller for this attempt in a local. Reading the shared
      // `controller` after the await would see the *replacement* created by a
      // concurrent reconnect, so an aborted attempt would not recognise its
      // own cancellation and would queue a second connect loop -- leaving
      // overlapping SSE streams open against the backend.
      const attemptController = new AbortController();
      controller = attemptController;
      setStatus("connecting");
      // An object, so the assignment in onReady is visible after the await.
      const attempt: { readyAt: number | null } = { readyAt: null };

      try {
        await connectRealtimeStream(
          attemptController.signal,
          {
            onReady: () => {
              attempt.readyAt = Date.now();
              setStatus("live");
              // Throttled in dispatchRealtimeResync, so a stream that keeps
              // dying right after 'ready' cannot reload every page each time.
              if (missedUpdates) {
                missedUpdates = false;
                dispatchRealtimeResync();
              }
            },
            onDisconnected: () => {
              if (active && !attemptController.signal.aborted) {
                setStatus("connecting");
              }
            },
          },
        );
      } catch {
        if (active && !attemptController.signal.aborted) {
          setStatus("connecting");
        }
      }

      missedUpdates = true;

      if (!active || attemptController.signal.aborted) return;

      // Only a stream that really stayed up earns a fast reconnect.
      if (
        attempt.readyAt !== null &&
        Date.now() - attempt.readyAt >= STABLE_STREAM_MS
      ) {
        reconnectDelay = RECONNECT_BASE_DELAY_MS;
      }

      reconnectTimer = window.setTimeout(
        () => void connect(),
        reconnectDelay,
      );
      reconnectDelay = Math.min(
        reconnectDelay * 2,
        RECONNECT_MAX_DELAY_MS,
      );
    };

    const handleOnline = () => {
      if (reconnectTimer !== undefined) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = undefined;
      }
      // The network just returned; don't serve out a long backoff.
      reconnectDelay = RECONNECT_BASE_DELAY_MS;
      missedUpdates = true;
      controller?.abort();
      void connect();
    };

    const handleOffline = () => {
      missedUpdates = true;
      controller?.abort();
      setStatus("offline");
    };

    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    void connect();

    return () => {
      active = false;
      controller?.abort();
      if (reconnectTimer !== undefined) {
        window.clearTimeout(reconnectTimer);
      }
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [isAuthenticated]);

  const value = useMemo(() => status, [status]);

  return (
    <RealtimeContext.Provider value={value}>
      {children}
    </RealtimeContext.Provider>
  );
}

export function useRealtimeStatus() {
  return useContext(RealtimeContext);
}
