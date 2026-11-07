"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock3,
  ListChecks,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from "lucide-react";

import { useLocalization } from "@/components/providers/localization-provider";
import { useRealtimeStatus } from "@/components/providers/realtime-provider";
import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { apiRequest } from "@/lib/forex-api";
import { DELAYED_MAX_AGE_MS, LIVE_MAX_AGE_MS } from "@/lib/freshness";
import { subscribeToRealtime } from "@/lib/realtime";


type DecisionExplanation = {
  decision_type: string | null;
  reason_code: string | null;
  title: string | null;
  ai_action: string | null;

  passed_checks: string[];
  failed_checks: string[];

  waiting_for: string | null;

  entry_reason: string | null;
  sl_reason: string | null;
  tp_reason: string | null;

  trap_state: string | null;
  entry_quality: string | null;
  target_basis: string | null;

  structural_invalidation: number | null;
};


type PostTradeDiagnosis = {
  result: string | null;
  primary_cause: string | null;
  title: string | null;

  observations: string[];
  cautions: string[];

  direction_quality: string | null;
  entry_quality: string | null;
  sl_quality: string | null;
  target_quality: string | null;
  trade_management_quality: string | null;

  exit_reason: string | null;

  mae_r: number | null;
  mfe_r: number | null;

  max_adverse_percent_of_risk: number | null;
  max_target_progress_percent: number | null;

  diagnostic_confidence: string | null;

  ai_lesson: string | null;
};


type RuntimeSignal = {
  id: string;
  symbol: string;
  timeframe: string;
  strategy: string;

  session: string | null;
  market_regime: string | null;

  direction: string;
  status: string;

  strategy_raw_score: number | null;
  model_confidence: number | null;
  final_confidence: number | null;

  entry_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;

  risk_reward: number | null;
  risk_percent: number | null;
  lot_size: number | null;

  mt5_order_ticket: number | null;
  mt5_position_ticket: number | null;

  setup_reason: string | null;

  explanation: DecisionExplanation | null;

  decision_at: string;

  result: string | null;
  net_profit: number | null;
  closed_at: string | null;

  exit_price: number | null;
  holding_seconds: number | null;

  mae: number | null;
  mfe: number | null;

  exit_reason: string | null;

  why_win: string | null;
  why_loss: string | null;

  learning_status: string | null;

  post_trade_analysis: Record<string, unknown> | null;

  post_trade_diagnosis: PostTradeDiagnosis | null;
};


type RuntimeResponse = {
  account_id: string;

  mode: string;

  confidence_gate_enabled: boolean;
  historical_win_rate_gate_enabled: boolean;

  counts: {
    approved: number;
    rejected: number;
    executed: number;
    open: number;
    closed: number;
  };

  signals: RuntimeSignal[];
};


type SignalFilter =
  | "ALL"
  | "EXECUTED"
  | "OPEN"
  | "CLOSED"
  | "REJECTED";


const filters: SignalFilter[] = [
  "ALL",
  "EXECUTED",
  "OPEN",
  "CLOSED",
  "REJECTED",
];


const OPEN_STATUSES = ["OPEN", "PLACED", "PARTIAL"];
const ENTERED_STATUSES = [...OPEN_STATUSES, "CLOSED"];
const NOT_TRADED_STATUSES = ["REJECTED", "ERROR"];

const EMPTY_VALUE = "—";


// Same windows as the header's freshness label (src/lib/freshness.ts): under
// 3 minutes is live, under 15 minutes is delayed, anything older (or no
// timestamp) is stale.

type Freshness = "live" | "delayed" | "stale";

function freshnessOf(
  lastUpdate: number | null,
  now: number,
): Freshness {
  if (lastUpdate === null) {
    return "stale";
  }

  const age = now - lastUpdate;

  if (age < LIVE_MAX_AGE_MS) {
    return "live";
  }

  if (age < DELAYED_MAX_AGE_MS) {
    return "delayed";
  }

  return "stale";
}


function parseTimestamp(
  value: string | null | undefined,
): number | null {
  if (!value) {
    return null;
  }

  // The API stores timezone-aware UTC times. A value without an offset is
  // still UTC, so it must not be read as the browser's local time.
  const hasZone = /(?:[zZ]|[+-]\d{2}:?\d{2})$/.test(value);
  const parsed = Date.parse(hasZone ? value : `${value}Z`);

  return Number.isNaN(parsed) ? null : parsed;
}


function priceDigits(symbol: string) {
  const value = symbol.toUpperCase();

  if (value.startsWith("XAU")) {
    return 2;
  }

  if (value.includes("JPY")) {
    return 3;
  }

  return 5;
}


function normalizeDirection(
  direction: string,
): "BUY" | "SELL" | null {
  const value = direction.trim().toLowerCase();

  if (value === "long" || value === "buy") {
    return "BUY";
  }

  if (value === "short" || value === "sell") {
    return "SELL";
  }

  return null;
}


function humanize(value: string) {
  return value.replaceAll("_", " ");
}


function strategyLabel(strategy: string) {
  return humanize(strategy)
    .replace(/\bmacd\b/gi, "MACD")
    .replace(/\brsi\b/gi, "RSI")
    .replace(/\bema\b/gi, "EMA");
}


function fill(
  template: string,
  values: Record<string, string | number>,
) {
  return template.replace(
    /\{(\w+)\}/g,
    (match, name: string) =>
      name in values ? String(values[name]) : match,
  );
}


// Prices and P/L always use Latin digits, whatever the app language, so
// Entry, SL, TP and P/L never mix two digit systems on one card. Dates use
// the Gregorian calendar (ar-SA would otherwise default to Hijri).
function latnLocale(locale: string) {
  try {
    return new Intl.Locale(locale, {
      numberingSystem: "latn",
      calendar: "gregory",
    }).toString();
  } catch {
    return "en-US";
  }
}


const RELATIVE_UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 365 * 86_400],
  ["month", 30 * 86_400],
  ["week", 7 * 86_400],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];


function createFormatters(locale: string) {
  const tag = latnLocale(locale);

  const numberFormats = new Map<string, Intl.NumberFormat>();

  const cached = (
    key: string,
    build: () => Intl.NumberFormat,
  ) => {
    let format = numberFormats.get(key);

    if (!format) {
      format = build();
      numberFormats.set(key, format);
    }

    return format;
  };

  const number = (
    value: number | null,
    minDigits: number,
    maxDigits = minDigits,
  ) => {
    if (value === null || !Number.isFinite(value)) {
      return EMPTY_VALUE;
    }

    return cached(
      `n:${minDigits}:${maxDigits}`,
      () =>
        new Intl.NumberFormat(tag, {
          minimumFractionDigits: minDigits,
          maximumFractionDigits: maxDigits,
        }),
    ).format(value);
  };

  const relativeFormat = new Intl.RelativeTimeFormat(tag, {
    numeric: "auto",
  });

  const absoluteFormat = new Intl.DateTimeFormat(tag, {
    dateStyle: "medium",
    timeStyle: "short",
  });

  return {
    number,

    price(value: number | null, symbol: string) {
      return number(value, priceDigits(symbol));
    },

    // value is already in percent units (0.25 means 0.25 %).
    percent(
      value: number | null,
      minDigits: number,
      maxDigits = minDigits,
    ) {
      if (value === null || !Number.isFinite(value)) {
        return EMPTY_VALUE;
      }

      return cached(
        `p:${minDigits}:${maxDigits}`,
        () =>
          new Intl.NumberFormat(tag, {
            style: "percent",
            minimumFractionDigits: minDigits,
            maximumFractionDigits: maxDigits,
          }),
      ).format(value / 100);
    },

    money(value: number, currency: string | null) {
      if (currency) {
        try {
          return cached(
            `m:${currency}`,
            () =>
              new Intl.NumberFormat(tag, {
                style: "currency",
                currency,
                signDisplay: "exceptZero",
              }),
          ).format(value);
        } catch {
          // Unknown currency code: fall through to a plain signed number.
        }
      }

      return cached(
        "m:plain",
        () =>
          new Intl.NumberFormat(tag, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
            signDisplay: "exceptZero",
          }),
      ).format(value);
    },

    relative(timestamp: number, now: number) {
      const diffSeconds = (timestamp - now) / 1000;
      const size = Math.abs(diffSeconds);

      for (const [unit, unitSeconds] of RELATIVE_UNITS) {
        if (size >= unitSeconds) {
          return relativeFormat.format(
            Math.trunc(diffSeconds / unitSeconds),
            unit,
          );
        }
      }

      return relativeFormat.format(0, "second");
    },

    absolute(timestamp: number) {
      return absoluteFormat.format(new Date(timestamp));
    },

    duration(seconds: number | null) {
      if (
        seconds === null ||
        !Number.isFinite(seconds) ||
        seconds < 0
      ) {
        return EMPTY_VALUE;
      }

      const total = Math.round(seconds);
      const days = Math.floor(total / 86_400);
      const hours = Math.floor((total % 86_400) / 3_600);
      const minutes = Math.floor((total % 3_600) / 60);

      const parts: [string, number][] = [];

      if (days > 0) parts.push(["day", days]);
      if (hours > 0) parts.push(["hour", hours]);
      if (days === 0 && minutes > 0) parts.push(["minute", minutes]);

      if (parts.length === 0) {
        parts.push(["second", total]);
      }

      return parts
        .slice(0, 2)
        .map(([unit, amount]) =>
          cached(
            `u:${unit}`,
            () =>
              new Intl.NumberFormat(tag, {
                style: "unit",
                unit,
                unitDisplay: "short",
              }),
          ).format(amount),
        )
        .join(" ");
    },
  };
}


type ExplanationKind =
  | "entered"
  | "notTraded"
  | "notSent"
  | "neutral";


// The heading follows what actually happened to the order (status), not
// the explanation the runner saved before its final checks. A decision
// that was later REJECTED or ERRORed still carries an "entry approved"
// explanation, so the explanation alone must never decide the heading.
function explanationKind(
  status: string,
  decisionType: string | null,
): ExplanationKind {
  if (ENTERED_STATUSES.includes(status)) {
    return "entered";
  }

  if (NOT_TRADED_STATUSES.includes(status)) {
    return "notTraded";
  }

  if (status === "CANDIDATE") {
    return "notSent";
  }

  return decisionType?.toUpperCase() === "REJECTED"
    ? "notTraded"
    : "neutral";
}


const KIND_TEXT: Record<ExplanationKind, string> = {
  entered: "text-[#00d9b5]",
  notTraded: "text-[#ff5263]",
  notSent: "text-[#ffad32]",
  neutral: "text-[#8294af]",
};


const KIND_CHIP: Record<ExplanationKind, string> = {
  entered: "border-[#00d9b5]/30 bg-[#00d9b5]/10 text-[#00d9b5]",
  notTraded: "border-[#ff5263]/30 bg-[#ff5263]/10 text-[#ff5263]",
  notSent: "border-[#ffad32]/30 bg-[#ffad32]/10 text-[#ffad32]",
  neutral: "border-[#1d2c45] bg-[#0c1628] text-[#8294af]",
};


const KIND_HEADING: Record<ExplanationKind, string> = {
  entered: "signalsPage.explain.entered",
  notTraded: "signalsPage.explain.notTraded",
  notSent: "signalsPage.explain.notSent",
  neutral: "signalsPage.explain.details",
};


function statusClasses(
  status: string,
) {
  const value =
    status.toUpperCase();

  if (OPEN_STATUSES.includes(value)) {
    return "border-[#00d9b5]/30 bg-[#00d9b5]/10 text-[#00d9b5]";
  }

  if (value === "CLOSED") {
    return "border-[#4f8cff]/30 bg-[#4f8cff]/10 text-[#4f8cff]";
  }

  if (NOT_TRADED_STATUSES.includes(value)) {
    return "border-[#ff5263]/30 bg-[#ff5263]/10 text-[#ff5263]";
  }

  return "border-[#ffad32]/30 bg-[#ffad32]/10 text-[#ffad32]";
}


export default function SignalsPageClient() {
  const {
    selectedAccount,
    isLoading: accountsLoading,
    errorMessage: accountsError,
    refreshAccounts,
  } = useSelectedAccount();

  const {
    t,
    locale,
  } = useLocalization();

  const realtimeStatus = useRealtimeStatus();

  const [
    data,
    setData,
  ] = useState<RuntimeResponse | null>(
    null,
  );

  // null means no error. An empty string means the request failed without
  // a usable message, and the translated fallback is shown instead.
  const [
    error,
    setError,
  ] = useState<string | null>(null);

  const [
    loading,
    setLoading,
  ] = useState(false);

  const [
    filter,
    setFilter,
  ] = useState<SignalFilter>("ALL");

  const [
    search,
    setSearch,
  ] = useState("");

  const [
    now,
    setNow,
  ] = useState(() => Date.now());

  const requestIdRef = useRef(0);
  const inFlightRef = useRef(false);
  const followUpRef = useRef(false);

  const selectedAccountId = selectedAccount?.id ?? null;

  const tOr = useCallback(
    (key: string, fallback: string) => {
      const value = t(key);

      return value === key ? fallback : value;
    },
    [t],
  );

  const format = useMemo(
    () => createFormatters(locale),
    [locale],
  );

  const loadSignals =
    useCallback(
      async (fromRealtime = false) => {
        if (!selectedAccountId) {
          return;
        }

        // Realtime events can arrive every second. While a request is
        // running, remember that one more refresh is wanted and run it
        // once the current one finishes, instead of stacking requests.
        if (fromRealtime && inFlightRef.current) {
          followUpRef.current = true;
          return;
        }

        const accountId = selectedAccountId;

        inFlightRef.current = true;
        setLoading(true);

        do {
          followUpRef.current = false;

          const requestId = ++requestIdRef.current;

          try {
            const response =
              await apiRequest<RuntimeResponse>(
                `/ai/mt5-accounts/${accountId}/runtime-decisions`,
              );

            // A newer request (another account, or a manual refresh)
            // owns the page now.
            if (requestId !== requestIdRef.current) {
              return;
            }

            if (
              String(response.account_id).toLowerCase() !==
              accountId.toLowerCase()
            ) {
              continue;
            }

            setData(response);
            setError(null);
          } catch (caught) {
            if (requestId !== requestIdRef.current) {
              return;
            }

            setError(
              caught instanceof Error
                ? caught.message
                : "",
            );
          }
        } while (followUpRef.current);

        inFlightRef.current = false;
        setLoading(false);
      },
      [
        selectedAccountId,
      ],
    );


  useEffect(() => {
    // Never show the previous account's decisions under a new account.
    setData(null);
    setError(null);
    setLoading(false);

    void loadSignals();

    const unsubscribe = subscribeToRealtime(
      ["signals"],
      () => void loadSignals(true),
    );

    return () => {
      unsubscribe();

      // Any response still in flight belongs to the old account.
      requestIdRef.current += 1;
      inFlightRef.current = false;
      followUpRef.current = false;
    };
  }, [loadSignals]);


  useEffect(() => {
    const timer = window.setInterval(
      () => setNow(Date.now()),
      30_000,
    );

    return () => window.clearInterval(timer);
  }, []);


  const lastSyncedRaw =
    selectedAccount?.last_synced_at ?? null;

  // Re-read the clock when new data arrives, so "Last update" and the
  // live/delayed/stale badge never lag a fresh response by a whole tick.
  useEffect(() => {
    setNow(Date.now());
  }, [data, lastSyncedRaw]);


  const signals =
    useMemo(() => {
      const query =
        search
          .trim()
          .toLowerCase();

      return (
        data?.signals ?? []
      ).filter(
        (signal) => {
          const status =
            signal.status
              .toUpperCase();

          const executed =
            signal.mt5_order_ticket !== null ||
            signal.mt5_position_ticket !== null;

          const matchesFilter =
            filter === "ALL" ||
            (filter === "EXECUTED" && executed) ||
            (filter === "OPEN" && OPEN_STATUSES.includes(status)) ||
            (filter === "CLOSED" && status === "CLOSED") ||
            (filter === "REJECTED" && NOT_TRADED_STATUSES.includes(status));

          const matchesSearch =
            !query ||
            signal.symbol.toLowerCase().includes(query) ||
            signal.strategy.toLowerCase().includes(query) ||
            (signal.market_regime ?? "").toLowerCase().includes(query);

          return (
            matchesFilter &&
            matchesSearch
          );
        },
      );
    }, [
      data,
      filter,
      search,
    ]);


  const newestDecisionAt =
    useMemo(() => {
      let newest: number | null = null;

      for (const signal of data?.signals ?? []) {
        const value = parseTimestamp(signal.decision_at);

        if (value !== null && (newest === null || value > newest)) {
          newest = value;
        }
      }

      return newest;
    }, [data]);


  if (!selectedAccount) {
    return (
      <section className="px-4 py-5">
        <h1 className="text-2xl font-bold text-white">
          {t("signalsPage.title")}
        </h1>

        {accountsLoading ? (
          <SignalsSkeleton
            label={t("signalsPage.loadingAccounts")}
          />
        ) : accountsError ? (
          <ErrorCard
            title={t("signalsPage.accountsFailed")}
            message={accountsError}
            retryLabel={t("signalsPage.retry")}
            onRetry={() => void refreshAccounts()}
          />
        ) : (
          <div className="mt-5 rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-5 text-sm text-[#8294af]">
            {t("signalsPage.selectAccount")}
          </div>
        )}
      </section>
    );
  }


  const lastSyncedAt = parseTimestamp(
    selectedAccount.last_synced_at,
  );

  const lastUpdate =
    newestDecisionAt !== null && lastSyncedAt !== null
      ? Math.max(newestDecisionAt, lastSyncedAt)
      : newestDecisionAt ?? lastSyncedAt;

  const freshness = freshnessOf(lastUpdate, now);

  // A connected stream only proves the browser can reach the API. "Live"
  // also needs recent data from the account.
  const badge =
    realtimeStatus !== "live"
      ? {
          label:
            realtimeStatus === "connecting"
              ? t("signalsPage.badge.reconnecting")
              : t("signalsPage.badge.offline"),
          classes: "border-[#1d2c45] bg-[#0c1628] text-[#8294af]",
          pulse: false,
        }
      : freshness === "live"
        ? {
            label: t("signalsPage.badge.live"),
            classes: "border-[#00d9b5]/25 bg-[#00d9b5]/10 text-[#00d9b5]",
            pulse: true,
          }
        : {
            label:
              freshness === "delayed"
                ? t("signalsPage.badge.delayed")
                : t("signalsPage.badge.notLive"),
            classes: "border-[#ffad32]/25 bg-[#ffad32]/10 text-[#ffad32]",
            pulse: false,
          };

  const errorText =
    error === null
      ? ""
      : error || t("signalsPage.loadFailed");

  const counts = data?.counts;

  const currency = selectedAccount.currency;


  return (
    <section className="px-4 pb-10 pt-5">

      <div className="flex items-start justify-between gap-3">

        <div>
          <div className="flex items-center gap-2">

            <ListChecks
              size={24}
              className="text-[#00d9b5]"
            />

            <h1 className="text-2xl font-bold text-white">
              {t("signalsPage.title")}
            </h1>

          </div>

          <p className="mt-1 text-sm text-[#8294af]">
            {t("signalsPage.subtitle")}
          </p>

          <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] text-[#8294af]">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-1 text-[9px] font-bold ${badge.classes}`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full bg-current ${
                  badge.pulse ? "animate-pulse" : ""
                }`}
              />
              {badge.label}
            </span>

            {lastUpdate !== null ? (
              <span title={format.absolute(lastUpdate)}>
                {fill(t("signalsPage.lastUpdate"), {
                  time: format.relative(lastUpdate, now),
                })}
              </span>
            ) : (
              <span>
                {t("signalsPage.noUpdates")}
              </span>
            )}
          </div>
        </div>


        <button
          type="button"
          onClick={() =>
            void loadSignals()
          }
          disabled={loading}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-[#1d2c45] bg-[#0c1628] text-[#00d9b5]"
          aria-label={t("signalsPage.refresh")}
          title={t("signalsPage.refresh")}
        >
          <RefreshCw
            size={17}
            className={
              loading
                ? "animate-spin"
                : ""
            }
          />
        </button>

      </div>


      <div className="mt-5 rounded-[20px] border border-[#00d9b5]/30 bg-[#00d9b5]/5 p-4">

        <div className="flex gap-3">

          <ShieldCheck
            size={20}
            className="mt-0.5 shrink-0 text-[#00d9b5]"
          />

          <div>
            <p className="text-sm font-bold text-[#00d9b5]">
              {t("signalsPage.demoTitle")}
            </p>

            <p className="mt-1 text-[11px] leading-5 text-[#8294af]">
              {t("signalsPage.demoText")}
            </p>
          </div>

        </div>

      </div>


      {error !== null && data === null ? (

        <ErrorCard
          title={t("signalsPage.loadFailed")}
          message={error}
          retryLabel={t("signalsPage.retry")}
          onRetry={() => void loadSignals()}
          busy={loading}
        />

      ) : data === null ? (

        <SignalsSkeleton
          label={t("signalsPage.loading")}
        />

      ) : (
        <>

          {error !== null && (
            <div className="mt-3 flex items-start justify-between gap-3 rounded-[16px] border border-[#ff5263]/30 bg-[#ff5263]/5 p-3 text-xs text-[#ff5263]">
              <p className="break-words">
                {errorText}
              </p>

              <button
                type="button"
                onClick={() => void loadSignals()}
                disabled={loading}
                className="shrink-0 rounded-full border border-[#ff5263]/40 px-3 py-1 text-[10px] font-bold"
              >
                {t("signalsPage.retry")}
              </button>
            </div>
          )}


          {freshness === "stale" && newestDecisionAt !== null && (
            <div className="mt-3 flex gap-2 rounded-[16px] border border-[#ffad32]/30 bg-[#ffad32]/5 p-3 text-xs text-[#ffad32]">
              <Clock3
                size={15}
                className="mt-0.5 shrink-0"
              />

              <p>
                {fill(t("signalsPage.noDecisionsSince"), {
                  date: format.absolute(newestDecisionAt),
                  relative: format.relative(newestDecisionAt, now),
                })}
              </p>
            </div>
          )}


          <p className="mt-4 text-[10px] font-bold uppercase tracking-wider text-[#8294af]">
            {t("signalsPage.tilesHeading")}
          </p>

          <div className="mt-2 grid grid-cols-2 gap-3">

            <CountTile
              icon={
                <CheckCircle2
                  size={17}
                  className="text-[#00d9b5]"
                />
              }
              label={t("signalsPage.tile.approved")}
              value={counts?.approved ?? 0}
              tone="text-[#00d9b5]"
            />

            <CountTile
              icon={
                <Activity
                  size={17}
                  className="text-[#ffad32]"
                />
              }
              label={t("signalsPage.tile.executed")}
              value={counts?.executed ?? 0}
              tone="text-[#ffad32]"
            />

            <CountTile
              icon={
                <Clock3
                  size={17}
                  className="text-[#4f8cff]"
                />
              }
              label={t("signalsPage.tile.open")}
              value={counts?.open ?? 0}
              tone="text-[#4f8cff]"
            />

            <CountTile
              icon={
                <XCircle
                  size={17}
                  className="text-[#ff5263]"
                />
              }
              label={t("signalsPage.tile.rejected")}
              value={counts?.rejected ?? 0}
              tone="text-[#ff5263]"
            />

          </div>


          <div className="mt-4 rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-3">

            <input
              value={search}
              onChange={(event) =>
                setSearch(
                  event.target.value,
                )
              }
              placeholder={t("signalsPage.search")}
              aria-label={t("signalsPage.search")}
              className="h-10 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-3 text-sm text-white outline-none placeholder:text-[#55657d]"
            />


            <div className="mt-3 flex flex-wrap gap-2 overflow-x-visible">

              {filters.map(
                (item) => (
                  <button
                    key={item}
                    type="button"
                    onClick={() =>
                      setFilter(
                        item,
                      )
                    }
                    aria-pressed={filter === item}
                    className={`rounded-full border px-3 py-2 text-[10px] ${
                      filter === item
                        ? "border-[#00d9b5]/50 bg-[#00d9b5]/10 text-[#00d9b5]"
                        : "border-[#1d2c45] text-[#8294af]"
                    }`}
                  >
                    {t(`signalsPage.filter.${item}`)}
                  </button>
                ),
              )}

            </div>

          </div>


          <div className="mt-5 flex items-center justify-between">

            <p className="text-sm font-bold text-white">
              {t("signalsPage.listTitle")}
            </p>

            <p className="text-xs text-[#8294af]">
              {fill(t("signalsPage.recordCount"), {
                count: format.number(signals.length, 0),
              })}
            </p>

          </div>


          <div className="mt-3 space-y-3">

            {signals.length === 0 ? (

              <div className="rounded-[20px] border border-dashed border-[#1d2c45] bg-[#0c1628] p-8 text-center">

                <ListChecks
                  size={28}
                  className="mx-auto text-[#4f8cff]"
                />

                {data.signals.length === 0 ? (
                  <>
                    <p className="mt-3 text-sm font-bold text-white">
                      {t("signalsPage.empty.title")}
                    </p>

                    <p className="mt-1 text-xs text-[#8294af]">
                      {t("signalsPage.empty.body")}
                    </p>

                    {lastSyncedAt !== null && (
                      <p className="mt-1 text-xs text-[#8294af]">
                        {fill(t("signalsPage.empty.lastSync"), {
                          date: format.absolute(lastSyncedAt),
                        })}
                      </p>
                    )}
                  </>
                ) : (
                  <p className="mt-3 text-sm font-bold text-white">
                    {t("signalsPage.noMatch")}
                  </p>
                )}

              </div>

            ) : (

              signals.map(
                (signal) => {

                  const status =
                    signal.status.toUpperCase();

                  const executed =
                    signal.mt5_order_ticket !== null ||
                    signal.mt5_position_ticket !== null;

                  const direction =
                    normalizeDirection(signal.direction);

                  const decidedAt =
                    parseTimestamp(signal.decision_at);

                  const closedAt =
                    parseTimestamp(signal.closed_at);

                  const explanation =
                    signal.explanation;

                  const kind =
                    explanationKind(
                      status,
                      explanation?.decision_type ?? null,
                    );

                  const explanationSubtitle = (() => {
                    if (!explanation) {
                      return "";
                    }

                    const savedAsEntry =
                      explanation.decision_type?.toUpperCase() ===
                      "EXECUTED";

                    if (savedAsEntry && kind === "notTraded") {
                      return status === "ERROR"
                        ? t("signalsPage.explain.sendFailed")
                        : t("signalsPage.explain.stoppedBeforeSend");
                    }

                    if (savedAsEntry && kind === "notSent") {
                      return t("signalsPage.explain.noOrderRecorded");
                    }

                    if (explanation.title === "AI entry approved") {
                      return t("signalsPage.explain.planAccepted");
                    }

                    return (
                      explanation.title ??
                      (explanation.reason_code
                        ? humanize(explanation.reason_code)
                        : t("signalsPage.explain.details"))
                    );
                  })();

                  const action =
                    explanation?.ai_action?.toUpperCase() ?? null;

                  // An "enter" action is only shown when an order really
                  // reached MT5.
                  const showAction =
                    action !== null &&
                    (executed || !action.startsWith("ENTER"));

                  const postTrade =
                    signal.post_trade_diagnosis;

                  const recordedPostTradeSummary =
                    signal.result === "WIN"
                      ? signal.why_win
                      : signal.result === "LOSS"
                        ? signal.why_loss
                        : null;

                  const hasPostTradeDetails =
                    postTrade !== null ||
                    recordedPostTradeSummary !== null;

                  const postTradeHeading =
                    signal.result === "WIN"
                      ? t("signalsPage.post.won")
                      : signal.result === "LOSS"
                        ? t("signalsPage.post.lost")
                        : t("signalsPage.post.review");

                  const postTradeAccent =
                    signal.result === "WIN"
                      ? "text-[#00d9b5]"
                      : signal.result === "LOSS"
                        ? "text-[#ff5263]"
                        : "text-[#ffad32]";

                  const diagnosisLevel =
                    postTrade?.diagnostic_confidence
                      ? tOr(
                          `signalsPage.level.${postTrade.diagnostic_confidence.toUpperCase()}`,
                          postTrade.diagnostic_confidence,
                        )
                      : null;

                  const maeR =
                    signal.mae ?? postTrade?.mae_r ?? null;

                  const mfeR =
                    signal.mfe ?? postTrade?.mfe_r ?? null;


                  return (
                    <article
                      key={signal.id}
                      className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-4"
                    >

                      <div className="flex items-start justify-between gap-3">

                        <div>

                          <div className="flex flex-wrap items-center gap-2">

                            <p className="text-base font-bold text-white">
                              {signal.symbol}
                            </p>

                            <span
                              className={`rounded-full border px-2 py-0.5 text-[9px] font-bold ${statusClasses(
                                signal.status,
                              )}`}
                            >
                              {tOr(
                                `signalsPage.status.${status}`,
                                status,
                              )}
                            </span>

                            {executed && (
                              <span className="rounded-full border border-[#00d9b5]/30 bg-[#00d9b5]/10 px-2 py-0.5 text-[9px] font-bold text-[#00d9b5]">
                                {t("signalsPage.executed")}
                              </span>
                            )}

                          </div>


                          <p
                            className={`mt-2 text-sm font-bold ${
                              direction === "BUY"
                                ? "text-[#00d9b5]"
                                : direction === "SELL"
                                  ? "text-[#ff5263]"
                                  : "text-[#8294af]"
                            }`}
                          >
                            {direction
                              ? t(`signalsPage.direction.${direction}`)
                              : signal.direction.toUpperCase()}
                          </p>


                          <div className="mt-2 flex flex-wrap items-center gap-2">
                            <span className="inline-flex items-center rounded-lg border border-[#4f8cff]/25 bg-[#4f8cff]/10 px-2.5 py-1 text-[10px] font-semibold capitalize text-[#9bbcff]">
                              <span className="me-1 text-[#7187a8]">
                                {t("signalsPage.strategy")}
                              </span>

                              {strategyLabel(signal.strategy)}
                            </span>

                            <span className="inline-flex items-center rounded-lg border border-[#1d2c45] bg-[#091323] px-2.5 py-1 text-[10px] font-bold text-white">
                              {signal.timeframe}
                            </span>
                          </div>

                        </div>


                        {signal.result && (
                          <div className="text-end">

                            <p
                              className={`text-sm font-bold ${
                                signal.result === "WIN"
                                  ? "text-[#00d9b5]"
                                  : signal.result === "LOSS"
                                    ? "text-[#ff5263]"
                                    : "text-[#ffad32]"
                              }`}
                            >
                              {tOr(
                                `signalsPage.result.${signal.result.toUpperCase()}`,
                                signal.result,
                              )}
                            </p>

                            {signal.net_profit !== null && (
                              <p className="mt-1 text-xs text-white">
                                {format.money(
                                  signal.net_profit,
                                  currency,
                                )}
                              </p>
                            )}

                          </div>
                        )}

                      </div>


                      <div className="mt-4 grid grid-cols-3 gap-2">

                        <Info
                          label={t("signalsPage.field.entry")}
                          value={format.price(
                            signal.entry_price,
                            signal.symbol,
                          )}
                        />

                        <Info
                          label={t("signalsPage.field.sl")}
                          value={format.price(
                            signal.stop_loss,
                            signal.symbol,
                          )}
                        />

                        <Info
                          label={t("signalsPage.field.tp")}
                          value={format.price(
                            signal.take_profit,
                            signal.symbol,
                          )}
                        />

                        <Info
                          label={t("signalsPage.field.lot")}
                          value={format.number(
                            signal.lot_size,
                            2,
                          )}
                        />

                        <Info
                          label={t("signalsPage.field.rr")}
                          value={format.number(
                            signal.risk_reward,
                            2,
                          )}
                        />

                        <Info
                          label={t("signalsPage.field.risk")}
                          value={format.percent(
                            signal.risk_percent,
                            2,
                            3,
                          )}
                        />

                      </div>


                      <div className="mt-3 space-y-2 rounded-xl bg-[#091323] p-3">

                        <MetaRow
                          label={t("signalsPage.field.decidedAt")}
                          value={
                            decidedAt === null
                              ? EMPTY_VALUE
                              : `${format.relative(decidedAt, now)} · ${format.absolute(decidedAt)}`
                          }
                        />

                        {closedAt !== null && (
                          <MetaRow
                            label={t("signalsPage.field.closedAt")}
                            value={`${format.relative(closedAt, now)} · ${format.absolute(closedAt)}`}
                          />
                        )}

                        {signal.holding_seconds !== null && (
                          <MetaRow
                            label={t("signalsPage.field.holding")}
                            value={format.duration(
                              signal.holding_seconds,
                            )}
                          />
                        )}

                        <MetaRow
                          label={t("signalsPage.field.marketRegime")}
                          value={signal.market_regime ?? EMPTY_VALUE}
                        />

                        <MetaRow
                          label={t("signalsPage.field.session")}
                          value={signal.session ?? EMPTY_VALUE}
                        />

                      </div>


                      {explanation ? (
                        <details className="group mt-4 overflow-hidden rounded-2xl border border-[#1d2c45] bg-[#091323]">
                          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3">
                            <div>
                              <p
                                className={`text-[10px] font-bold uppercase tracking-[0.16em] ${KIND_TEXT[kind]}`}
                              >
                                {t(KIND_HEADING[kind])}
                              </p>

                              <p className="mt-1 text-xs font-semibold text-white">
                                {explanationSubtitle}
                              </p>
                            </div>

                            <div className="shrink-0 text-end">
                              {showAction && action && (
                                <span
                                  className={`inline-flex rounded-full border px-2.5 py-1 text-[9px] font-bold ${KIND_CHIP[kind]}`}
                                >
                                  {tOr(
                                    `signalsPage.action.${action}`,
                                    humanize(action),
                                  )}
                                </span>
                              )}

                              <p className="mt-1 text-[9px] text-[#55657d]">
                                {t("signalsPage.tapToView")}
                              </p>
                            </div>
                          </summary>


                          <div className="border-t border-[#1d2c45] px-4 py-4">
                            {explanation.reason_code && (
                              <div className="mb-4">
                                <p className="text-[9px] uppercase tracking-wider text-[#55657d]">
                                  {t("signalsPage.explain.reason")}
                                </p>

                                <p className="mt-1 text-xs font-bold text-white">
                                  {humanize(explanation.reason_code)}
                                </p>
                              </div>
                            )}


                            {explanation.passed_checks.length > 0 && (
                              <div>
                                <p className="text-[9px] font-bold uppercase tracking-wider text-[#00d9b5]">
                                  {t("signalsPage.explain.passed")}
                                </p>

                                <div className="mt-2 space-y-2">
                                  {explanation.passed_checks.map(
                                    (check, index) => (
                                      <div
                                        key={`passed-${signal.id}-${index}`}
                                        className="flex items-start gap-2 rounded-xl bg-[#00d9b5]/5 px-3 py-2"
                                      >
                                        <CheckCircle2
                                          size={14}
                                          aria-hidden="true"
                                          className="mt-[1px] shrink-0 text-[#00d9b5]"
                                        />

                                        <p className="text-[10px] leading-4 text-[#c8d5e8]">
                                          {check}
                                        </p>
                                      </div>
                                    ),
                                  )}
                                </div>
                              </div>
                            )}


                            {explanation.failed_checks.length > 0 && (
                              <div className="mt-4">
                                <p className="text-[9px] font-bold uppercase tracking-wider text-[#ff5263]">
                                  {t("signalsPage.explain.failed")}
                                </p>

                                <div className="mt-2 space-y-2">
                                  {explanation.failed_checks.map(
                                    (check, index) => (
                                      <div
                                        key={`failed-${signal.id}-${index}`}
                                        className="flex items-start gap-2 rounded-xl bg-[#ff5263]/5 px-3 py-2"
                                      >
                                        <XCircle
                                          size={14}
                                          aria-hidden="true"
                                          className="mt-[1px] shrink-0 text-[#ff5263]"
                                        />

                                        <p className="text-[10px] leading-4 text-[#c8d5e8]">
                                          {check}
                                        </p>
                                      </div>
                                    ),
                                  )}
                                </div>
                              </div>
                            )}


                            {explanation.waiting_for && (
                              <div className="mt-4 rounded-xl border border-[#ffad32]/20 bg-[#ffad32]/5 p-3">
                                <p className="text-[9px] font-bold uppercase tracking-wider text-[#ffad32]">
                                  {t("signalsPage.explain.waitingFor")}
                                </p>

                                <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                                  {explanation.waiting_for}
                                </p>
                              </div>
                            )}


                            {explanation.entry_reason && (
                              <div className="mt-4">
                                <p className="text-[9px] uppercase tracking-wider text-[#55657d]">
                                  {t("signalsPage.explain.entryReason")}
                                </p>

                                <p className="mt-1 text-[10px] leading-5 text-white">
                                  {explanation.entry_reason}
                                </p>
                              </div>
                            )}


                            {(explanation.sl_reason ||
                              explanation.tp_reason) && (
                              <div className="mt-4 grid gap-2 sm:grid-cols-2">
                                {explanation.sl_reason && (
                                  <div className="rounded-xl border border-[#1d2c45] bg-[#0c1628] p-3">
                                    <p className="text-[9px] font-bold uppercase tracking-wider text-[#ff5263]">
                                      {t("signalsPage.explain.slReason")}
                                    </p>

                                    <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                                      {explanation.sl_reason}
                                    </p>
                                  </div>
                                )}

                                {explanation.tp_reason && (
                                  <div className="rounded-xl border border-[#1d2c45] bg-[#0c1628] p-3">
                                    <p className="text-[9px] font-bold uppercase tracking-wider text-[#00d9b5]">
                                      {t("signalsPage.explain.tpReason")}
                                    </p>

                                    <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                                      {explanation.tp_reason}
                                    </p>
                                  </div>
                                )}
                              </div>
                            )}


                            <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                              <DecisionMeta
                                label={t("signalsPage.explain.entryQuality")}
                                value={
                                  explanation.entry_quality ??
                                  EMPTY_VALUE
                                }
                              />

                              <DecisionMeta
                                label={t("signalsPage.explain.trapState")}
                                value={
                                  explanation.trap_state ??
                                  EMPTY_VALUE
                                }
                              />

                              <DecisionMeta
                                label={t("signalsPage.explain.targetBasis")}
                                value={
                                  explanation.target_basis
                                    ? humanize(explanation.target_basis)
                                    : EMPTY_VALUE
                                }
                              />

                              <DecisionMeta
                                label={t("signalsPage.explain.invalidation")}
                                value={format.price(
                                  explanation.structural_invalidation,
                                  signal.symbol,
                                )}
                              />
                            </div>
                          </div>
                        </details>
                      ) : (
                        <div className="mt-4 rounded-xl border border-[#1d2c45] bg-[#091323] px-3 py-3">
                          <p className="text-[9px] font-bold uppercase tracking-wider text-[#55657d]">
                            {t("signalsPage.explain.details")}
                          </p>

                          <p className="mt-1 text-[10px] leading-4 text-[#8294af]">
                            {t("signalsPage.explain.notRecorded")}
                          </p>

                          {signal.setup_reason && (
                            <p className="mt-2 text-[10px] leading-4 text-[#c8d5e8]">
                              {t("signalsPage.explain.setupReason")}{" "}
                              {signal.setup_reason}
                            </p>
                          )}
                        </div>
                      )}


                      {signal.result &&
                        hasPostTradeDetails && (
                          <details className="group mt-4 overflow-hidden rounded-2xl border border-[#1d2c45] bg-[#091323]">

                            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3">

                              <div>

                                <p
                                  className={`text-[10px] font-bold uppercase tracking-[0.16em] ${postTradeAccent}`}
                                >
                                  {postTradeHeading}
                                </p>

                                <p className="mt-1 text-xs font-semibold text-white">
                                  {postTrade?.title ??
                                    (postTrade?.primary_cause
                                      ? humanize(postTrade.primary_cause)
                                      : t("signalsPage.post.recorded"))}
                                </p>

                              </div>


                              <div className="shrink-0 text-end">

                                {diagnosisLevel && (
                                  <span className="inline-flex rounded-full border border-[#4f8cff]/30 bg-[#4f8cff]/10 px-2.5 py-1 text-[9px] font-bold text-[#4f8cff]">
                                    {fill(t("signalsPage.post.diagnosisData"), {
                                      level: diagnosisLevel,
                                    })}
                                  </span>
                                )}

                                <p className="mt-1 text-[9px] text-[#55657d]">
                                  {t("signalsPage.tapToView")}
                                </p>

                              </div>

                            </summary>


                            <div className="border-t border-[#1d2c45] px-4 py-4">

                              {postTrade ? (
                                <>

                                  {postTrade.primary_cause && (
                                    <div>

                                      <p className="text-[9px] uppercase tracking-wider text-[#55657d]">
                                        {t("signalsPage.post.primaryCause")}
                                      </p>

                                      <p className="mt-1 text-xs font-bold text-white">
                                        {humanize(postTrade.primary_cause)}
                                      </p>

                                    </div>
                                  )}


                                  {postTrade.observations.length > 0 && (
                                    <div className="mt-4">

                                      <p
                                        className={`text-[9px] font-bold uppercase tracking-wider ${postTradeAccent}`}
                                      >
                                        {t("signalsPage.post.observed")}
                                      </p>

                                      <div className="mt-2 space-y-2">

                                        {postTrade.observations.map(
                                          (
                                            observation,
                                            index,
                                          ) => (
                                            <div
                                              key={`post-observation-${signal.id}-${index}`}
                                              className="flex gap-2 rounded-xl bg-[#0c1628] px-3 py-2.5"
                                            >

                                              <CheckCircle2
                                                size={14}
                                                aria-hidden="true"
                                                className="mt-0.5 shrink-0 text-[#4f8cff]"
                                              />

                                              <p className="text-[10px] leading-5 text-[#c8d5e8]">
                                                {observation}
                                              </p>

                                            </div>
                                          ),
                                        )}

                                      </div>

                                    </div>
                                  )}


                                  <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">

                                    <DecisionMeta
                                      label={t("signalsPage.post.exitReason")}
                                      value={
                                        signal.exit_reason ??
                                        postTrade.exit_reason ??
                                        EMPTY_VALUE
                                      }
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.mae")}
                                      value={
                                        maeR === null
                                          ? EMPTY_VALUE
                                          : `${format.number(maeR, 2)}R`
                                      }
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.mfe")}
                                      value={
                                        mfeR === null
                                          ? EMPTY_VALUE
                                          : `${format.number(mfeR, 2)}R`
                                      }
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.targetProgress")}
                                      value={format.percent(
                                        postTrade.max_target_progress_percent,
                                        0,
                                      )}
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.adverseRisk")}
                                      value={format.percent(
                                        postTrade.max_adverse_percent_of_risk,
                                        0,
                                      )}
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.explain.entryQuality")}
                                      value={
                                        postTrade.entry_quality ??
                                        EMPTY_VALUE
                                      }
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.directionQuality")}
                                      value={
                                        postTrade.direction_quality
                                          ? humanize(postTrade.direction_quality)
                                          : EMPTY_VALUE
                                      }
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.slQuality")}
                                      value={
                                        postTrade.sl_quality
                                          ? humanize(postTrade.sl_quality)
                                          : EMPTY_VALUE
                                      }
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.targetQuality")}
                                      value={
                                        postTrade.target_quality
                                          ? humanize(postTrade.target_quality)
                                          : EMPTY_VALUE
                                      }
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.management")}
                                      value={
                                        postTrade.trade_management_quality
                                          ? humanize(postTrade.trade_management_quality)
                                          : EMPTY_VALUE
                                      }
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.diagnosisDataLabel")}
                                      value={diagnosisLevel ?? EMPTY_VALUE}
                                    />

                                    <DecisionMeta
                                      label={t("signalsPage.post.exitPrice")}
                                      value={format.price(
                                        signal.exit_price,
                                        signal.symbol,
                                      )}
                                    />

                                  </div>


                                  {postTrade.ai_lesson && (
                                    <div className="mt-4 rounded-xl border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-3">

                                      <p className="text-[9px] font-bold uppercase tracking-wider text-[#4f8cff]">
                                        {t("signalsPage.post.reviewNote")}
                                      </p>

                                      <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                                        {postTrade.ai_lesson}
                                      </p>

                                    </div>
                                  )}


                                  {postTrade.cautions.length > 0 && (
                                    <div className="mt-4">

                                      <p className="text-[9px] font-bold uppercase tracking-wider text-[#ffad32]">
                                        {t("signalsPage.post.cautions")}
                                      </p>

                                      <div className="mt-2 space-y-2">

                                        {postTrade.cautions.map(
                                          (
                                            caution,
                                            index,
                                          ) => (
                                            <div
                                              key={`post-caution-${signal.id}-${index}`}
                                              className="rounded-xl border border-[#ffad32]/20 bg-[#ffad32]/5 px-3 py-2.5"
                                            >

                                              <p className="text-[10px] leading-5 text-[#c8d5e8]">
                                                {caution}
                                              </p>

                                            </div>
                                          ),
                                        )}

                                      </div>

                                    </div>
                                  )}

                                </>
                              ) : (

                                <div>

                                  <p className="text-[9px] font-bold uppercase tracking-wider text-[#55657d]">
                                    {t("signalsPage.post.summary")}
                                  </p>

                                  <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                                    {recordedPostTradeSummary}
                                  </p>

                                  <p className="mt-2 text-[9px] leading-4 text-[#55657d]">
                                    {t("signalsPage.post.notRecorded")}
                                  </p>

                                </div>

                              )}

                            </div>

                          </details>
                        )}


                      {signal.mt5_position_ticket !== null && (
                        <p className="mt-3 text-[10px] text-[#55657d]">
                          {fill(t("signalsPage.mt5Position"), {
                            ticket: signal.mt5_position_ticket,
                          })}
                        </p>
                      )}

                    </article>
                  );
                },
              )

            )}

          </div>

        </>
      )}

    </section>
  );
}


function SignalsSkeleton({
  label,
}: {
  label: string;
}) {
  return (
    <div
      className="mt-5 space-y-3"
      role="status"
      aria-live="polite"
    >
      <span className="sr-only">
        {label}
      </span>

      <div className="grid grid-cols-2 gap-3">
        {[0, 1, 2, 3].map((item) => (
          <div
            key={item}
            className="h-[92px] animate-pulse rounded-[18px] border border-[#1d2c45] bg-[#0c1628]"
          />
        ))}
      </div>

      {[0, 1].map((item) => (
        <div
          key={item}
          className="h-40 animate-pulse rounded-[20px] border border-[#1d2c45] bg-[#0c1628]"
        />
      ))}
    </div>
  );
}


function ErrorCard({
  title,
  message,
  retryLabel,
  onRetry,
  busy = false,
}: {
  title: string;
  message: string;
  retryLabel: string;
  onRetry: () => void;
  busy?: boolean;
}) {
  return (
    <div
      className="mt-5 rounded-[20px] border border-[#ff5263]/30 bg-[#ff5263]/5 p-5"
      role="alert"
    >
      <div className="flex gap-3">
        <AlertTriangle
          size={20}
          className="mt-0.5 shrink-0 text-[#ff5263]"
        />

        <div className="min-w-0">
          <p className="text-sm font-bold text-[#ff5263]">
            {title}
          </p>

          {message && (
            <p className="mt-1 break-words text-xs text-[#c8d5e8]">
              {message}
            </p>
          )}

          <button
            type="button"
            onClick={onRetry}
            disabled={busy}
            className="mt-3 inline-flex items-center gap-1.5 rounded-full border border-[#ff5263]/40 px-4 py-2 text-xs font-bold text-[#ff5263] disabled:opacity-50"
          >
            <RefreshCw
              size={13}
              className={busy ? "animate-spin" : ""}
            />
            {retryLabel}
          </button>
        </div>
      </div>
    </div>
  );
}


function CountTile({
  icon,
  label,
  value,
  tone,
}: {
  icon: ReactNode;
  label: string;
  value: number;
  tone: string;
}) {
  return (
    <div className="rounded-[18px] border border-[#1d2c45] bg-[#0c1628] p-3">
      {icon}

      <p className="mt-3 text-[9px] uppercase text-[#8294af]">
        {label}
      </p>

      <p className={`mt-1 text-lg font-bold ${tone}`}>
        {value}
      </p>
    </div>
  );
}


function MetaRow({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="flex justify-between gap-3 text-[10px]">
      <span className="shrink-0 text-[#8294af]">
        {label}
      </span>

      <span className="text-end font-semibold text-white">
        {value}
      </span>
    </div>
  );
}


function DecisionMeta({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-xl bg-[#0c1628] p-2.5">
      <p className="text-[8px] uppercase tracking-wide text-[#55657d]">
        {label}
      </p>

      <p className="mt-1 break-words text-[9px] font-semibold leading-4 text-white">
        {value}
      </p>
    </div>
  );
}


function Info({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-xl bg-[#091323] p-2">

      <p className="text-[8px] uppercase text-[#55657d]">
        {label}
      </p>

      <p className="mt-1 truncate text-[10px] font-semibold text-white">
        {value}
      </p>

    </div>
  );
}
