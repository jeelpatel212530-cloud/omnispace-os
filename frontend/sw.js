/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-d5f7d117a0fa";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=d5f7d117a0fa",
  "/static/roles.js?v=d5f7d117a0fa",
  "/static/ui.js?v=d5f7d117a0fa",
  "/static/app.js?v=d5f7d117a0fa",
  "/static/rooms.js?v=d5f7d117a0fa",
  "/static/bookings.js?v=d5f7d117a0fa",
  "/static/buildings.js?v=d5f7d117a0fa",
  "/static/repairs.js?v=d5f7d117a0fa",
  "/static/visitors.js?v=d5f7d117a0fa",
  "/static/assistant.js?v=d5f7d117a0fa",
  "/static/institution.js?v=d5f7d117a0fa",
  "/static/people.js?v=d5f7d117a0fa",
  "/static/platform.js?v=d5f7d117a0fa",
  "/static/platform_access.js?v=d5f7d117a0fa",
  "/static/advanced.js?v=d5f7d117a0fa",
  "/static/workspace_spatial.js?v=d5f7d117a0fa",
  "/static/vertical_and_upgrades.js?v=d5f7d117a0fa",
  "/static/voice_assistant.js?v=d5f7d117a0fa",
  "/static/kiosk.js?v=d5f7d117a0fa",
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
