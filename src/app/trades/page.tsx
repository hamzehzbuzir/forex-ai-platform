import MobileHeader from "@/components/layout/MobileHeader";
import TradesPageClient from "@/components/trades/TradesPageClient";

export default function TradesPage() {
  return (
    <main className="min-h-screen bg-[#060d1a] pb-28 text-white">
      <div className="mx-auto min-h-screen w-full max-w-[520px]">
        <MobileHeader />

        <TradesPageClient />

      </div>
    </main>
  );
}