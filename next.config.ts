import type { NextConfig } from "next";

// Local dev only. In production the Cloudflare worker proxies same-origin
// /api/* to BACKEND_ORIGIN; `next dev` has no such proxy, so opt into an
// equivalent rewrite by setting DEV_BACKEND_ORIGIN in .env.local.
const devBackendOrigin = process.env.DEV_BACKEND_ORIGIN;

const nextConfig: NextConfig = {
  ...(devBackendOrigin
    ? {
        async rewrites() {
          return [
            {
              source: "/api/:path*",
              destination: `${devBackendOrigin}/api/:path*`,
            },
          ];
        },
      }
    : {}),
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=()",
          },
        ],
      },
      {
        source: "/sw.js",
        headers: [
          {
            key: "Content-Type",
            value: "application/javascript; charset=utf-8",
          },
          {
            key: "Cache-Control",
            value: "no-cache, no-store, must-revalidate",
          },
          {
            key: "Content-Security-Policy",
            value: "default-src 'self'; script-src 'self'",
          },
        ],
      },
    ];
  },
};

export default nextConfig;
