import type { Metadata, Viewport } from "next";

import "./globals.css";

import AuthGate from "@/components/auth/AuthGate";
import GlobalBottomNavigation from "@/components/layout/GlobalBottomNavigation";
import PwaRegistration from "@/components/pwa/PwaRegistration";
import { LocalizationProvider } from "@/components/providers/localization-provider";
import { SelectedAccountProvider } from "@/components/providers/selected-account-provider";
import { AuthProvider } from "@/lib/auth-context";

export const metadata: Metadata = {
  applicationName: "ForexAI",
  title: {
    default: "ForexAI",
    template: "%s | ForexAI",
  },
  description: "AI-powered Forex and MT5 trading platform.",
  manifest: "/manifest.webmanifest",
  appleWebApp: {
    capable: true,
    title: "ForexAI",
    statusBarStyle: "black-translucent",
  },
  formatDetection: {
    telephone: false,
  },
  icons: {
    icon: "/icons/forexai-app.svg",
    apple: "/icons/forexai-app.svg",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  interactiveWidget: "resizes-content",
  colorScheme: "dark",
  themeColor: "#060d1a",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="h-full">
        <LocalizationProvider>
          <AuthProvider>
            <SelectedAccountProvider>
              <AuthGate>
                {children}
                <GlobalBottomNavigation />
                <PwaRegistration />
              </AuthGate>
            </SelectedAccountProvider>
          </AuthProvider>
        </LocalizationProvider>
      </body>
    </html>
  );
}
