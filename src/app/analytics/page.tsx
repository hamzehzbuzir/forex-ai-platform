import AnalyticsPageClient from "@/components/analytics/AnalyticsPageClient";
import MobileHeader from "@/components/layout/MobileHeader";

export default function AnalyticsPage() {
  return (
    <main className="min-h-screen bg-[#060d1a] pb-28 text-white">
      <div className="mx-auto min-h-screen w-full max-w-[520px]">
        <MobileHeader />

        <AnalyticsPageClient />

      </div>
    </main>
  );
}