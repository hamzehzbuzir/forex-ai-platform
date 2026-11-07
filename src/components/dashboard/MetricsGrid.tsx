"use client";

import { useLocalization } from "@/components/providers/localization-provider";

import type { ReactNode } from "react";

import {
  Activity,
  CircleDollarSign,
  ListChecks,
  TrendingDown,
  TrendingUp,
  WalletCards,
} from "lucide-react";

import { useSelectedAccount } from "@/components/providers/selected-account-provider";
import {
  formatSyncTime,
  getAccountFreshness,
  useNow,
} from "@/lib/freshness";

type Tone =
  | "profit"
  | "loss"
  | "warning"
  | "blue";

function toneClass(tone: Tone) {
  const styles: Record<Tone, string> = {
    profit: "text-[#00d9b5]",
    loss: "text-[#ff5263]",
    warning: "text-[#ffad32]",
    blue: "text-[#4f8cff]",
  };

  return styles[tone];
}

function formatMoney(
  value: number | null,
  currency: string | null,
) {
  if (value === null) return "—";

  try {
    if (currency) {
      return new Intl.NumberFormat(undefined, {
        style: "currency",
        currency,
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(value);
    }
  } catch {
    // Fall back to plain numeric formatting.
  }

  return new Intl.NumberFormat(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

function formatCount(value: number | null) {
  return value === null ? "—" : String(value);
}

function MetricCard({
  title,
  value,
  description,
  descriptionClass = "text-[#8294af]",
  tone,
  icon,
}: {
  title: string;
  value: string;
  description: string;
  descriptionClass?: string;
  tone: Tone;
  icon: ReactNode;
}) {
  const color = toneClass(tone);

  return (
    <article className="rounded-[20px] border border-[#1d2c45] bg-[#0c1628]/95 p-4 shadow-[0_18px_50px_rgba(0,0,0,0.22)]">
      <div className="mb-3 flex items-center justify-between gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-[#8294af]">
          {title}
        </p>

        <span className={color}>
          {icon}
        </span>
      </div>

      <p className={`text-2xl font-bold tracking-tight ${color}`}>
        {value}
      </p>

      <p className={`mt-1 text-xs leading-5 ${descriptionClass}`}>
        {description}
      </p>
    </article>
  );
}

export default function MetricsGrid() {
  const { selectedAccount } = useSelectedAccount();
  const { t, locale } = useLocalization();
  const now = useNow();

  const currency =
    selectedAccount?.currency ?? null;

  const profit =
    selectedAccount?.profit ?? null;

  const profitTone: Tone =
    profit === null
      ? "blue"
      : profit > 0
        ? "profit"
        : profit < 0
          ? "loss"
          : "blue";

  // Balance, equity and floating P/L are a stored MT5 snapshot, not a live
  // feed, so say when it was taken and turn the line amber once it is old.
  const syncTime = formatSyncTime(
    selectedAccount?.last_synced_at ?? null,
    locale,
    now,
  );

  const snapshotDescription = syncTime
    ? t("status.asOf").replace("{time}", syncTime)
    : t("status.noSnapshot");

  const snapshotDescriptionClass =
    selectedAccount &&
    getAccountFreshness(selectedAccount, now) !== "live"
      ? "text-[#ffad32]"
      : "text-[#8294af]";

  return (
    <section className="grid grid-cols-2 gap-3">
      <MetricCard
        title={t("metrics.floatingPl")}
        value={formatMoney(
          selectedAccount?.profit ?? null,
          currency,
        )}
        description={snapshotDescription}
        descriptionClass={snapshotDescriptionClass}
        tone={profitTone}
        icon={
          profit !== null && profit < 0
            ? <TrendingDown size={17} />
            : <TrendingUp size={17} />
        }
      />

      <MetricCard
        title={t("metrics.balance")}
        value={formatMoney(
          selectedAccount?.balance ?? null,
          currency,
        )}
        description={snapshotDescription}
        descriptionClass={snapshotDescriptionClass}
        tone="blue"
        icon={<CircleDollarSign size={17} />}
      />

      <MetricCard
        title={t("dashboard.equity")}
        value={formatMoney(
          selectedAccount?.equity ?? null,
          currency,
        )}
        description={snapshotDescription}
        descriptionClass={snapshotDescriptionClass}
        tone="profit"
        icon={<WalletCards size={17} />}
      />

      <MetricCard
        title={t("metrics.freeMargin")}
        value={formatMoney(
          selectedAccount?.margin_free ?? null,
          currency,
        )}
        description={t("metrics.freeMarginDesc")}
        tone="blue"
        icon={<Activity size={17} />}
      />

      <MetricCard
        title={t("metrics.openPositions")}
        value={formatCount(
          selectedAccount?.positions_count ?? null,
        )}
        description={t("metrics.snapshotCount")}
        tone="blue"
        icon={<CircleDollarSign size={17} />}
      />

      <MetricCard
        title={t("metrics.pendingOrders")}
        value={formatCount(
          selectedAccount?.orders_count ?? null,
        )}
        description={t("metrics.snapshotCount")}
        tone="warning"
        icon={<ListChecks size={17} />}
      />
    </section>
  );
}
