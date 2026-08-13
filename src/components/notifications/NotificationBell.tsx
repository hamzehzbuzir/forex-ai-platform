"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Bell,
  BellRing,
  CheckCheck,
  ExternalLink,
  ShieldCheck,
} from "lucide-react";

import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { apiRequest } from "@/lib/forex-api";
import { subscribeToRealtime } from "@/lib/realtime";

type ExecutedAiTrade = {
  id: string;
  symbol: string;
  direction: string;
  strategy: string;
  status: string;
  entry_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  lot_size: number | null;
  mt5_position_ticket: number | null;
  decision_at: string;
};

type RuntimeDecisionResponse = {
  signals: ExecutedAiTrade[];
};

function knownKey(accountId: string) {
  return `forex-ai-known-executions:${accountId}`;
}

function unreadKey(accountId: string) {
  return `forex-ai-unread-executions:${accountId}`;
}

function readIds(key: string) {
  try {
    const value = JSON.parse(window.localStorage.getItem(key) ?? "[]");
    return Array.isArray(value) ? value.filter((id): id is string => typeof id === "string") : [];
  } catch {
    return [];
  }
}

function writeIds(key: string, ids: string[]) {
  window.localStorage.setItem(key, JSON.stringify(ids.slice(0, 250)));
}

async function showPhoneAlert(trade: ExecutedAiTrade) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;

  const registration = await navigator.serviceWorker?.ready;
  if (!registration) return;

  const side = trade.direction.toUpperCase();
  const volume = trade.lot_size === null ? "" : ` · ${trade.lot_size} lot`;
  const entry = trade.entry_price === null ? "" : ` at ${trade.entry_price}`;

  await registration.showNotification(`AI trade entered: ${side} ${trade.symbol}`, {
    body: `${trade.strategy}${volume}${entry}`,
    icon: "/icons/forexai-app-192.png",
    badge: "/icons/forexai-app-64.png",
    tag: `ai-trade-${trade.id}`,
    renotify: false,
    data: { url: "/trades" },
  });
}

function price(value: number | null) {
  return value === null ? "—" : value.toLocaleString(undefined, { maximumFractionDigits: 5 });
}

export default function NotificationBell() {
  const { selectedAccount } = useSelectedAccount();
  const accountId = selectedAccount?.id;
  const [open, setOpen] = useState(false);
  const [trades, setTrades] = useState<ExecutedAiTrade[]>([]);
  const [unreadIds, setUnreadIds] = useState<string[]>([]);
  const [permission, setPermission] = useState<NotificationPermission | "unsupported">("unsupported");

  useEffect(() => {
    setPermission("Notification" in window ? Notification.permission : "unsupported");
  }, []);

  const load = useCallback(async () => {
    if (!accountId) {
      setTrades([]);
      setUnreadIds([]);
      return;
    }

    try {
      const response = await apiRequest<RuntimeDecisionResponse>(
        `/ai/mt5-accounts/${accountId}/runtime-decisions`,
      );

      const executed = response.signals
        .filter((signal) => signal.mt5_position_ticket !== null)
        .sort((left, right) => Date.parse(right.decision_at) - Date.parse(left.decision_at));

      setTrades(executed);

      const storedKnown = window.localStorage.getItem(knownKey(accountId));
      const currentIds = executed.map((trade) => trade.id);

      if (storedKnown === null) {
        writeIds(knownKey(accountId), currentIds);
        setUnreadIds(readIds(unreadKey(accountId)));
        return;
      }

      const known = new Set(readIds(knownKey(accountId)));
      const newTrades = executed.filter((trade) => !known.has(trade.id));

      if (newTrades.length > 0) {
        const nextUnread = Array.from(
          new Set([...newTrades.map((trade) => trade.id), ...readIds(unreadKey(accountId))]),
        );
        setUnreadIds(nextUnread);
        writeIds(unreadKey(accountId), nextUnread);
        await Promise.allSettled(newTrades.map(showPhoneAlert));
      } else {
        setUnreadIds(readIds(unreadKey(accountId)));
      }

      writeIds(knownKey(accountId), Array.from(new Set([...currentIds, ...known])));
    } catch {
      // The rest of the app remains available if the notification feed cannot refresh.
    }
  }, [accountId]);

  useEffect(() => {
    void load();
    return subscribeToRealtime(["signals"], () => void load());
  }, [load]);

  const unreadCount = unreadIds.length;
  const recentTrades = useMemo(() => trades.slice(0, 12), [trades]);

  function markAllRead() {
    if (!accountId) return;
    setUnreadIds([]);
    writeIds(unreadKey(accountId), []);
  }

  async function enablePhoneAlerts() {
    if (!("Notification" in window)) return;
    const result = await Notification.requestPermission();
    setPermission(result);
  }

  return (
    <div className="relative">
      <button
        type="button"
        aria-label="AI trade notifications"
        aria-expanded={open}
        onClick={() => {
          setOpen((current) => !current);
          if (!open) markAllRead();
        }}
        className="relative flex h-10 w-10 items-center justify-center rounded-full border border-[#1d2c45] bg-[#0c1628] text-[#8294af] transition hover:border-[#00d9b5]/50 hover:text-white"
      >
        {unreadCount > 0 ? <BellRing size={18} className="text-[#ffad32]" /> : <Bell size={18} />}
        {unreadCount > 0 && (
          <span className="absolute -right-1 -top-1 flex min-h-5 min-w-5 items-center justify-center rounded-full bg-[#ff5263] px-1 text-[9px] font-extrabold text-white">
            {unreadCount > 9 ? "9+" : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div className="fixed left-4 right-4 top-[76px] z-[70] mx-auto max-w-[488px] overflow-hidden rounded-[22px] border border-[#1d2c45] bg-[#0c1628] shadow-2xl shadow-black/60">
          <div className="flex items-center justify-between border-b border-[#1d2c45] p-4">
            <div>
              <p className="text-sm font-bold text-white">AI trade notifications</p>
              <p className="mt-1 text-[10px] text-[#8294af]">Confirmed MT5 executions only</p>
            </div>
            <button type="button" onClick={markAllRead} className="flex items-center gap-1.5 text-[10px] font-semibold text-[#4f8cff]">
              <CheckCheck size={14} /> Mark read
            </button>
          </div>

          {permission === "default" && (
            <button
              type="button"
              onClick={() => void enablePhoneAlerts()}
              className="m-3 flex w-[calc(100%-24px)] items-center justify-between rounded-2xl border border-[#00d9b5]/25 bg-[#00d9b5]/10 p-3 text-left"
            >
              <span>
                <span className="block text-xs font-bold text-[#00d9b5]">Enable phone alerts</span>
                <span className="mt-1 block text-[9px] text-[#8294af]">Allow ForexAI notifications on this device.</span>
              </span>
              <ExternalLink size={16} className="text-[#00d9b5]" />
            </button>
          )}

          {permission === "granted" && (
            <div className="mx-3 mt-3 flex items-center gap-2 rounded-xl bg-[#00d9b5]/10 px-3 py-2 text-[10px] text-[#00d9b5]">
              <ShieldCheck size={14} /> Phone alerts enabled on this device
            </div>
          )}

          <div className="max-h-[62vh] overflow-y-auto p-3">
            {recentTrades.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-[#1d2c45] bg-[#091323] p-6 text-center">
                <Bell size={28} className="mx-auto text-[#4f8cff]" />
                <p className="mt-3 text-sm font-semibold text-white">No AI executions yet</p>
                <p className="mt-1 text-[10px] leading-4 text-[#8294af]">A notification will appear here after the AI enters a confirmed Demo trade.</p>
              </div>
            ) : (
              <div className="space-y-2">
                {recentTrades.map((trade) => (
                  <a key={trade.id} href="/trades" className="block rounded-2xl border border-[#1d2c45] bg-[#091323] p-3">
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <p className={`text-xs font-extrabold ${trade.direction.toUpperCase() === "BUY" ? "text-[#00d9b5]" : "text-[#ff5263]"}`}>
                          {trade.direction.toUpperCase()} {trade.symbol}
                        </p>
                        <p className="mt-1 text-[10px] text-white">{trade.strategy}</p>
                      </div>
                      <span className="rounded-full bg-[#00d9b5]/10 px-2 py-1 text-[8px] font-bold text-[#00d9b5]">EXECUTED</span>
                    </div>
                    <div className="mt-3 grid grid-cols-3 gap-2 text-[9px]">
                      <span className="text-[#8294af]">Entry <b className="block text-white">{price(trade.entry_price)}</b></span>
                      <span className="text-[#8294af]">SL <b className="block text-white">{price(trade.stop_loss)}</b></span>
                      <span className="text-[#8294af]">TP <b className="block text-white">{price(trade.take_profit)}</b></span>
                    </div>
                    <p className="mt-3 text-[9px] text-[#60718c]">{new Date(trade.decision_at).toLocaleString()} · Position #{trade.mt5_position_ticket}</p>
                  </a>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
