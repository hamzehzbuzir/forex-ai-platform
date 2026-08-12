import { ShieldCheck } from "lucide-react";

export default function SecurityNotice() {
  return (
    <section className="flex items-start gap-3 rounded-[20px] border border-[#4f8cff]/20 bg-[#4f8cff]/10 p-4">
      <ShieldCheck
        className="mt-0.5 shrink-0 text-[#4f8cff]"
        size={21}
      />

      <div>
        <h2 className="text-sm font-bold text-white">
          Secure trading account connection
        </h2>

        <p className="mt-1 text-xs leading-5 text-[#8294af]">
          ForexAI securely connects to your existing broker account. The
          platform is not a broker and does not hold, receive, or manage your
          trading funds.
        </p>
      </div>
    </section>
  );
}