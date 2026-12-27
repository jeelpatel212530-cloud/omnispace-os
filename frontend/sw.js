/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-d8c7c57d66b0";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=d8c7c57d66b0",
  "/static/roles.js?v=d8c7c57d66b0",
  "/static/ui.js?v=d8c7c57d66b0",
  "/static/app.js?v=d8c7c57d66b0",
  "/static/rooms.js?v=d8c7c57d66b0",
  "/static/qr.js?v=d8c7c57d66b0",
  "/static/bookings.js?v=d8c7c57d66b0",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=d8c7c57d66b0",
  "/static/buildings.js?v=d8c7c57d66b0",
  "/static/attendance.js?v=d8c7c57d66b0",
  "/static/repairs.js?v=d8c7c57d66b0",
  "/static/visitors.js?v=d8c7c57d66b0",
  "/static/assistant.js?v=d8c7c57d66b0",
  "/static/institution.js?v=d8c7c57d66b0",
  "/static/people.js?v=d8c7c57d66b0",
  "/static/platform.js?v=d8c7c57d66b0",
  "/static/platform_access.js?v=d8c7c57d66b0",
  "/static/advanced.js?v=d8c7c57d66b0",
  "/static/workspace_spatial.js?v=d8c7c57d66b0",
  "/static/vertical_and_upgrades.js?v=d8c7c57d66b0",
  "/static/voice_assistant.js?v=d8c7c57d66b0",
  "/static/kiosk.js?v=d8c7c57d66b0",
  "/static/kiosk.css?v=d8c7c57d66b0",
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

  // API answers can hold private data, so they always go to the network and are never stored
  if (req.method !== "GET" || url.pathname.startsWith("/api/")) {
    return;
  }

  // Prefer the network for pages, scripts and styles; use the cached copy only when offline
  if (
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
