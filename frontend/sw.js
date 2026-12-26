/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-b5d842fe6a6c";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=b5d842fe6a6c",
  "/static/roles.js?v=b5d842fe6a6c",
  "/static/ui.js?v=b5d842fe6a6c",
  "/static/app.js?v=b5d842fe6a6c",
  "/static/rooms.js?v=b5d842fe6a6c",
  "/static/bookings.js?v=b5d842fe6a6c",
  "/static/sources.js?v=b5d842fe6a6c",
  "/static/buildings.js?v=b5d842fe6a6c",
  "/static/attendance.js?v=b5d842fe6a6c",
  "/static/repairs.js?v=b5d842fe6a6c",
  "/static/visitors.js?v=b5d842fe6a6c",
  "/static/assistant.js?v=b5d842fe6a6c",
  "/static/institution.js?v=b5d842fe6a6c",
  "/static/people.js?v=b5d842fe6a6c",
  "/static/platform.js?v=b5d842fe6a6c",
  "/static/platform_access.js?v=b5d842fe6a6c",
  "/static/advanced.js?v=b5d842fe6a6c",
  "/static/workspace_spatial.js?v=b5d842fe6a6c",
  "/static/vertical_and_upgrades.js?v=b5d842fe6a6c",
  "/static/voice_assistant.js?v=b5d842fe6a6c",
  "/static/kiosk.js?v=b5d842fe6a6c",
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
