"use client";

import { usePathname } from "next/navigation";

import BottomNavigation from "@/components/layout/BottomNavigation";

export default function GlobalBottomNavigation() {
  const pathname = usePathname();

  const hidden =
    pathname === "/" ||
    pathname.startsWith("/login") ||
    pathname.startsWith("/register") ||
    pathname.startsWith("/forgot-password") ||
    pathname.startsWith("/install") ||
    pathname.startsWith("/legal") ||
    pathname.startsWith("/reset-password") ||
    pathname.startsWith("/admin");

  if (hidden) {
    return null;
  }

  return <BottomNavigation />;
}
