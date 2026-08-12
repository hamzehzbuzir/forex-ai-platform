"use client";
import EquityChart from "@/components/charts/EquityChart";
import AiActivity from "@/components/dashboard/AiActivity";
import DashboardHeader from "@/components/dashboard/DashboardHeader";
import MetricsGrid from "@/components/dashboard/MetricsGrid";
import OpenPositions from "@/components/dashboard/OpenPositions";
import SecurityNotice from "@/components/dashboard/SecurityNotice";
import MobileHeader from "@/components/layout/MobileHeader";
export default function DashboardPage() {
  return (
    <main className="min-h-screen bg-[#050d1b] text-white">
      <div className="mx-auto min-h-screen w-full max-w-[520px] border-x border-[#14233a] bg-[#050d1b] pb-28">
        <MobileHeader />

        <div className="space-y-5 px-4 pb-6 pt-5">
          <DashboardHeader />

          <MetricsGrid />

          <EquityChart />

          <OpenPositions />

          <AiActivity />

          <SecurityNotice />
        </div>

      </div>
    </main>
  );
}