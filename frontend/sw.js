/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-eb1bf7c7061d";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=eb1bf7c7061d",
  "/static/roles.js?v=eb1bf7c7061d",
  "/static/ui.js?v=eb1bf7c7061d",
  "/static/app.js?v=eb1bf7c7061d",
  "/static/rooms.js?v=eb1bf7c7061d",
  "/static/qr.js?v=eb1bf7c7061d",
  "/static/bookings.js?v=eb1bf7c7061d",
  "/static/allocation.js?v=eb1bf7c7061d",
  "/static/exams.js?v=eb1bf7c7061d",
  "/static/agent.js?v=eb1bf7c7061d",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=eb1bf7c7061d",
  "/static/plan_view.js?v=eb1bf7c7061d",
  "/static/places.js?v=eb1bf7c7061d",
  "/static/buildings.js?v=eb1bf7c7061d",
  "/static/building_plans.js?v=eb1bf7c7061d",
  "/static/way.js?v=eb1bf7c7061d",
  "/static/foresight.js?v=eb1bf7c7061d",
  "/static/tasks.js?v=eb1bf7c7061d",
  "/static/parts.js?v=eb1bf7c7061d",
  "/static/festive.js?v=eb1bf7c7061d",
  "/static/festive_edit.js?v=eb1bf7c7061d",
  "/static/year.js?v=eb1bf7c7061d",
  "/static/attendance.js?v=eb1bf7c7061d",
  "/static/repairs.js?v=eb1bf7c7061d",
  "/static/visitors.js?v=eb1bf7c7061d",
  "/static/assistant.js?v=eb1bf7c7061d",
  "/static/computers.js?v=eb1bf7c7061d",
  "/static/branches.js?v=eb1bf7c7061d",
  "/static/world.json",
  "/static/institution.js?v=eb1bf7c7061d",
  "/static/people.js?v=eb1bf7c7061d",
  "/static/platform.js?v=eb1bf7c7061d",
  "/static/platform_access.js?v=eb1bf7c7061d",
  "/static/advanced.js?v=eb1bf7c7061d",
  "/static/workspace_spatial.js?v=eb1bf7c7061d",
  "/static/vertical_and_upgrades.js?v=eb1bf7c7061d",
  "/static/voice_assistant.js?v=eb1bf7c7061d",
  "/static/kiosk.js?v=eb1bf7c7061d",
  "/static/kiosk.css?v=eb1bf7c7061d",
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
