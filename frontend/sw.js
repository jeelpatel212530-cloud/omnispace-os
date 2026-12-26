/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-e8abd1cdab28";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=e8abd1cdab28",
  "/static/roles.js?v=e8abd1cdab28",
  "/static/ui.js?v=e8abd1cdab28",
  "/static/app.js?v=e8abd1cdab28",
  "/static/rooms.js?v=e8abd1cdab28",
  "/static/bookings.js?v=e8abd1cdab28",
  "/static/sources.js?v=e8abd1cdab28",
  "/static/buildings.js?v=e8abd1cdab28",
  "/static/attendance.js?v=e8abd1cdab28",
  "/static/repairs.js?v=e8abd1cdab28",
  "/static/visitors.js?v=e8abd1cdab28",
  "/static/assistant.js?v=e8abd1cdab28",
  "/static/institution.js?v=e8abd1cdab28",
  "/static/people.js?v=e8abd1cdab28",
  "/static/platform.js?v=e8abd1cdab28",
  "/static/platform_access.js?v=e8abd1cdab28",
  "/static/advanced.js?v=e8abd1cdab28",
  "/static/workspace_spatial.js?v=e8abd1cdab28",
  "/static/vertical_and_upgrades.js?v=e8abd1cdab28",
  "/static/voice_assistant.js?v=e8abd1cdab28",
  "/static/kiosk.js?v=e8abd1cdab28",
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
