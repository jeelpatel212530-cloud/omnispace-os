/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-dafa9a2b8c3e";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=dafa9a2b8c3e",
  "/static/roles.js?v=dafa9a2b8c3e",
  "/static/ui.js?v=dafa9a2b8c3e",
  "/static/app.js?v=dafa9a2b8c3e",
  "/static/rooms.js?v=dafa9a2b8c3e",
  "/static/bookings.js?v=dafa9a2b8c3e",
  "/static/buildings.js?v=dafa9a2b8c3e",
  "/static/repairs.js?v=dafa9a2b8c3e",
  "/static/visitors.js?v=dafa9a2b8c3e",
  "/static/assistant.js?v=dafa9a2b8c3e",
  "/static/institution.js?v=dafa9a2b8c3e",
  "/static/people.js?v=dafa9a2b8c3e",
  "/static/platform.js?v=dafa9a2b8c3e",
  "/static/platform_access.js?v=dafa9a2b8c3e",
  "/static/advanced.js?v=dafa9a2b8c3e",
  "/static/workspace_spatial.js?v=dafa9a2b8c3e",
  "/static/vertical_and_upgrades.js?v=dafa9a2b8c3e",
  "/static/voice_assistant.js?v=dafa9a2b8c3e",
  "/static/kiosk.js?v=dafa9a2b8c3e",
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
