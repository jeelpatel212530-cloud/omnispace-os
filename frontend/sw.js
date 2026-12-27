/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-019721f3c5dc";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=019721f3c5dc",
  "/static/roles.js?v=019721f3c5dc",
  "/static/ui.js?v=019721f3c5dc",
  "/static/app.js?v=019721f3c5dc",
  "/static/rooms.js?v=019721f3c5dc",
  "/static/qr.js?v=019721f3c5dc",
  "/static/bookings.js?v=019721f3c5dc",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=019721f3c5dc",
  "/static/buildings.js?v=019721f3c5dc",
  "/static/attendance.js?v=019721f3c5dc",
  "/static/repairs.js?v=019721f3c5dc",
  "/static/visitors.js?v=019721f3c5dc",
  "/static/assistant.js?v=019721f3c5dc",
  "/static/institution.js?v=019721f3c5dc",
  "/static/people.js?v=019721f3c5dc",
  "/static/platform.js?v=019721f3c5dc",
  "/static/platform_access.js?v=019721f3c5dc",
  "/static/advanced.js?v=019721f3c5dc",
  "/static/workspace_spatial.js?v=019721f3c5dc",
  "/static/vertical_and_upgrades.js?v=019721f3c5dc",
  "/static/voice_assistant.js?v=019721f3c5dc",
  "/static/kiosk.js?v=019721f3c5dc",
  "/static/kiosk.css?v=019721f3c5dc",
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
