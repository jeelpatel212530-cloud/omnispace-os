/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-f99c573452fd";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=f99c573452fd",
  "/static/roles.js?v=f99c573452fd",
  "/static/ui.js?v=f99c573452fd",
  "/static/app.js?v=f99c573452fd",
  "/static/rooms.js?v=f99c573452fd",
  "/static/qr.js?v=f99c573452fd",
  "/static/bookings.js?v=f99c573452fd",
  "/static/allocation.js?v=f99c573452fd",
  "/static/exams.js?v=f99c573452fd",
  "/static/agent.js?v=f99c573452fd",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=f99c573452fd",
  "/static/buildings.js?v=f99c573452fd",
  "/static/building_plans.js?v=f99c573452fd",
  "/static/foresight.js?v=f99c573452fd",
  "/static/tasks.js?v=f99c573452fd",
  "/static/parts.js?v=f99c573452fd",
  "/static/attendance.js?v=f99c573452fd",
  "/static/repairs.js?v=f99c573452fd",
  "/static/visitors.js?v=f99c573452fd",
  "/static/assistant.js?v=f99c573452fd",
  "/static/institution.js?v=f99c573452fd",
  "/static/people.js?v=f99c573452fd",
  "/static/platform.js?v=f99c573452fd",
  "/static/platform_access.js?v=f99c573452fd",
  "/static/advanced.js?v=f99c573452fd",
  "/static/workspace_spatial.js?v=f99c573452fd",
  "/static/vertical_and_upgrades.js?v=f99c573452fd",
  "/static/voice_assistant.js?v=f99c573452fd",
  "/static/kiosk.js?v=f99c573452fd",
  "/static/kiosk.css?v=f99c573452fd",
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
