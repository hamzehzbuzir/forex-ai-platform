import type { Metadata } from "next";

import LegalPageClient from "@/components/profile/LegalPageClient";

export const metadata: Metadata = {
  title: "Terms, privacy and risk notice",
  description:
    "Draft terms of use, privacy notice and trading-risk warning for the ForexAI private preview.",
};

// Public: listed in AuthGate's PUBLIC_ROUTES so visitors can read what they
// accept before registering.
export default function PublicLegalPage() {
  return (
    <main className="min-h-screen bg-[#060d1a] px-4 py-6 text-white">
      <div className="mx-auto w-full max-w-[520px]">
        <LegalPageClient variant="public" />
      </div>
    </main>
  );
}
