/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-c95c9a3635db";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=c95c9a3635db",
  "/static/roles.js?v=c95c9a3635db",
  "/static/ui.js?v=c95c9a3635db",
  "/static/app.js?v=c95c9a3635db",
  "/static/rooms.js?v=c95c9a3635db",
  "/static/qr.js?v=c95c9a3635db",
  "/static/bookings.js?v=c95c9a3635db",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=c95c9a3635db",
  "/static/buildings.js?v=c95c9a3635db",
  "/static/attendance.js?v=c95c9a3635db",
  "/static/repairs.js?v=c95c9a3635db",
  "/static/visitors.js?v=c95c9a3635db",
  "/static/assistant.js?v=c95c9a3635db",
  "/static/institution.js?v=c95c9a3635db",
  "/static/people.js?v=c95c9a3635db",
  "/static/platform.js?v=c95c9a3635db",
  "/static/platform_access.js?v=c95c9a3635db",
  "/static/advanced.js?v=c95c9a3635db",
  "/static/workspace_spatial.js?v=c95c9a3635db",
  "/static/vertical_and_upgrades.js?v=c95c9a3635db",
  "/static/voice_assistant.js?v=c95c9a3635db",
  "/static/kiosk.js?v=c95c9a3635db",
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
