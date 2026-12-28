/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-c70114a5da2c";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=c70114a5da2c",
  "/static/roles.js?v=c70114a5da2c",
  "/static/ui.js?v=c70114a5da2c",
  "/static/app.js?v=c70114a5da2c",
  "/static/rooms.js?v=c70114a5da2c",
  "/static/qr.js?v=c70114a5da2c",
  "/static/bookings.js?v=c70114a5da2c",
  "/static/allocation.js?v=c70114a5da2c",
  "/static/exams.js?v=c70114a5da2c",
  "/static/agent.js?v=c70114a5da2c",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=c70114a5da2c",
  "/static/buildings.js?v=c70114a5da2c",
  "/static/building_plans.js?v=c70114a5da2c",
  "/static/foresight.js?v=c70114a5da2c",
  "/static/tasks.js?v=c70114a5da2c",
  "/static/parts.js?v=c70114a5da2c",
  "/static/attendance.js?v=c70114a5da2c",
  "/static/repairs.js?v=c70114a5da2c",
  "/static/visitors.js?v=c70114a5da2c",
  "/static/assistant.js?v=c70114a5da2c",
  "/static/institution.js?v=c70114a5da2c",
  "/static/people.js?v=c70114a5da2c",
  "/static/platform.js?v=c70114a5da2c",
  "/static/platform_access.js?v=c70114a5da2c",
  "/static/advanced.js?v=c70114a5da2c",
  "/static/workspace_spatial.js?v=c70114a5da2c",
  "/static/vertical_and_upgrades.js?v=c70114a5da2c",
  "/static/voice_assistant.js?v=c70114a5da2c",
  "/static/kiosk.js?v=c70114a5da2c",
  "/static/kiosk.css?v=c70114a5da2c",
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
