/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-f8b1e4e2fc30";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=f8b1e4e2fc30",
  "/static/roles.js?v=f8b1e4e2fc30",
  "/static/ui.js?v=f8b1e4e2fc30",
  "/static/app.js?v=f8b1e4e2fc30",
  "/static/rooms.js?v=f8b1e4e2fc30",
  "/static/qr.js?v=f8b1e4e2fc30",
  "/static/bookings.js?v=f8b1e4e2fc30",
  "/static/allocation.js?v=f8b1e4e2fc30",
  "/static/exams.js?v=f8b1e4e2fc30",
  "/static/agent.js?v=f8b1e4e2fc30",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=f8b1e4e2fc30",
  "/static/plan_view.js?v=f8b1e4e2fc30",
  "/static/places.js?v=f8b1e4e2fc30",
  "/static/buildings.js?v=f8b1e4e2fc30",
  "/static/building_plans.js?v=f8b1e4e2fc30",
  "/static/way.js?v=f8b1e4e2fc30",
  "/static/foresight.js?v=f8b1e4e2fc30",
  "/static/tasks.js?v=f8b1e4e2fc30",
  "/static/parts.js?v=f8b1e4e2fc30",
  "/static/attendance.js?v=f8b1e4e2fc30",
  "/static/repairs.js?v=f8b1e4e2fc30",
  "/static/visitors.js?v=f8b1e4e2fc30",
  "/static/assistant.js?v=f8b1e4e2fc30",
  "/static/computers.js?v=f8b1e4e2fc30",
  "/static/institution.js?v=f8b1e4e2fc30",
  "/static/people.js?v=f8b1e4e2fc30",
  "/static/platform.js?v=f8b1e4e2fc30",
  "/static/platform_access.js?v=f8b1e4e2fc30",
  "/static/advanced.js?v=f8b1e4e2fc30",
  "/static/workspace_spatial.js?v=f8b1e4e2fc30",
  "/static/vertical_and_upgrades.js?v=f8b1e4e2fc30",
  "/static/voice_assistant.js?v=f8b1e4e2fc30",
  "/static/kiosk.js?v=f8b1e4e2fc30",
  "/static/kiosk.css?v=f8b1e4e2fc30",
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
