"use client";

import {
  useEffect,
  type ReactNode,
} from "react";

import {
  usePathname,
} from "next/navigation";

import { ShieldCheck } from "lucide-react";

import { useAuth } from "@/lib/auth-context";
import { replaceWith } from "@/lib/hard-navigation";

const AUTH_ROUTES = new Set([
  "/login",
  "/register",
  "/forgot-password",
]);

// Pages a signed-out visitor may open. "/legal" holds the terms and risk
// notice that registration asks people to accept, so it must be readable
// before sign-up. "/" is reserved for the public landing page (today
// src/app/page.tsx still redirects to /dashboard, which stays protected).
const PUBLIC_ROUTES = new Set([
  ...AUTH_ROUTES,
  "/",
  "/install",
  "/legal",
]);

function AuthGateContent({
  children,
}: {
  children: ReactNode;
}) {
  const pathname = usePathname();

  const {
    isLoading,
    isAuthenticated,
    isVerified,
  } = useAuth();

  const isPublicRoute = PUBLIC_ROUTES.has(pathname);
  const isAuthRoute = AUTH_ROUTES.has(pathname);

  // Protected pages render from the cached session at once (and keep working
  // offline). The sign-in pages are different: a cached session may already
  // be revoked (password changed elsewhere, reset by an operator), so they
  // stay usable until the server has confirmed it, and only then move on.
  const leaveAuthRoute = isAuthenticated && isVerified && isAuthRoute;

  useEffect(() => {
    if (isLoading) {
      return;
    }

    if (!isAuthenticated && !isPublicRoute) {
      replaceWith("/login");
      return;
    }

    if (leaveAuthRoute) {
      replaceWith("/dashboard");
    }
  }, [
    isAuthenticated,
    isLoading,
    isPublicRoute,
    leaveAuthRoute,
  ]);

  if (isLoading) {
    return <AuthLoadingScreen />;
  }

  if (
    (!isAuthenticated && !isPublicRoute) ||
    leaveAuthRoute
  ) {
    return <AuthLoadingScreen />;
  }

  return <>{children}</>;
}

function AuthLoadingScreen() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-[#07111f]">
      <div className="text-center">
        <ShieldCheck
          className="mx-auto h-8 w-8 text-[#00d9b5]"
          aria-hidden="true"
        />

        <span className="mx-auto mt-4 block h-5 w-5 animate-spin rounded-full border-2 border-[#263650] border-t-[#00d9b5]" />

        <p className="mt-3 text-xs text-[#8294af]">
          Securing your ForexAI session...
        </p>
      </div>
    </main>
  );
}

export default function AuthGate({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <AuthGateContent>
      {children}
    </AuthGateContent>
  );
}
