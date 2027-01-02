/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-4c1a6f3c14bd";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=4c1a6f3c14bd",
  "/static/roles.js?v=4c1a6f3c14bd",
  "/static/ui.js?v=4c1a6f3c14bd",
  "/static/app.js?v=4c1a6f3c14bd",
  "/static/rooms.js?v=4c1a6f3c14bd",
  "/static/qr.js?v=4c1a6f3c14bd",
  "/static/bookings.js?v=4c1a6f3c14bd",
  "/static/allocation.js?v=4c1a6f3c14bd",
  "/static/exams.js?v=4c1a6f3c14bd",
  "/static/agent.js?v=4c1a6f3c14bd",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=4c1a6f3c14bd",
  "/static/plan_view.js?v=4c1a6f3c14bd",
  "/static/places.js?v=4c1a6f3c14bd",
  "/static/buildings.js?v=4c1a6f3c14bd",
  "/static/building_plans.js?v=4c1a6f3c14bd",
  "/static/campus_map.js?v=4c1a6f3c14bd",
  "/static/architect.js?v=4c1a6f3c14bd",
  "/static/way.js?v=4c1a6f3c14bd",
  "/static/foresight.js?v=4c1a6f3c14bd",
  "/static/tasks.js?v=4c1a6f3c14bd",
  "/static/parts.js?v=4c1a6f3c14bd",
  "/static/festive.js?v=4c1a6f3c14bd",
  "/static/festive_edit.js?v=4c1a6f3c14bd",
  "/static/year.js?v=4c1a6f3c14bd",
  "/static/attendance.js?v=4c1a6f3c14bd",
  "/static/repairs.js?v=4c1a6f3c14bd",
  "/static/visitors.js?v=4c1a6f3c14bd",
  "/static/assistant.js?v=4c1a6f3c14bd",
  "/static/computers.js?v=4c1a6f3c14bd",
  "/static/branches.js?v=4c1a6f3c14bd",
  "/static/world.json",
  "/static/institution.js?v=4c1a6f3c14bd",
  "/static/people.js?v=4c1a6f3c14bd",
  "/static/platform.js?v=4c1a6f3c14bd",
  "/static/platform_access.js?v=4c1a6f3c14bd",
  "/static/advanced.js?v=4c1a6f3c14bd",
  "/static/workspace_spatial.js?v=4c1a6f3c14bd",
  "/static/vertical_and_upgrades.js?v=4c1a6f3c14bd",
  "/static/voice_assistant.js?v=4c1a6f3c14bd",
  "/static/kiosk.js?v=4c1a6f3c14bd",
  "/static/kiosk.css?v=4c1a6f3c14bd",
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
