import MobileHeader from "@/components/layout/MobileHeader";
import SettingsPageClient from "@/components/settings/SettingsPageClient";

export default function SettingsPage() {
  return (
    <main className="min-h-screen bg-[#060d1a] pb-28 text-white">
      <div className="mx-auto min-h-screen w-full max-w-[520px]">
        <MobileHeader />

        <SettingsPageClient />
      </div>
    </main>
  );
}
