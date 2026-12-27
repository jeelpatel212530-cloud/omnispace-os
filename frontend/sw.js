/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-851aa6c73b4b";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=851aa6c73b4b",
  "/static/roles.js?v=851aa6c73b4b",
  "/static/ui.js?v=851aa6c73b4b",
  "/static/app.js?v=851aa6c73b4b",
  "/static/rooms.js?v=851aa6c73b4b",
  "/static/qr.js?v=851aa6c73b4b",
  "/static/bookings.js?v=851aa6c73b4b",
  "/static/allocation.js?v=851aa6c73b4b",
  "/static/exams.js?v=851aa6c73b4b",
  "/static/agent.js?v=851aa6c73b4b",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=851aa6c73b4b",
  "/static/buildings.js?v=851aa6c73b4b",
  "/static/building_plans.js?v=851aa6c73b4b",
  "/static/foresight.js?v=851aa6c73b4b",
  "/static/tasks.js?v=851aa6c73b4b",
  "/static/parts.js?v=851aa6c73b4b",
  "/static/attendance.js?v=851aa6c73b4b",
  "/static/repairs.js?v=851aa6c73b4b",
  "/static/visitors.js?v=851aa6c73b4b",
  "/static/assistant.js?v=851aa6c73b4b",
  "/static/institution.js?v=851aa6c73b4b",
  "/static/people.js?v=851aa6c73b4b",
  "/static/platform.js?v=851aa6c73b4b",
  "/static/platform_access.js?v=851aa6c73b4b",
  "/static/advanced.js?v=851aa6c73b4b",
  "/static/workspace_spatial.js?v=851aa6c73b4b",
  "/static/vertical_and_upgrades.js?v=851aa6c73b4b",
  "/static/voice_assistant.js?v=851aa6c73b4b",
  "/static/kiosk.js?v=851aa6c73b4b",
  "/static/kiosk.css?v=851aa6c73b4b",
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
