/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-abce18b1d4df";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=abce18b1d4df",
  "/static/roles.js?v=abce18b1d4df",
  "/static/ui.js?v=abce18b1d4df",
  "/static/app.js?v=abce18b1d4df",
  "/static/rooms.js?v=abce18b1d4df",
  "/static/qr.js?v=abce18b1d4df",
  "/static/bookings.js?v=abce18b1d4df",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=abce18b1d4df",
  "/static/buildings.js?v=abce18b1d4df",
  "/static/attendance.js?v=abce18b1d4df",
  "/static/repairs.js?v=abce18b1d4df",
  "/static/visitors.js?v=abce18b1d4df",
  "/static/assistant.js?v=abce18b1d4df",
  "/static/institution.js?v=abce18b1d4df",
  "/static/people.js?v=abce18b1d4df",
  "/static/platform.js?v=abce18b1d4df",
  "/static/platform_access.js?v=abce18b1d4df",
  "/static/advanced.js?v=abce18b1d4df",
  "/static/workspace_spatial.js?v=abce18b1d4df",
  "/static/vertical_and_upgrades.js?v=abce18b1d4df",
  "/static/voice_assistant.js?v=abce18b1d4df",
  "/static/kiosk.js?v=abce18b1d4df",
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
