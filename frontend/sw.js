/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-b986ef1028ce";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=b986ef1028ce",
  "/static/roles.js?v=b986ef1028ce",
  "/static/ui.js?v=b986ef1028ce",
  "/static/app.js?v=b986ef1028ce",
  "/static/rooms.js?v=b986ef1028ce",
  "/static/qr.js?v=b986ef1028ce",
  "/static/bookings.js?v=b986ef1028ce",
  "/static/allocation.js?v=b986ef1028ce",
  "/static/exams.js?v=b986ef1028ce",
  "/static/agent.js?v=b986ef1028ce",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=b986ef1028ce",
  "/static/plan_view.js?v=b986ef1028ce",
  "/static/places.js?v=b986ef1028ce",
  "/static/buildings.js?v=b986ef1028ce",
  "/static/building_plans.js?v=b986ef1028ce",
  "/static/campus_map.js?v=b986ef1028ce",
  "/static/architect.js?v=b986ef1028ce",
  "/static/way.js?v=b986ef1028ce",
  "/static/foresight.js?v=b986ef1028ce",
  "/static/tasks.js?v=b986ef1028ce",
  "/static/parts.js?v=b986ef1028ce",
  "/static/festive.js?v=b986ef1028ce",
  "/static/festive_edit.js?v=b986ef1028ce",
  "/static/year.js?v=b986ef1028ce",
  "/static/attendance.js?v=b986ef1028ce",
  "/static/repairs.js?v=b986ef1028ce",
  "/static/visitors.js?v=b986ef1028ce",
  "/static/assistant.js?v=b986ef1028ce",
  "/static/computers.js?v=b986ef1028ce",
  "/static/branches.js?v=b986ef1028ce",
  "/static/world.json",
  "/static/institution.js?v=b986ef1028ce",
  "/static/people.js?v=b986ef1028ce",
  "/static/platform.js?v=b986ef1028ce",
  "/static/platform_access.js?v=b986ef1028ce",
  "/static/advanced.js?v=b986ef1028ce",
  "/static/workspace_spatial.js?v=b986ef1028ce",
  "/static/vertical_and_upgrades.js?v=b986ef1028ce",
  "/static/voice_assistant.js?v=b986ef1028ce",
  "/static/kiosk.js?v=b986ef1028ce",
  "/static/kiosk.css?v=b986ef1028ce",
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
