"use client";

import { useRouter } from "next/navigation";
import { ArrowLeft } from "lucide-react";

export default function ProfilePageHeader({
  title,
  subtitle,
}: {
  title: string;
  subtitle: string;
}) {
  const router = useRouter();

  return (
    <div className="flex items-center gap-3">
      <button
        type="button"
        aria-label="Go back"
        onClick={() => router.back()}
        className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#1d2c45] bg-[#0c1628] text-[#8294af] transition hover:border-[#4f8cff]/50 hover:text-white"
      >
        <ArrowLeft size={19} />
      </button>
      <div className="min-w-0">
        <h1 className="truncate text-xl font-bold text-white">{title}</h1>
        <p className="mt-0.5 text-xs leading-5 text-[#8294af]">{subtitle}</p>
      </div>
    </div>
  );
}
