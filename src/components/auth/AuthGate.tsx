"use client";

import {
  useEffect,
  type ReactNode,
} from "react";

import {
  usePathname,
  useRouter,
} from "next/navigation";

import { ShieldCheck } from "lucide-react";

import { useAuth } from "@/lib/auth-context";

const PUBLIC_ROUTES = new Set([
  "/login",
  "/register",
  "/forgot-password",
]);

function AuthGateContent({
  children,
}: {
  children: ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();

  const {
    isLoading,
    isAuthenticated,
  } = useAuth();

  const isPublicRoute = PUBLIC_ROUTES.has(pathname);

  useEffect(() => {
    if (isLoading) {
      return;
    }

    if (!isAuthenticated && !isPublicRoute) {
      router.replace("/login");
      return;
    }

    if (isAuthenticated && isPublicRoute) {
      router.replace("/");
    }
  }, [
    isAuthenticated,
    isLoading,
    isPublicRoute,
    router,
  ]);

  if (isLoading) {
    return <AuthLoadingScreen />;
  }

  if (
    (!isAuthenticated && !isPublicRoute) ||
    (isAuthenticated && isPublicRoute)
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
