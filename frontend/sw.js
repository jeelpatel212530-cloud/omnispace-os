/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-bdfaa03fe8b1";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=bdfaa03fe8b1",
  "/static/roles.js?v=bdfaa03fe8b1",
  "/static/ui.js?v=bdfaa03fe8b1",
  "/static/app.js?v=bdfaa03fe8b1",
  "/static/rooms.js?v=bdfaa03fe8b1",
  "/static/qr.js?v=bdfaa03fe8b1",
  "/static/bookings.js?v=bdfaa03fe8b1",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=bdfaa03fe8b1",
  "/static/buildings.js?v=bdfaa03fe8b1",
  "/static/attendance.js?v=bdfaa03fe8b1",
  "/static/repairs.js?v=bdfaa03fe8b1",
  "/static/visitors.js?v=bdfaa03fe8b1",
  "/static/assistant.js?v=bdfaa03fe8b1",
  "/static/institution.js?v=bdfaa03fe8b1",
  "/static/people.js?v=bdfaa03fe8b1",
  "/static/platform.js?v=bdfaa03fe8b1",
  "/static/platform_access.js?v=bdfaa03fe8b1",
  "/static/advanced.js?v=bdfaa03fe8b1",
  "/static/workspace_spatial.js?v=bdfaa03fe8b1",
  "/static/vertical_and_upgrades.js?v=bdfaa03fe8b1",
  "/static/voice_assistant.js?v=bdfaa03fe8b1",
  "/static/kiosk.js?v=bdfaa03fe8b1",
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
