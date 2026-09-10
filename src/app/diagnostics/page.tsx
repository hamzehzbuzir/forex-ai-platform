import MobileHeader from "@/components/layout/MobileHeader";
import SignalEvaluationsClient from "@/components/diagnostics/SignalEvaluationsClient";

export default function DiagnosticsPage() {
  return (
    <main className="min-h-screen bg-[#060d1a] pb-28 text-white">
      <div className="mx-auto min-h-screen w-full max-w-[520px]">
        <MobileHeader />

        <SignalEvaluationsClient />

      </div>
    </main>
  );
}
