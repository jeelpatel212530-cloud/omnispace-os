/* OmniSpace Lightweight Service Worker (Offline-First Shell Caching) */
const CACHE_NAME = "omnispace-shell-v1";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=14",
  "/static/app.js?v=17",
  "/static/e2e_modal.js?v=10",
  "/static/workspace_spatial.js?v=1",
  "/static/vertical_and_upgrades.js?v=1",
  "/static/kiosk.js?v=1",
  "/static/badges/shadow-wolf.svg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS).catch(() => undefined))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Never intercept SSE streams or non-GET API mutations
  if (req.method !== "GET" || url.pathname.startsWith("/api/v1/stream")) {
    return;
  }

  // Network-first for API JSON, cache-fallback for offline resilience
  if (url.pathname.startsWith("/api/")) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, clone)).catch(() => undefined);
          }
          return res;
        })
        .catch(() => caches.match(req))
    );
    return;
  }

  // Cache-first with network fallback for static shell & kiosk pages
  event.respondWith(
    caches.match(req).then((cached) => {
      if (cached) return cached;
      return fetch(req).then((res) => {
        if (res.ok) {
          const clone = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put(req, clone)).catch(() => undefined);
        }
        return res;
      });
    })
  );
});
