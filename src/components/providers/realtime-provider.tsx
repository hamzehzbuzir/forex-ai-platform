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

      controller = new AbortController();
      setStatus("connecting");

      try {
        await connectRealtimeStream(
          controller.signal,
          {
            onConnected: () => {
              reconnectDelay = 1_000;
              setStatus("live");
            },
            onDisconnected: () => {
              if (active) setStatus("connecting");
            },
          },
        );
      } catch {
        if (active) setStatus("connecting");
      }

      if (!active || controller.signal.aborted) return;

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
      }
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
