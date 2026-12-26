/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-beabdb5163dc";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=beabdb5163dc",
  "/static/roles.js?v=beabdb5163dc",
  "/static/ui.js?v=beabdb5163dc",
  "/static/app.js?v=beabdb5163dc",
  "/static/rooms.js?v=beabdb5163dc",
  "/static/bookings.js?v=beabdb5163dc",
  "/static/buildings.js?v=beabdb5163dc",
  "/static/repairs.js?v=beabdb5163dc",
  "/static/visitors.js?v=beabdb5163dc",
  "/static/assistant.js?v=beabdb5163dc",
  "/static/institution.js?v=beabdb5163dc",
  "/static/people.js?v=beabdb5163dc",
  "/static/platform.js?v=beabdb5163dc",
  "/static/platform_access.js?v=beabdb5163dc",
  "/static/advanced.js?v=beabdb5163dc",
  "/static/workspace_spatial.js?v=beabdb5163dc",
  "/static/vertical_and_upgrades.js?v=beabdb5163dc",
  "/static/voice_assistant.js?v=beabdb5163dc",
  "/static/kiosk.js?v=beabdb5163dc",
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
