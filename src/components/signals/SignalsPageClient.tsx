"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";

import {
  Activity,
  BrainCircuit,
  CheckCircle2,
  Clock3,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from "lucide-react";

import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import { apiRequest } from "@/lib/forex-api";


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


function numberText(
  value: number | null,
  digits = 3,
) {
  if (value === null) {
    return "—";
  }

  return value.toLocaleString(undefined, {
    maximumFractionDigits: digits,
  });
}


function scoreText(
  value: number | null,
) {
  if (value === null) {
    return "—";
  }

  const score =
    Math.abs(value) <= 1
      ? value * 100
      : value;

  return `${score.toFixed(1)}%`;
}


function statusClasses(
  status: string,
) {
  const value =
    status.toUpperCase();

  if (
    value === "OPEN" ||
    value === "PLACED" ||
    value === "PARTIAL"
  ) {
    return "border-[#00d9b5]/30 bg-[#00d9b5]/10 text-[#00d9b5]";
  }

  if (value === "CLOSED") {
    return "border-[#4f8cff]/30 bg-[#4f8cff]/10 text-[#4f8cff]";
  }

  if (
    value === "ERROR" ||
    value === "REJECTED"
  ) {
    return "border-[#ff5263]/30 bg-[#ff5263]/10 text-[#ff5263]";
  }

  return "border-[#ffad32]/30 bg-[#ffad32]/10 text-[#ffad32]";
}


export default function SignalsPageClient() {
  const {
    selectedAccount,
  } = useSelectedAccount();

  const [
    data,
    setData,
  ] = useState<RuntimeResponse | null>(
    null,
  );

  const [
    error,
    setError,
  ] = useState("");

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

  const selectedAccountId = selectedAccount?.id;

  const loadSignals =
    useCallback(
      async () => {
        if (!selectedAccountId) {
          setData(null);
          return;
        }

        try {
          setLoading(true);

          const response =
            await apiRequest<RuntimeResponse>(
              `/ai/mt5-accounts/${selectedAccountId}/runtime-decisions`,
            );

          setData(response);
          setError("");
        } catch (caught) {
          setError(
            caught instanceof Error
              ? caught.message
              : "Could not load real AI decisions.",
          );
        } finally {
          setLoading(false);
        }
      },
      [
        selectedAccountId,
      ],
    );


  useEffect(() => {
    void loadSignals();

    const timer =
      window.setInterval(
        () => {
          void loadSignals();
        },
        1000,
      );

    return () => {
      window.clearInterval(
        timer,
      );
    };
  }, [loadSignals]);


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

            (
              filter === "EXECUTED" &&
              executed
            ) ||

            (
              filter === "OPEN" &&
              [
                "OPEN",
                "PLACED",
                "PARTIAL",
              ].includes(
                status,
              )
            ) ||

            (
              filter === "CLOSED" &&
              status === "CLOSED"
            ) ||

            (
              filter === "REJECTED" &&
              [
                "REJECTED",
                "ERROR",
              ].includes(
                status,
              )
            );


          const matchesSearch =
            !query ||

            signal.symbol
              .toLowerCase()
              .includes(
                query,
              ) ||

            signal.strategy
              .toLowerCase()
              .includes(
                query,
              ) ||

            (
              signal.market_regime ??
              ""
            )
              .toLowerCase()
              .includes(
                query,
              );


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


  const counts =
    data?.counts ?? {
      approved: 0,
      rejected: 0,
      executed: 0,
      open: 0,
      closed: 0,
    };


  if (!selectedAccount) {
    return (
      <section className="px-4 py-5">
        <h1 className="text-2xl font-bold text-white">
          AI Signals
        </h1>

        <div className="mt-5 rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-5 text-sm text-[#8294af]">
          Select an MT5 account first.
        </div>
      </section>
    );
  }


  return (
    <section className="px-4 pb-10 pt-5">

      <div className="flex items-start justify-between gap-3">

        <div>
          <div className="flex items-center gap-2">

            <BrainCircuit
              size={24}
              className="text-[#00d9b5]"
            />

            <h1 className="text-2xl font-bold text-white">
              AI Signals
            </h1>

          </div>

          <p className="mt-1 text-sm text-[#8294af]">
            Real decisions from the AI DEMO learning runner.
          </p>
        </div>


        <button
          type="button"
          onClick={() =>
            void loadSignals()
          }
          disabled={loading}
          className="flex h-10 w-10 items-center justify-center rounded-full border border-[#1d2c45] bg-[#0c1628] text-[#00d9b5]"
          aria-label="Refresh"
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
              DEMO Learning Mode
            </p>

            <p className="mt-1 text-[11px] leading-5 text-[#8294af]">
              Live persisted AI decisions and real MT5 execution status.
              Confidence 70% and historical win-rate gates are disabled
              during controlled DEMO learning.
            </p>
          </div>

        </div>

      </div>


      {error && (
        <div className="mt-3 rounded-[16px] border border-[#ff5263]/30 bg-[#ff5263]/5 p-3 text-xs text-[#ff5263]">
          {error}
        </div>
      )}


      <div className="mt-4 grid grid-cols-2 gap-3">

        <div className="rounded-[18px] border border-[#1d2c45] bg-[#0c1628] p-3">
          <CheckCircle2
            size={17}
            className="text-[#00d9b5]"
          />

          <p className="mt-3 text-[9px] uppercase text-[#8294af]">
            Approved
          </p>

          <p className="mt-1 text-lg font-bold text-[#00d9b5]">
            {counts.approved}
          </p>
        </div>


        <div className="rounded-[18px] border border-[#1d2c45] bg-[#0c1628] p-3">
          <Activity
            size={17}
            className="text-[#ffad32]"
          />

          <p className="mt-3 text-[9px] uppercase text-[#8294af]">
            Executed
          </p>

          <p className="mt-1 text-lg font-bold text-[#ffad32]">
            {counts.executed}
          </p>
        </div>


        <div className="rounded-[18px] border border-[#1d2c45] bg-[#0c1628] p-3">
          <Clock3
            size={17}
            className="text-[#4f8cff]"
          />

          <p className="mt-3 text-[9px] uppercase text-[#8294af]">
            Open
          </p>

          <p className="mt-1 text-lg font-bold text-[#4f8cff]">
            {counts.open}
          </p>
        </div>


        <div className="rounded-[18px] border border-[#1d2c45] bg-[#0c1628] p-3">
          <XCircle
            size={17}
            className="text-[#ff5263]"
          />

          <p className="mt-3 text-[9px] uppercase text-[#8294af]">
            Rejected / Error
          </p>

          <p className="mt-1 text-lg font-bold text-[#ff5263]">
            {counts.rejected}
          </p>
        </div>

      </div>


      <div className="mt-4 rounded-[20px] border border-[#1d2c45] bg-[#0c1628] p-3">

        <input
          value={search}
          onChange={(event) =>
            setSearch(
              event.target.value,
            )
          }
          placeholder="Search symbol, strategy, or regime..."
          className="h-10 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-3 text-sm text-white outline-none placeholder:text-[#55657d]"
        />


        <div className="mt-3 flex gap-2 flex-wrap overflow-x-visible">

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
                className={`rounded-full border px-3 py-2 text-[10px] ${
                  filter === item
                    ? "border-[#00d9b5]/50 bg-[#00d9b5]/10 text-[#00d9b5]"
                    : "border-[#1d2c45] text-[#8294af]"
                }`}
              >
                {item}
              </button>
            ),
          )}

        </div>

      </div>


      <div className="mt-5 flex items-center justify-between">

        <p className="text-sm font-bold text-white">
          Real AI decisions
        </p>

        <p className="text-xs text-[#8294af]">
<span className="mr-2 inline-flex items-center gap-1.5 rounded-full border border-[#00d9b5]/25 bg-[#00d9b5]/10 px-2 py-1 text-[9px] font-bold text-[#00d9b5]">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />
              LIVE ? 1s
            </span>
                      {signals.length} records
        </p>

      </div>


      <div className="mt-3 space-y-3">

        {signals.length === 0 ? (

          <div className="rounded-[20px] border border-dashed border-[#1d2c45] bg-[#0c1628] p-8 text-center">

            <BrainCircuit
              size={28}
              className="mx-auto text-[#4f8cff]"
            />

            <p className="mt-3 text-sm font-bold text-white">
              No AI decisions yet
            </p>

            <p className="mt-1 text-xs text-[#8294af]">
              AI is waiting for a valid market setup.
            </p>

          </div>

        ) : (

          signals.map(
            (signal) => {

              const executed =
                signal.mt5_order_ticket !== null ||
                signal.mt5_position_ticket !== null;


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
                  ? "Why This Trade Won"
                  : signal.result === "LOSS"
                    ? "Why This Trade Lost"
                    : "Post-Trade Diagnosis";


              const postTradeAccent =
                signal.result === "WIN"
                  ? "text-[#00d9b5]"
                  : signal.result === "LOSS"
                    ? "text-[#ff5263]"
                    : "text-[#ffad32]";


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
                          {signal.status}
                        </span>

                        {executed && (
                          <span className="rounded-full border border-[#00d9b5]/30 bg-[#00d9b5]/10 px-2 py-0.5 text-[9px] font-bold text-[#00d9b5]">
                            EXECUTED
                          </span>
                        )}

                      </div>


                      <p
                        className={`mt-2 text-sm font-bold ${
                          signal.direction
                            .toUpperCase() ===
                          "LONG"
                            ? "text-[#00d9b5]"
                            : "text-[#ff5263]"
                        }`}
                      >
                        {signal.direction.toUpperCase()}
                      </p>


                      <div className="mt-2 flex flex-wrap items-center gap-2">
                        <span className="inline-flex items-center rounded-lg border border-[#4f8cff]/25 bg-[#4f8cff]/10 px-2.5 py-1 text-[10px] font-semibold capitalize text-[#9bbcff]">
                          <span className="mr-1 text-[#7187a8]">
                            Strategy:
                          </span>

                          {signal.strategy
                            .replaceAll("_", " ")
                            .replace(
                              /\bmacd\b/gi,
                              "MACD",
                            )
                            .replace(
                              /\brsi\b/gi,
                              "RSI",
                            )
                            .replace(
                              /\bema\b/gi,
                              "EMA",
                            )}
                        </span>

                        <span className="inline-flex items-center rounded-lg border border-[#1d2c45] bg-[#091323] px-2.5 py-1 text-[10px] font-bold text-white">
                          {signal.timeframe}
                        </span>
                      </div>

                    </div>


                    {signal.result && (
                      <div className="text-right">

                        <p
                          className={`text-sm font-bold ${
                            signal.result === "WIN"
                              ? "text-[#00d9b5]"
                              : signal.result === "LOSS"
                                ? "text-[#ff5263]"
                                : "text-[#ffad32]"
                          }`}
                        >
                          {signal.result}
                        </p>

                        {signal.net_profit !== null && (
                          <p className="mt-1 text-xs text-white">
                            {signal.net_profit >= 0
                              ? "+"
                              : ""}
                            {signal.net_profit.toFixed(
                              2,
                            )}
                          </p>
                        )}

                      </div>
                    )}

                  </div>


                  <div className="mt-4 grid grid-cols-3 gap-2">

                    <Info
                      label="Entry"
                      value={numberText(
                        signal.entry_price,
                        5,
                      )}
                    />

                    <Info
                      label="SL"
                      value={numberText(
                        signal.stop_loss,
                        5,
                      )}
                    />

                    <Info
                      label="TP"
                      value={numberText(
                        signal.take_profit,
                        5,
                      )}
                    />

                    <Info
                      label="Lot"
                      value={numberText(
                        signal.lot_size,
                        2,
                      )}
                    />

                    <Info
                      label="R:R"
                      value={numberText(
                        signal.risk_reward,
                        2,
                      )}
                    />

                    <Info
                      label="Risk"
                      value={
                        signal.risk_percent === null
                          ? "—"
                          : `${signal.risk_percent.toFixed(
                              3,
                            )}%`
                      }
                    />

                  </div>


                  <div className="mt-3 rounded-xl bg-[#091323] p-3">

                    <div className="flex justify-between gap-3 text-[10px]">

                      <span className="text-[#8294af]">
                        Strategy raw score
                      </span>

                      <span className="font-bold text-[#4f8cff]">
                        {scoreText(
                          signal.strategy_raw_score,
                        )}
                      </span>

                    </div>


                    <div className="mt-2 flex justify-between gap-3 text-[10px]">

                      <span className="text-[#8294af]">
                        Market regime
                      </span>

                      <span className="font-semibold text-white">
                        {signal.market_regime ?? "—"}
                      </span>

                    </div>


                    <div className="mt-2 flex justify-between gap-3 text-[10px]">

                      <span className="text-[#8294af]">
                        Session
                      </span>

                      <span className="font-semibold text-white">
                        {signal.session ?? "—"}
                      </span>

                    </div>

                  </div>


                  {signal.explanation ? (
                    <details className="group mt-4 overflow-hidden rounded-2xl border border-[#1d2c45] bg-[#091323]">
                      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3">
                        <div>
                          <p
                            className={`text-[10px] font-bold uppercase tracking-[0.16em] ${
                              signal.explanation.decision_type ===
                              "REJECTED"
                                ? "text-[#ff5263]"
                                : "text-[#00d9b5]"
                            }`}
                          >
                            {signal.explanation.decision_type ===
                            "REJECTED"
                              ? "Why AI Rejected"
                              : "Why AI Entered"}
                          </p>

                          <p className="mt-1 text-xs font-semibold text-white">
                            {signal.explanation.title ??
                              signal.explanation.reason_code ??
                              "AI decision details"}
                          </p>
                        </div>

                        <div className="text-right">
                          {signal.explanation.ai_action && (
                            <span
                              className={`inline-flex rounded-full border px-2.5 py-1 text-[9px] font-bold ${
                                signal.explanation.decision_type ===
                                "REJECTED"
                                  ? "border-[#ff5263]/30 bg-[#ff5263]/10 text-[#ff5263]"
                                  : "border-[#00d9b5]/30 bg-[#00d9b5]/10 text-[#00d9b5]"
                              }`}
                            >
                              {signal.explanation.ai_action.replaceAll(
                                "_",
                                " ",
                              )}
                            </span>
                          )}

                          <p className="mt-1 text-[9px] text-[#55657d]">
                            Tap to view
                          </p>
                        </div>
                      </summary>


                      <div className="border-t border-[#1d2c45] px-4 py-4">
                        {signal.explanation.reason_code && (
                          <div className="mb-4">
                            <p className="text-[9px] uppercase tracking-wider text-[#55657d]">
                              Decision reason
                            </p>

                            <p className="mt-1 text-xs font-bold text-white">
                              {signal.explanation.reason_code.replaceAll(
                                "_",
                                " ",
                              )}
                            </p>
                          </div>
                        )}


                        {signal.explanation.passed_checks.length >
                          0 && (
                          <div>
                            <p className="text-[9px] font-bold uppercase tracking-wider text-[#00d9b5]">
                              Passed checks
                            </p>

                            <div className="mt-2 space-y-2">
                              {signal.explanation.passed_checks.map(
                                (check, index) => (
                                  <div
                                    key={`passed-${signal.id}-${index}`}
                                    className="flex items-start gap-2 rounded-xl bg-[#00d9b5]/5 px-3 py-2"
                                  >
                                    <span className="mt-[1px] text-xs font-bold text-[#00d9b5]">
                                      ?
                                    </span>

                                    <p className="text-[10px] leading-4 text-[#c8d5e8]">
                                      {check}
                                    </p>
                                  </div>
                                ),
                              )}
                            </div>
                          </div>
                        )}


                        {signal.explanation.failed_checks.length >
                          0 && (
                          <div className="mt-4">
                            <p className="text-[9px] font-bold uppercase tracking-wider text-[#ff5263]">
                              Failed checks
                            </p>

                            <div className="mt-2 space-y-2">
                              {signal.explanation.failed_checks.map(
                                (check, index) => (
                                  <div
                                    key={`failed-${signal.id}-${index}`}
                                    className="flex items-start gap-2 rounded-xl bg-[#ff5263]/5 px-3 py-2"
                                  >
                                    <span className="mt-[1px] text-xs font-bold text-[#ff5263]">
                                      ?
                                    </span>

                                    <p className="text-[10px] leading-4 text-[#c8d5e8]">
                                      {check}
                                    </p>
                                  </div>
                                ),
                              )}
                            </div>
                          </div>
                        )}


                        {signal.explanation.waiting_for && (
                          <div className="mt-4 rounded-xl border border-[#ffad32]/20 bg-[#ffad32]/5 p-3">
                            <p className="text-[9px] font-bold uppercase tracking-wider text-[#ffad32]">
                              What AI is waiting for
                            </p>

                            <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                              {signal.explanation.waiting_for}
                            </p>
                          </div>
                        )}


                        {signal.explanation.entry_reason && (
                          <div className="mt-4">
                            <p className="text-[9px] uppercase tracking-wider text-[#55657d]">
                              Entry reason
                            </p>

                            <p className="mt-1 text-[10px] leading-5 text-white">
                              {signal.explanation.entry_reason}
                            </p>
                          </div>
                        )}


                        {(signal.explanation.sl_reason ||
                          signal.explanation.tp_reason) && (
                          <div className="mt-4 grid gap-2 sm:grid-cols-2">
                            {signal.explanation.sl_reason && (
                              <div className="rounded-xl border border-[#1d2c45] bg-[#0c1628] p-3">
                                <p className="text-[9px] font-bold uppercase tracking-wider text-[#ff5263]">
                                  SL reason
                                </p>

                                <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                                  {signal.explanation.sl_reason}
                                </p>
                              </div>
                            )}

                            {signal.explanation.tp_reason && (
                              <div className="rounded-xl border border-[#1d2c45] bg-[#0c1628] p-3">
                                <p className="text-[9px] font-bold uppercase tracking-wider text-[#00d9b5]">
                                  TP reason
                                </p>

                                <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                                  {signal.explanation.tp_reason}
                                </p>
                              </div>
                            )}
                          </div>
                        )}


                        <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                          <DecisionMeta
                            label="Entry quality"
                            value={
                              signal.explanation.entry_quality ??
                              "?"
                            }
                          />

                          <DecisionMeta
                            label="Trap state"
                            value={
                              signal.explanation.trap_state ??
                              "?"
                            }
                          />

                          <DecisionMeta
                            label="Target basis"
                            value={
                              signal.explanation.target_basis
                                ? signal.explanation.target_basis.replaceAll(
                                    "_",
                                    " ",
                                  )
                                : "?"
                            }
                          />

                          <DecisionMeta
                            label="Invalidation"
                            value={
                              signal.explanation
                                .structural_invalidation === null
                                ? "?"
                                : numberText(
                                    signal.explanation
                                      .structural_invalidation,
                                    5,
                                  )
                            }
                          />
                        </div>
                      </div>
                    </details>
                  ) : (
                    <div className="mt-4 rounded-xl border border-[#1d2c45] bg-[#091323] px-3 py-3">
                      <p className="text-[9px] font-bold uppercase tracking-wider text-[#55657d]">
                        AI Decision Details
                      </p>

                      <p className="mt-1 text-[10px] leading-4 text-[#8294af]">
                        Detailed AI explanation was not recorded
                        for this historical decision.
                      </p>

                      {signal.setup_reason && (
                        <p className="mt-2 text-[10px] leading-4 text-[#c8d5e8]">
                          Recorded setup reason:{" "}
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
                                postTrade?.primary_cause?.replaceAll(
                                  "_",
                                  " ",
                                ) ??
                                "Recorded post-trade analysis"}
                            </p>

                          </div>


                          <div className="text-right">

                            {postTrade?.diagnostic_confidence && (
                              <span className="inline-flex rounded-full border border-[#4f8cff]/30 bg-[#4f8cff]/10 px-2.5 py-1 text-[9px] font-bold text-[#4f8cff]">
                                {postTrade.diagnostic_confidence} CONFIDENCE
                              </span>
                            )}

                            <p className="mt-1 text-[9px] text-[#55657d]">
                              Tap to view
                            </p>

                          </div>

                        </summary>


                        <div className="border-t border-[#1d2c45] px-4 py-4">

                          {postTrade ? (
                            <>

                              {postTrade.primary_cause && (
                                <div>

                                  <p className="text-[9px] uppercase tracking-wider text-[#55657d]">
                                    Primary cause
                                  </p>

                                  <p className="mt-1 text-xs font-bold text-white">
                                    {postTrade.primary_cause.replaceAll(
                                      "_",
                                      " ",
                                    )}
                                  </p>

                                </div>
                              )}


                              {postTrade.observations.length > 0 && (
                                <div className="mt-4">

                                  <p
                                    className={`text-[9px] font-bold uppercase tracking-wider ${postTradeAccent}`}
                                  >
                                    Observed trade behavior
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
                                  label="Exit reason"
                                  value={
                                    signal.exit_reason ??
                                    postTrade.exit_reason ??
                                    "?"
                                  }
                                />


                                <DecisionMeta
                                  label="MAE"
                                  value={
                                    signal.mae !== null
                                      ? `${signal.mae.toFixed(
                                          2,
                                        )}R`
                                      : postTrade.mae_r !== null
                                        ? `${postTrade.mae_r.toFixed(
                                            2,
                                          )}R`
                                        : "?"
                                  }
                                />


                                <DecisionMeta
                                  label="MFE"
                                  value={
                                    signal.mfe !== null
                                      ? `${signal.mfe.toFixed(
                                          2,
                                        )}R`
                                      : postTrade.mfe_r !== null
                                        ? `${postTrade.mfe_r.toFixed(
                                            2,
                                          )}R`
                                        : "?"
                                  }
                                />


                                <DecisionMeta
                                  label="Target progress"
                                  value={
                                    postTrade.max_target_progress_percent !==
                                    null
                                      ? `${postTrade.max_target_progress_percent.toFixed(
                                          0,
                                        )}%`
                                      : "?"
                                  }
                                />


                                <DecisionMeta
                                  label="Adverse risk"
                                  value={
                                    postTrade.max_adverse_percent_of_risk !==
                                    null
                                      ? `${postTrade.max_adverse_percent_of_risk.toFixed(
                                          0,
                                        )}%`
                                      : "?"
                                  }
                                />


                                <DecisionMeta
                                  label="Entry quality"
                                  value={
                                    postTrade.entry_quality ??
                                    "?"
                                  }
                                />


                                <DecisionMeta
                                  label="Direction quality"
                                  value={
                                    postTrade.direction_quality
                                      ? postTrade.direction_quality.replaceAll(
                                          "_",
                                          " ",
                                        )
                                      : "?"
                                  }
                                />


                                <DecisionMeta
                                  label="SL quality"
                                  value={
                                    postTrade.sl_quality
                                      ? postTrade.sl_quality.replaceAll(
                                          "_",
                                          " ",
                                        )
                                      : "?"
                                  }
                                />


                                <DecisionMeta
                                  label="Target quality"
                                  value={
                                    postTrade.target_quality
                                      ? postTrade.target_quality.replaceAll(
                                          "_",
                                          " ",
                                        )
                                      : "?"
                                  }
                                />


                                <DecisionMeta
                                  label="Trade management"
                                  value={
                                    postTrade.trade_management_quality
                                      ? postTrade.trade_management_quality.replaceAll(
                                          "_",
                                          " ",
                                        )
                                      : "?"
                                  }
                                />


                                <DecisionMeta
                                  label="Diagnosis confidence"
                                  value={
                                    postTrade.diagnostic_confidence ??
                                    "?"
                                  }
                                />


                                <DecisionMeta
                                  label="Exit price"
                                  value={
                                    signal.exit_price === null
                                      ? "?"
                                      : numberText(
                                          signal.exit_price,
                                          5,
                                        )
                                  }
                                />

                              </div>


                              {postTrade.ai_lesson && (
                                <div className="mt-4 rounded-xl border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-3">

                                  <p className="text-[9px] font-bold uppercase tracking-wider text-[#4f8cff]">
                                    AI Lesson
                                  </p>

                                  <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                                    {postTrade.ai_lesson}
                                  </p>

                                </div>
                              )}


                              {postTrade.cautions.length > 0 && (
                                <div className="mt-4">

                                  <p className="text-[9px] font-bold uppercase tracking-wider text-[#ffad32]">
                                    Diagnostic cautions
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
                                Recorded post-trade summary
                              </p>

                              <p className="mt-2 text-[10px] leading-5 text-[#c8d5e8]">
                                {recordedPostTradeSummary}
                              </p>

                              <p className="mt-2 text-[9px] leading-4 text-[#55657d]">
                                Detailed diagnosis was not recorded for this trade.
                              </p>

                            </div>

                          )}

                        </div>

                      </details>
                    )}


                  {signal.mt5_position_ticket !== null && (
                    <p className="mt-3 text-[10px] text-[#55657d]">
                      MT5 Position:{" "}
                      {signal.mt5_position_ticket}
                    </p>
                  )}

                </article>
              );
            },
          )

        )}

      </div>

    </section>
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
