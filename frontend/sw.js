/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-1fa13622ca91";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=1fa13622ca91",
  "/static/roles.js?v=1fa13622ca91",
  "/static/ui.js?v=1fa13622ca91",
  "/static/app.js?v=1fa13622ca91",
  "/static/rooms.js?v=1fa13622ca91",
  "/static/bookings.js?v=1fa13622ca91",
  "/static/sources.js?v=1fa13622ca91",
  "/static/buildings.js?v=1fa13622ca91",
  "/static/attendance.js?v=1fa13622ca91",
  "/static/repairs.js?v=1fa13622ca91",
  "/static/visitors.js?v=1fa13622ca91",
  "/static/assistant.js?v=1fa13622ca91",
  "/static/institution.js?v=1fa13622ca91",
  "/static/people.js?v=1fa13622ca91",
  "/static/platform.js?v=1fa13622ca91",
  "/static/platform_access.js?v=1fa13622ca91",
  "/static/advanced.js?v=1fa13622ca91",
  "/static/workspace_spatial.js?v=1fa13622ca91",
  "/static/vertical_and_upgrades.js?v=1fa13622ca91",
  "/static/voice_assistant.js?v=1fa13622ca91",
  "/static/kiosk.js?v=1fa13622ca91",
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
