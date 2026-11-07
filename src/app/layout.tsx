import type { Metadata, Viewport } from "next";

import "./globals.css";

import AuthGate from "@/components/auth/AuthGate";
import GlobalBottomNavigation from "@/components/layout/GlobalBottomNavigation";
import PwaRegistration from "@/components/pwa/PwaRegistration";
import { LocalizationProvider } from "@/components/providers/localization-provider";
import { RealtimeProvider } from "@/components/providers/realtime-provider";
import { SelectedAccountProvider } from "@/components/providers/selected-account-provider";
import { AuthProvider } from "@/lib/auth-context";

export const metadata: Metadata = {
  applicationName: "ForexAI",
  title: {
    default: "ForexAI",
    template: "%s | ForexAI",
  },
  description: "Rule-based Forex strategy research workspace (demo accounts).",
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
    icon: [
      { url: "/icons/forexai-app-64.png", sizes: "64x64", type: "image/png" },
      { url: "/icons/forexai-app-192.png", sizes: "192x192", type: "image/png" },
    ],
    apple: {
      url: "/icons/apple-touch-icon.png",
      sizes: "180x180",
      type: "image/png",
    },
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
            <RealtimeProvider>
              <SelectedAccountProvider>
                <AuthGate>
                  {children}
                  <GlobalBottomNavigation />
                  <PwaRegistration />
                </AuthGate>
              </SelectedAccountProvider>
            </RealtimeProvider>
          </AuthProvider>
        </LocalizationProvider>
      </body>
    </html>
  );
}
