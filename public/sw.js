const CACHE_PREFIX = "forexai-";
const CACHE_VERSION = "forexai-shell-v2";
const SAFE_STATIC_ASSETS = [
  "/icons/forexai-app-64.png",
  "/icons/forexai-app-192.png",
  "/icons/forexai-app-512.png",
  "/icons/apple-touch-icon.png",
  "/manifest.webmanifest",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_VERSION)
      .then((cache) => cache.addAll(SAFE_STATIC_ASSETS))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter(
              (key) => key.startsWith(CACHE_PREFIX) && key !== CACHE_VERSION,
            )
            .map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  const isSafeStaticAsset =
    event.request.method === "GET" &&
    url.origin === self.location.origin &&
    SAFE_STATIC_ASSETS.includes(url.pathname);

  if (!isSafeStaticAsset) {
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request)),
  );
});
