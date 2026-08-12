import MobileHeader from "@/components/layout/MobileHeader";
import SignalsPageClient from "@/components/signals/SignalsPageClient";

export default function SignalsPage() {
  return (
    <main className="min-h-screen bg-[#060d1a] pb-28 text-white">
      <div className="mx-auto min-h-screen w-full max-w-[520px]">
        <MobileHeader />

        <SignalsPageClient />

      </div>
    </main>
  );
}