import Link from "next/link";
import { ArrowLeft, MailWarning, ShieldCheck } from "lucide-react";

export default function ForgotPasswordPage() {
  return (
    <main className="min-h-screen bg-[#060d1a] px-4 py-8 text-white">
      <div className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -right-28 -top-28 h-72 w-72 rounded-full bg-[#00d9b5]/10 blur-[100px]" />
        <div className="absolute -bottom-32 -left-28 h-80 w-80 rounded-full bg-[#4f8cff]/10 blur-[110px]" />
      </div>

      <div className="relative mx-auto flex min-h-[calc(100vh-4rem)] w-full max-w-[440px] items-center">
        <section className="w-full text-center" aria-labelledby="recovery-title">
          <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-[#ffad32]/25 bg-[#ffad32]/10 text-[#ffad32]">
            <MailWarning size={27} />
          </span>

          <h1 id="recovery-title" className="mt-6 text-2xl font-extrabold">
            Password recovery
          </h1>
          <p className="mt-3 text-sm leading-6 text-[#8294af]">
            Automated recovery email is not enabled in this demo yet. No email
            or password information has been collected.
          </p>

          <div className="mt-6 flex items-start gap-3 rounded-xl border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4 text-left">
            <ShieldCheck size={18} className="mt-0.5 shrink-0 text-[#4f8cff]" />
            <p className="text-xs leading-5 text-[#a8b5c8]">
              For account access, contact the platform administrator. Secure
              token-based recovery will be activated after the email service is
              configured for production.
            </p>
          </div>

          <Link
            href="/login"
            className="mt-7 flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f] transition hover:bg-[#18e7c5]"
          >
            <ArrowLeft size={17} />
            Return to sign in
          </Link>
        </section>
      </div>
    </main>
  );
}
