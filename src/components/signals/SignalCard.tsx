"use client";

import { useState } from "react";

import {
  AlertTriangle,
  BrainCircuit,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  CircleX,
  Clock3,
  Pause,
  ShieldCheck,
  ShieldX,
  Target,
  TrendingDown,
  TrendingUp,
} from "lucide-react";

import type { AiSignal } from "@/types/signal";

type SignalCardProps = {
  signal: AiSignal;
};

function formatSignalDate(date: string) {
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(date));
}

function DirectionIcon({
  direction,
}: {
  direction: AiSignal["direction"];
}) {
  if (direction === "BUY") {
    return <TrendingUp size={21} />;
  }

  if (direction === "SELL") {
    return <TrendingDown size={21} />;
  }

  return <Pause size={21} />;
}

export default function SignalCard({
  signal,
}: SignalCardProps) {
  const [showDetails, setShowDetails] = useState(false);

  const isApproved = signal.decision === "APPROVED";

  const directionColor =
    signal.direction === "BUY"
      ? "text-[#00d9b5]"
      : signal.direction === "SELL"
        ? "text-[#ff5263]"
        : "text-[#ffad32]";

  const directionBackground =
    signal.direction === "BUY"
      ? "bg-[#00d9b5]/10"
      : signal.direction === "SELL"
        ? "bg-[#ff5263]/10"
        : "bg-[#ffad32]/10";

  const executionStyle = {
    EXECUTED:
      "border-[#00d9b5]/30 bg-[#00d9b5]/10 text-[#00d9b5]",
    PENDING:
      "border-[#ffad32]/30 bg-[#ffad32]/10 text-[#ffad32]",
    NOT_EXECUTED:
      "border-[#8294af]/30 bg-[#8294af]/10 text-[#8294af]",
  }[signal.executionStatus];

  const passedChecks = signal.riskChecks.filter(
    (check) => check.passed,
  ).length;

  return (
    <article className="overflow-hidden rounded-[22px] border border-[#1d2c45] bg-[#0c1628]">
      <div className="p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <span
              className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl ${directionBackground} ${directionColor}`}
            >
              <DirectionIcon direction={signal.direction} />
            </span>

            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-bold text-white">
                  {signal.symbol}
                </h2>

                <span
                  className={`rounded-full border px-2 py-1 text-[9px] font-bold ${
                    isApproved
                      ? "border-[#00d9b5]/30 bg-[#00d9b5]/10 text-[#00d9b5]"
                      : "border-[#ff5263]/30 bg-[#ff5263]/10 text-[#ff5263]"
                  }`}
                >
                  {signal.decision}
                </span>
              </div>

              <p
                className={`mt-1.5 text-xs font-bold ${directionColor}`}
              >
                {signal.direction}
              </p>
            </div>
          </div>

          <span
            className={`rounded-full border px-2.5 py-1.5 text-[9px] font-bold ${executionStyle}`}
          >
            {signal.executionStatus.replace("_", " ")}
          </span>
        </div>

        <div className="mt-4 rounded-2xl border border-[#1d2c45] bg-[#091323] p-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <BrainCircuit
                size={16}
                className="text-[#00d9b5]"
              />
              <p className="text-xs font-semibold text-white">
                AI confidence score
              </p>
            </div>

            <span
              className={`text-lg font-bold ${
                signal.confidence >= 70
                  ? "text-[#00d9b5]"
                  : "text-[#ff5263]"
              }`}
            >
              {signal.confidence}%
            </span>
          </div>

          <div className="mt-3 h-2 overflow-hidden rounded-full bg-[#1d2c45]">
            <div
              className={`h-full rounded-full ${
                signal.confidence >= 70
                  ? "bg-[#00d9b5]"
                  : "bg-[#ff5263]"
              }`}
              style={{
                width: `${Math.min(signal.confidence, 100)}%`,
              }}
            />
          </div>

          <div className="mt-2 flex justify-between text-[9px] text-[#8294af]">
            <span>0%</span>
            <span className="text-[#ffad32]">
              Minimum: 70%
            </span>
            <span>100%</span>
          </div>

          <p className="mt-2 text-[10px] leading-4 text-[#8294af]">
            Confidence measures signal agreement. It does not
            guarantee a winning trade or a specific win rate.
          </p>
        </div>

        {signal.entryPrice !== undefined && (
          <div className="mt-3 grid grid-cols-2 gap-2">
            <div className="rounded-xl bg-[#091323] p-3">
              <p className="text-[9px] uppercase text-[#8294af]">
                Latest price
              </p>
              <p className="mt-1 text-sm font-semibold">
                {signal.entryPrice}
              </p>
            </div>

            <div className="rounded-xl bg-[#091323] p-3">
              <p className="text-[9px] uppercase text-[#8294af]">
                Risk / reward
              </p>
              <p className="mt-1 text-sm font-semibold text-[#4f8cff]">
                {signal.riskRewardRatio
                  ? `1 : ${signal.riskRewardRatio}`
                  : "Not calculated"}
              </p>
            </div>

            <div className="rounded-xl bg-[#091323] p-3">
              <div className="flex items-center gap-1.5 text-[#ff5263]">
                <ShieldX size={13} />
                <p className="text-[9px] uppercase">
                  Stop loss
                </p>
              </div>
              <p className="mt-1 text-sm font-semibold">
                {signal.stopLoss ?? "Not set"}
              </p>
            </div>

            <div className="rounded-xl bg-[#091323] p-3">
              <div className="flex items-center gap-1.5 text-[#00d9b5]">
                <Target size={13} />
                <p className="text-[9px] uppercase">
                  Take profit
                </p>
              </div>
              <p className="mt-1 text-sm font-semibold">
                {signal.takeProfit ?? "Not set"}
              </p>
            </div>
          </div>
        )}

        <div className="mt-3 grid grid-cols-2 gap-2">
          <div className="rounded-xl border border-[#1d2c45] bg-[#091323] p-3">
            <p className="text-[9px] uppercase text-[#8294af]">
              Strategy
            </p>
            <p className="mt-1 truncate text-xs font-semibold text-[#4f8cff]">
              {signal.strategy}
            </p>
          </div>

          <div className="rounded-xl border border-[#1d2c45] bg-[#091323] p-3">
            <p className="text-[9px] uppercase text-[#8294af]">
              Data source
            </p>
            <p className="mt-1 truncate text-xs font-semibold">
              {signal.marketSession}
            </p>
          </div>
        </div>

        <div className="mt-3 flex items-center justify-between rounded-xl border border-[#1d2c45] bg-[#091323] p-3">
          <div className="flex items-center gap-2">
            {passedChecks === signal.riskChecks.length ? (
              <ShieldCheck
                size={17}
                className="text-[#00d9b5]"
              />
            ) : (
              <ShieldX
                size={17}
                className="text-[#ff5263]"
              />
            )}

            <div>
              <p className="text-xs font-semibold">
                Safety checks
              </p>
              <p className="mt-0.5 text-[10px] text-[#8294af]">
                {passedChecks} of {signal.riskChecks.length} passed
              </p>
            </div>
          </div>

          <span
            className={`text-xs font-bold ${
              passedChecks === signal.riskChecks.length
                ? "text-[#00d9b5]"
                : "text-[#ff5263]"
            }`}
          >
            {passedChecks}/{signal.riskChecks.length}
          </span>
        </div>

        <div className="mt-4 flex items-center justify-between border-t border-[#1d2c45] pt-4">
          <div className="flex min-w-0 items-center gap-2 text-[#8294af]">
            <Clock3 size={14} />
            <span className="truncate text-[10px]">
              {formatSignalDate(signal.createdAt)}
            </span>
          </div>

          <button
            type="button"
            onClick={() =>
              setShowDetails((current) => !current)
            }
            className="ml-3 flex shrink-0 items-center gap-1 text-xs font-semibold text-[#4f8cff]"
          >
            {showDetails ? "Hide details" : "View details"}
            {showDetails ? (
              <ChevronUp size={15} />
            ) : (
              <ChevronDown size={15} />
            )}
          </button>
        </div>
      </div>

      {showDetails && (
        <div className="border-t border-[#1d2c45] bg-[#091323] p-4">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wide text-[#8294af]">
              Market regime
            </p>
            <p className="mt-1 text-sm font-semibold">
              {signal.marketRegime}
            </p>
          </div>

          <div className="mt-4">
            <p className="text-[10px] font-semibold uppercase tracking-wide text-[#8294af]">
              AI analysis
            </p>
            <div className="mt-2 space-y-2">
              {signal.reasons.map((reason) => (
                <div
                  key={reason}
                  className="flex items-start gap-2 text-xs leading-5 text-[#b7c3d4]"
                >
                  <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#00d9b5]" />
                  <span>{reason}</span>
                </div>
              ))}
            </div>
          </div>

          {signal.rejectionReasons.length > 0 && (
            <div className="mt-4 rounded-2xl border border-[#ff5263]/25 bg-[#ff5263]/5 p-3">
              <p className="text-[10px] font-semibold uppercase tracking-wide text-[#ff5263]">
                Why this signal was rejected
              </p>
              <div className="mt-2 space-y-2">
                {signal.rejectionReasons.map((reason) => (
                  <div
                    key={reason}
                    className="flex items-start gap-2 text-xs leading-5 text-[#d9b5ba]"
                  >
                    <CircleX
                      size={14}
                      className="mt-0.5 shrink-0 text-[#ff5263]"
                    />
                    <span>{reason}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {signal.warnings && signal.warnings.length > 0 && (
            <div className="mt-4 rounded-2xl border border-[#ffad32]/25 bg-[#ffad32]/5 p-3">
              <p className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-wide text-[#ffad32]">
                <AlertTriangle size={14} />
                Safety warnings
              </p>
              <div className="mt-2 space-y-2">
                {signal.warnings.map((warning) => (
                  <div
                    key={warning}
                    className="flex items-start gap-2 text-xs leading-5 text-[#d9c9a8]"
                  >
                    <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#ffad32]" />
                    <span>{warning}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="mt-4">
            <p className="text-[10px] font-semibold uppercase tracking-wide text-[#8294af]">
              Safety checks
            </p>
            <div className="mt-2 space-y-2">
              {signal.riskChecks.map((check) => (
                <div
                  key={check.id}
                  className="rounded-xl border border-[#1d2c45] bg-[#0c1628] p-3"
                >
                  <div className="flex items-center gap-2">
                    {check.passed ? (
                      <CheckCircle2
                        size={15}
                        className="text-[#00d9b5]"
                      />
                    ) : (
                      <CircleX
                        size={15}
                        className="text-[#ff5263]"
                      />
                    )}
                    <p className="text-xs font-semibold">
                      {check.label}
                    </p>
                  </div>
                  <p className="mt-1.5 pl-[23px] text-[10px] leading-4 text-[#8294af]">
                    {check.details}
                  </p>
                </div>
              ))}
            </div>
          </div>

          <div className="mt-4 rounded-xl border border-[#1d2c45] bg-[#0c1628] p-3">
            <p className="text-[9px] uppercase text-[#8294af]">
              Engine version
            </p>
            <p className="mt-1 text-xs font-semibold">
              {signal.modelVersion}
            </p>
          </div>
        </div>
      )}
    </article>
  );
}
