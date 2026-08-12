"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useLocalization } from "@/components/providers/localization-provider";

import {
  BarChart3,
  BrainCircuit,
  ChartCandlestick,
  Home,
  Settings,
} from "lucide-react";

const navigationItems = [
  {
    label: "nav.dashboard",
    href: "/dashboard",
    icon: Home,
  },
  {
    label: "nav.trades",
    href: "/trades",
    icon: ChartCandlestick,
  },
  {
    label: "nav.signals",
    href: "/signals",
    icon: BrainCircuit,
  },
  {
    label: "nav.analytics",
    href: "/analytics",
    icon: BarChart3,
  },
  {
    label: "nav.settings",
    href: "/settings",
    icon: Settings,
  },
];

export default function BottomNavigation() {
  const pathname = usePathname();
  const { t } = useLocalization();

  return (
    <nav
      aria-label="Primary navigation"
      className="fixed bottom-0 left-1/2 z-50 flex w-full max-w-[520px] -translate-x-1/2 items-center justify-around border-t border-[#1d2c45] bg-[#081120]/95 px-1 pb-[max(10px,env(safe-area-inset-bottom))] pt-2 backdrop-blur-xl"
    >
      {navigationItems.map((item) => {
        const Icon = item.icon;

       const isActive =
                 pathname === item.href ||
                   pathname.startsWith(`${item.href}/`);

        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={isActive ? "page" : undefined}
            className={`flex min-h-12 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-1 py-1 text-[10px] font-medium transition ${
              isActive
                ? "text-[#00d9b5]"
                : "text-[#8294af] hover:text-white"
            }`}
          >
            <span
              className={`flex h-7 w-10 items-center justify-center rounded-xl ${
                isActive ? "bg-[#00d9b5]/10" : ""
              }`}
            >
              <Icon size={20} />
            </span>

            <span>{t(item.label)}</span>
          </Link>
        );
      })}
    </nav>
  );
}
