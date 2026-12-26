/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-df62a3993d72";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=df62a3993d72",
  "/static/roles.js?v=df62a3993d72",
  "/static/ui.js?v=df62a3993d72",
  "/static/app.js?v=df62a3993d72",
  "/static/rooms.js?v=df62a3993d72",
  "/static/qr.js?v=df62a3993d72",
  "/static/bookings.js?v=df62a3993d72",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=df62a3993d72",
  "/static/buildings.js?v=df62a3993d72",
  "/static/attendance.js?v=df62a3993d72",
  "/static/repairs.js?v=df62a3993d72",
  "/static/visitors.js?v=df62a3993d72",
  "/static/assistant.js?v=df62a3993d72",
  "/static/institution.js?v=df62a3993d72",
  "/static/people.js?v=df62a3993d72",
  "/static/platform.js?v=df62a3993d72",
  "/static/platform_access.js?v=df62a3993d72",
  "/static/advanced.js?v=df62a3993d72",
  "/static/workspace_spatial.js?v=df62a3993d72",
  "/static/vertical_and_upgrades.js?v=df62a3993d72",
  "/static/voice_assistant.js?v=df62a3993d72",
  "/static/kiosk.js?v=df62a3993d72",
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
