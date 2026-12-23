/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-1dd4bf3ba02b";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=1dd4bf3ba02b",
  "/static/app.js?v=1dd4bf3ba02b",
  "/static/e2e_modal.js?v=1dd4bf3ba02b",
  "/static/workspace_spatial.js?v=1dd4bf3ba02b",
  "/static/vertical_and_upgrades.js?v=1dd4bf3ba02b",
  "/static/voice_assistant.js?v=1dd4bf3ba02b",
  "/static/kiosk.js?v=1dd4bf3ba02b",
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

  // Always prefer fresh network for API JSON, HTML documents, and static JS/CSS; fall back to cache only when offline
  if (
    url.pathname.startsWith("/api/") ||
    req.mode === "navigate" ||
    url.pathname === "/" ||
    url.pathname.startsWith("/kiosk/") ||
    url.pathname.startsWith("/static/")
  ) {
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

  // Fallback for other static media/icons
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
