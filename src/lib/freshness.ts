import { useEffect, useState } from "react";

import type { MT5Account } from "@/lib/forex-api";

// How old an MT5 snapshot may be before the UI stops calling it live.
//
// The backend keeps connection_status at CONNECTED until someone presses
// "disconnect", so it says nothing about whether the trading engine is still
// running. last_synced_at is the only signal that moves with the engine.
//
// The runner only rewrites it every 60 s once the snapshot-loop heartbeat
// (fe/g1-carry-live) is deployed and the runner restarted. Before that it moves
// only when balance, equity or positions change, so an idle but healthy runner
// also ages into "stale". The UI copy therefore says how old the data is and
// that no update has arrived, never that the engine is offline.
export const LIVE_MAX_AGE_MS = 3 * 60_000;
export const DELAYED_MAX_AGE_MS = 15 * 60_000;

export type AccountFreshness = "live" | "delayed" | "stale";

// Postgres returns timezone-aware ISO strings, but a naive timestamp (SQLite in
// tests, older rows) would otherwise be read as the viewer's local time and
// shift the age by their UTC offset. The backend always stores UTC.
const NAIVE_ISO_TIMESTAMP =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;

export function parseTimestamp(
  value: string | Date | null | undefined,
): Date | null {
  if (!value) return null;

  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value;
  }

  const text = value.trim();
  const date = new Date(
    NAIVE_ISO_TIMESTAMP.test(text) ? `${text}Z` : text,
  );

  return Number.isNaN(date.getTime()) ? null : date;
}

function toMillis(now: number | Date): number {
  return now instanceof Date ? now.getTime() : now;
}

/**
 * Age of the last MT5 snapshot in milliseconds, or null when the account has
 * never synced. A timestamp slightly in the future (client clock behind the
 * server) counts as zero age rather than a negative one.
 */
export function getDataAgeMs(
  lastSyncedAt: string | Date | null | undefined,
  now: number | Date,
): number | null {
  const synced = parseTimestamp(lastSyncedAt);

  if (!synced) return null;

  return Math.max(0, toMillis(now) - synced.getTime());
}

export function getAccountFreshness(
  account:
    | Pick<MT5Account, "last_synced_at">
    | null
    | undefined,
  now: number | Date,
): AccountFreshness {
  const age = getDataAgeMs(account?.last_synced_at, now);

  if (age === null) return "stale";
  if (age < LIVE_MAX_AGE_MS) return "live";
  if (age < DELAYED_MAX_AGE_MS) return "delayed";

  return "stale";
}

/**
 * The one rule for calling an account's data "live" anywhere in the app: the
 * account is connected, its last MT5 snapshot is recent (the trading engine
 * is writing), and the realtime stream is open (this page will hear about the
 * next snapshot). Every header and badge uses this, so two parts of the same
 * screen never disagree while the stream reconnects.
 */
export function isAccountLive(
  account:
    | Pick<MT5Account, "connection_status" | "last_synced_at">
    | null
    | undefined,
  now: number | Date,
  streamLive: boolean,
): boolean {
  return (
    account?.connection_status === "CONNECTED" &&
    getAccountFreshness(account, now) === "live" &&
    streamLive
  );
}

// Trading apps in the region show Latin digits, and the rest of the dashboard
// does too, so keep dates and relative times in the same digits.
function withLatinDigits(locale: string): string {
  try {
    return new Intl.Locale(locale, {
      numberingSystem: "latn",
    }).toString();
  } catch {
    return locale;
  }
}

const RELATIVE_UNITS: Array<{
  unit: Intl.RelativeTimeFormatUnit;
  seconds: number;
  limit: number;
}> = [
  { unit: "second", seconds: 1, limit: 60 },
  { unit: "minute", seconds: 60, limit: 60 },
  { unit: "hour", seconds: 3_600, limit: 24 },
  { unit: "day", seconds: 86_400, limit: 7 },
  { unit: "week", seconds: 604_800, limit: 5 },
  { unit: "month", seconds: 2_592_000, limit: 12 },
  { unit: "year", seconds: 31_536_000, limit: Infinity },
];

/**
 * "3 minutes ago" / "قبل 3 دقائق". Returns an empty string for a missing or
 * unparseable date so callers can choose their own "never synced" text.
 */
export function formatRelativeTime(
  date: string | Date | null | undefined,
  locale: string,
  now: number | Date,
): string {
  const parsed = parseTimestamp(date);

  if (!parsed) return "";

  const elapsedSeconds = Math.max(
    0,
    Math.round((toMillis(now) - parsed.getTime()) / 1000),
  );

  // "always" keeps "1 day ago" instead of "yesterday", which reads badly after
  // a prefix such as "Last update". "auto" is used only for "now".
  const makeFormatter = (numeric: "auto" | "always") => {
    try {
      return new Intl.RelativeTimeFormat(
        withLatinDigits(locale),
        { numeric },
      );
    } catch {
      return new Intl.RelativeTimeFormat("en", { numeric });
    }
  };

  if (elapsedSeconds < 10) {
    return makeFormatter("auto").format(0, "second");
  }

  const formatter = makeFormatter("always");

  for (const { unit, seconds, limit } of RELATIVE_UNITS) {
    // Months are counted as 30 days, so 360-364 days would otherwise round
    // down to "0 years".
    const value = Math.max(
      1,
      Math.floor(elapsedSeconds / seconds),
    );

    if (value < limit) {
      return formatter.format(-value, unit);
    }
  }

  return "";
}

/**
 * Absolute snapshot time: just the time when it is from today, otherwise the
 * date and time (with the year when it differs from the current one).
 */
export function formatSyncTime(
  date: string | Date | null | undefined,
  locale: string,
  now: number | Date,
): string {
  const parsed = parseTimestamp(date);

  if (!parsed) return "";

  const current = new Date(toMillis(now));
  const sameDay = parsed.toDateString() === current.toDateString();
  const sameYear = parsed.getFullYear() === current.getFullYear();

  const options: Intl.DateTimeFormatOptions = sameDay
    ? { hour: "numeric", minute: "2-digit" }
    : {
        month: "short",
        day: "numeric",
        ...(sameYear ? {} : { year: "numeric" }),
        hour: "numeric",
        minute: "2-digit",
      };

  try {
    return new Intl.DateTimeFormat(
      withLatinDigits(locale),
      options,
    ).format(parsed);
  } catch {
    return new Intl.DateTimeFormat("en", options).format(parsed);
  }
}

/**
 * Current time that re-renders the caller every `intervalMs`, so a status
 * moves from live to delayed to stale even when no new data arrives (which is
 * exactly what happens when the trading engine stops).
 */
export function useNow(intervalMs = 30_000): number {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const tick = () => setNow(Date.now());
    const handleVisibility = () => {
      if (document.visibilityState === "visible") tick();
    };

    tick();

    const timer = window.setInterval(tick, intervalMs);
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      window.clearInterval(timer);
      document.removeEventListener(
        "visibilitychange",
        handleVisibility,
      );
    };
  }, [intervalMs]);

  return now;
}
