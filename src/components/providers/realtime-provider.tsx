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
import { connectRealtimeStream } from "@/lib/realtime";

type RealtimeStatus =
  | "offline"
  | "connecting"
  | "live";

const RealtimeContext =
  createContext<RealtimeStatus>("offline");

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
    let reconnectDelay = 1_000;
    let reconnectTimer: number | undefined;
    let controller: AbortController | null = null;

    const connect = async () => {
      if (!active || !navigator.onLine) {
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

      try {
        await connectRealtimeStream(
          attemptController.signal,
          {
            onConnected: () => {
              reconnectDelay = 1_000;
              setStatus("live");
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

      if (!active || attemptController.signal.aborted) return;

      reconnectTimer = window.setTimeout(
        () => void connect(),
        reconnectDelay,
      );
      reconnectDelay = Math.min(
        reconnectDelay * 2,
        15_000,
      );
    };

    const handleOnline = () => {
      if (reconnectTimer !== undefined) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = undefined;
      }
      // The network just returned; don't serve out a long backoff.
      reconnectDelay = 1_000;
      controller?.abort();
      void connect();
    };

    const handleOffline = () => {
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
