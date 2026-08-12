import Mt5AccountsPageClient from "@/components/profile/Mt5AccountsPageClient";

export default function Mt5AccountsPage() {
  return (
    <main className="min-h-screen bg-[#060d1a] px-4 py-6 text-white">
      <div className="mx-auto w-full max-w-[520px]">
        <Mt5AccountsPageClient />
      </div>
    </main>
  );
}
