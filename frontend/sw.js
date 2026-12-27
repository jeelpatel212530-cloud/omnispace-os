/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-e4b75f8ad09d";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=e4b75f8ad09d",
  "/static/roles.js?v=e4b75f8ad09d",
  "/static/ui.js?v=e4b75f8ad09d",
  "/static/app.js?v=e4b75f8ad09d",
  "/static/rooms.js?v=e4b75f8ad09d",
  "/static/qr.js?v=e4b75f8ad09d",
  "/static/bookings.js?v=e4b75f8ad09d",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=e4b75f8ad09d",
  "/static/buildings.js?v=e4b75f8ad09d",
  "/static/attendance.js?v=e4b75f8ad09d",
  "/static/repairs.js?v=e4b75f8ad09d",
  "/static/visitors.js?v=e4b75f8ad09d",
  "/static/assistant.js?v=e4b75f8ad09d",
  "/static/institution.js?v=e4b75f8ad09d",
  "/static/people.js?v=e4b75f8ad09d",
  "/static/platform.js?v=e4b75f8ad09d",
  "/static/platform_access.js?v=e4b75f8ad09d",
  "/static/advanced.js?v=e4b75f8ad09d",
  "/static/workspace_spatial.js?v=e4b75f8ad09d",
  "/static/vertical_and_upgrades.js?v=e4b75f8ad09d",
  "/static/voice_assistant.js?v=e4b75f8ad09d",
  "/static/kiosk.js?v=e4b75f8ad09d",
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
