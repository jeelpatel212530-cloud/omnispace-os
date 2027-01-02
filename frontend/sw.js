/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-8e2d1b6af802";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=8e2d1b6af802",
  "/static/roles.js?v=8e2d1b6af802",
  "/static/ui.js?v=8e2d1b6af802",
  "/static/app.js?v=8e2d1b6af802",
  "/static/rooms.js?v=8e2d1b6af802",
  "/static/qr.js?v=8e2d1b6af802",
  "/static/bookings.js?v=8e2d1b6af802",
  "/static/allocation.js?v=8e2d1b6af802",
  "/static/exams.js?v=8e2d1b6af802",
  "/static/agent.js?v=8e2d1b6af802",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=8e2d1b6af802",
  "/static/plan_view.js?v=8e2d1b6af802",
  "/static/places.js?v=8e2d1b6af802",
  "/static/buildings.js?v=8e2d1b6af802",
  "/static/building_plans.js?v=8e2d1b6af802",
  "/static/campus_map.js?v=8e2d1b6af802",
  "/static/architect.js?v=8e2d1b6af802",
  "/static/way.js?v=8e2d1b6af802",
  "/static/foresight.js?v=8e2d1b6af802",
  "/static/tasks.js?v=8e2d1b6af802",
  "/static/parts.js?v=8e2d1b6af802",
  "/static/festive.js?v=8e2d1b6af802",
  "/static/festive_edit.js?v=8e2d1b6af802",
  "/static/year.js?v=8e2d1b6af802",
  "/static/attendance.js?v=8e2d1b6af802",
  "/static/repairs.js?v=8e2d1b6af802",
  "/static/visitors.js?v=8e2d1b6af802",
  "/static/assistant.js?v=8e2d1b6af802",
  "/static/computers.js?v=8e2d1b6af802",
  "/static/branches.js?v=8e2d1b6af802",
  "/static/world.json",
  "/static/institution.js?v=8e2d1b6af802",
  "/static/people.js?v=8e2d1b6af802",
  "/static/platform.js?v=8e2d1b6af802",
  "/static/platform_access.js?v=8e2d1b6af802",
  "/static/advanced.js?v=8e2d1b6af802",
  "/static/workspace_spatial.js?v=8e2d1b6af802",
  "/static/vertical_and_upgrades.js?v=8e2d1b6af802",
  "/static/voice_assistant.js?v=8e2d1b6af802",
  "/static/kiosk.js?v=8e2d1b6af802",
  "/static/kiosk.css?v=8e2d1b6af802",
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
