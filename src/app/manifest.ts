import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "ForexAI Trading Platform",
    short_name: "ForexAI",
    description: "Rule-based Forex strategy research workspace (demo accounts).",
    start_url: "/dashboard",
    scope: "/",
    display: "standalone",
    orientation: "portrait",
    background_color: "#060d1a",
    theme_color: "#060d1a",
    categories: ["finance", "productivity"],
    icons: [
      {
        src: "/icons/forexai-app-192.png",
        sizes: "192x192",
        type: "image/png",
        purpose: "any",
      },
      {
        src: "/icons/forexai-app-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "any",
      },
    ],
  };
}
