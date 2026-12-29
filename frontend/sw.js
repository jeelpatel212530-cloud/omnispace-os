/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-898ccccb4fbf";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=898ccccb4fbf",
  "/static/roles.js?v=898ccccb4fbf",
  "/static/ui.js?v=898ccccb4fbf",
  "/static/app.js?v=898ccccb4fbf",
  "/static/rooms.js?v=898ccccb4fbf",
  "/static/qr.js?v=898ccccb4fbf",
  "/static/bookings.js?v=898ccccb4fbf",
  "/static/allocation.js?v=898ccccb4fbf",
  "/static/exams.js?v=898ccccb4fbf",
  "/static/agent.js?v=898ccccb4fbf",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=898ccccb4fbf",
  "/static/plan_view.js?v=898ccccb4fbf",
  "/static/places.js?v=898ccccb4fbf",
  "/static/buildings.js?v=898ccccb4fbf",
  "/static/building_plans.js?v=898ccccb4fbf",
  "/static/way.js?v=898ccccb4fbf",
  "/static/foresight.js?v=898ccccb4fbf",
  "/static/tasks.js?v=898ccccb4fbf",
  "/static/parts.js?v=898ccccb4fbf",
  "/static/attendance.js?v=898ccccb4fbf",
  "/static/repairs.js?v=898ccccb4fbf",
  "/static/visitors.js?v=898ccccb4fbf",
  "/static/assistant.js?v=898ccccb4fbf",
  "/static/computers.js?v=898ccccb4fbf",
  "/static/institution.js?v=898ccccb4fbf",
  "/static/people.js?v=898ccccb4fbf",
  "/static/platform.js?v=898ccccb4fbf",
  "/static/platform_access.js?v=898ccccb4fbf",
  "/static/advanced.js?v=898ccccb4fbf",
  "/static/workspace_spatial.js?v=898ccccb4fbf",
  "/static/vertical_and_upgrades.js?v=898ccccb4fbf",
  "/static/voice_assistant.js?v=898ccccb4fbf",
  "/static/kiosk.js?v=898ccccb4fbf",
  "/static/kiosk.css?v=898ccccb4fbf",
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
