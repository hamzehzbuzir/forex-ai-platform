"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  Download,
  MoreVertical,
  Share,
  ShieldCheck,
  Smartphone,
  SquarePlus,
} from "lucide-react";

import { useLocalization } from "@/components/providers/localization-provider";

type InstallPromptEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
};

const copy = {
  en: {
    back: "Back",
    badge: "Installable phone app",
    title: "Put ForexAI on your home screen",
    subtitle:
      "Open it like a normal app with its own icon, full-screen layout, and secure HTTPS connection.",
    install: "Install ForexAI",
    installed: "ForexAI is installed",
    ready: "Your browser is ready to install the app.",
    iosTitle: "On iPhone or iPad",
    iosOne: "Open this page in Safari and tap Share.",
    iosTwo: "Choose Add to Home Screen, then tap Add.",
    androidTitle: "On Android",
    androidOne: "Open this page in Chrome and tap Install above.",
    androidTwo: "If the button is unavailable, open the menu and choose Install app.",
    secure: "The installed app uses the same secured ForexAI account and does not require an app-store download.",
    unavailable:
      "Use your browser menu and choose Install app or Add to Home Screen.",
  },
  ar: {
    back: "رجوع",
    badge: "تطبيق هاتف قابل للتثبيت",
    title: "أضف ForexAI إلى شاشتك الرئيسية",
    subtitle:
      "افتحه مثل أي تطبيق عادي بأيقونته الخاصة وواجهة ملء الشاشة واتصال HTTPS آمن.",
    install: "تثبيت ForexAI",
    installed: "تم تثبيت ForexAI",
    ready: "المتصفح جاهز لتثبيت التطبيق.",
    iosTitle: "على iPhone أو iPad",
    iosOne: "افتح هذه الصفحة في Safari واضغط مشاركة.",
    iosTwo: "اختر إضافة إلى الشاشة الرئيسية ثم اضغط إضافة.",
    androidTitle: "على Android",
    androidOne: "افتح هذه الصفحة في Chrome واضغط تثبيت بالأعلى.",
    androidTwo: "إذا لم يظهر الزر، افتح القائمة واختر تثبيت التطبيق.",
    secure: "يستخدم التطبيق المثبت حساب ForexAI الآمن نفسه ولا يحتاج تنزيلًا من متجر التطبيقات.",
    unavailable: "استخدم قائمة المتصفح واختر تثبيت التطبيق أو إضافة إلى الشاشة الرئيسية.",
  },
};

export default function InstallAppPageClient() {
  const { locale, direction } = useLocalization();
  const text = locale.toLowerCase().startsWith("ar") ? copy.ar : copy.en;
  const [prompt, setPrompt] = useState<InstallPromptEvent | null>(null);
  const [isInstalled, setIsInstalled] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    const standalone =
      window.matchMedia("(display-mode: standalone)").matches ||
      (window.navigator as Navigator & { standalone?: boolean }).standalone === true;
    setIsInstalled(standalone);

    const handlePrompt = (event: Event) => {
      event.preventDefault();
      setPrompt(event as InstallPromptEvent);
    };
    const handleInstalled = () => {
      setIsInstalled(true);
      setPrompt(null);
    };

    window.addEventListener("beforeinstallprompt", handlePrompt);
    window.addEventListener("appinstalled", handleInstalled);
    return () => {
      window.removeEventListener("beforeinstallprompt", handlePrompt);
      window.removeEventListener("appinstalled", handleInstalled);
    };
  }, []);

  async function install() {
    if (!prompt) {
      setMessage(text.unavailable);
      return;
    }
    await prompt.prompt();
    const choice = await prompt.userChoice;
    if (choice.outcome === "accepted") {
      setIsInstalled(true);
    }
    setPrompt(null);
  }

  return (
    <main
      dir={direction}
      className="min-h-screen bg-[#060d1a] px-4 py-6 text-white"
    >
      <div className="mx-auto w-full max-w-[520px]">
        <Link
          href="/"
          className="inline-flex items-center gap-2 rounded-xl px-2 py-2 text-xs font-bold text-[#8294af]"
        >
          <ArrowLeft size={16} className={direction === "rtl" ? "rotate-180" : ""} />
          {text.back}
        </Link>

        <section className="mt-3 overflow-hidden rounded-[30px] border border-[#1d2c45] bg-[#0c1628] p-5 shadow-2xl shadow-black/30">
          <div className="flex items-center gap-4">
            <Image
              src="/icons/forexai-app-192.png"
              alt="ForexAI app icon"
              width={88}
              height={88}
              priority
              className="h-[88px] w-[88px] rounded-[24px] shadow-lg shadow-[#00d9b5]/10"
            />
            <div className="min-w-0">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-[#00d9b5]/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-wide text-[#00d9b5]">
                <Smartphone size={12} />
                {text.badge}
              </span>
              <h1 className="mt-3 text-xl font-extrabold leading-tight">
                {text.title}
              </h1>
            </div>
          </div>

          <p className="mt-5 text-sm leading-6 text-[#9aabc2]">{text.subtitle}</p>

          <button
            type="button"
            onClick={install}
            disabled={isInstalled}
            className="mt-5 flex h-13 w-full items-center justify-center gap-2 rounded-2xl bg-[#00d9b5] px-4 text-sm font-extrabold text-[#04120f] disabled:bg-[#123b38] disabled:text-[#70b9ad]"
          >
            {isInstalled ? <CheckCircle2 size={19} /> : <Download size={19} />}
            {isInstalled ? text.installed : text.install}
          </button>

          {prompt && !isInstalled && (
            <p className="mt-3 text-center text-[10px] text-[#00d9b5]">
              {text.ready}
            </p>
          )}
          {message && (
            <p className="mt-3 rounded-xl bg-[#4f8cff]/10 p-3 text-center text-[10px] leading-5 text-[#9dbbff]">
              {message}
            </p>
          )}
        </section>

        <section className="mt-4 grid gap-3 sm:grid-cols-2">
          <InstallSteps
            icon={<Share size={19} />}
            secondaryIcon={<SquarePlus size={17} />}
            title={text.iosTitle}
            steps={[text.iosOne, text.iosTwo]}
          />
          <InstallSteps
            icon={<Download size={19} />}
            secondaryIcon={<MoreVertical size={17} />}
            title={text.androidTitle}
            steps={[text.androidOne, text.androidTwo]}
          />
        </section>

        <div className="mt-4 flex items-start gap-3 rounded-2xl border border-[#4f8cff]/20 bg-[#4f8cff]/5 p-4">
          <ShieldCheck size={19} className="mt-0.5 shrink-0 text-[#4f8cff]" />
          <p className="text-[10px] leading-5 text-[#8294af]">{text.secure}</p>
        </div>
      </div>
    </main>
  );
}

function InstallSteps({
  icon,
  secondaryIcon,
  title,
  steps,
}: {
  icon: ReactNode;
  secondaryIcon: ReactNode;
  title: string;
  steps: string[];
}) {
  return (
    <article className="rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-4">
      <div className="flex items-center gap-2 text-[#4f8cff]">
        {icon}
        <span className="text-white/25">/</span>
        {secondaryIcon}
      </div>
      <h2 className="mt-3 text-sm font-bold">{title}</h2>
      <ol className="mt-3 space-y-2 text-[11px] leading-5 text-[#8294af]">
        {steps.map((step, index) => (
          <li key={step} className="flex gap-2">
            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#00d9b5]/10 text-[9px] font-bold text-[#00d9b5]">
              {index + 1}
            </span>
            <span>{step}</span>
          </li>
        ))}
      </ol>
    </article>
  );
}
