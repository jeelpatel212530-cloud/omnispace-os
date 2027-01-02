/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-867b2d344b7d";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=867b2d344b7d",
  "/static/roles.js?v=867b2d344b7d",
  "/static/ui.js?v=867b2d344b7d",
  "/static/app.js?v=867b2d344b7d",
  "/static/rooms.js?v=867b2d344b7d",
  "/static/qr.js?v=867b2d344b7d",
  "/static/bookings.js?v=867b2d344b7d",
  "/static/allocation.js?v=867b2d344b7d",
  "/static/exams.js?v=867b2d344b7d",
  "/static/agent.js?v=867b2d344b7d",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=867b2d344b7d",
  "/static/plan_view.js?v=867b2d344b7d",
  "/static/places.js?v=867b2d344b7d",
  "/static/buildings.js?v=867b2d344b7d",
  "/static/building_plans.js?v=867b2d344b7d",
  "/static/campus_map.js?v=867b2d344b7d",
  "/static/architect.js?v=867b2d344b7d",
  "/static/way.js?v=867b2d344b7d",
  "/static/foresight.js?v=867b2d344b7d",
  "/static/tasks.js?v=867b2d344b7d",
  "/static/parts.js?v=867b2d344b7d",
  "/static/festive.js?v=867b2d344b7d",
  "/static/festive_edit.js?v=867b2d344b7d",
  "/static/year.js?v=867b2d344b7d",
  "/static/attendance.js?v=867b2d344b7d",
  "/static/repairs.js?v=867b2d344b7d",
  "/static/visitors.js?v=867b2d344b7d",
  "/static/assistant.js?v=867b2d344b7d",
  "/static/computers.js?v=867b2d344b7d",
  "/static/branches.js?v=867b2d344b7d",
  "/static/world.json",
  "/static/institution.js?v=867b2d344b7d",
  "/static/people.js?v=867b2d344b7d",
  "/static/platform.js?v=867b2d344b7d",
  "/static/platform_access.js?v=867b2d344b7d",
  "/static/advanced.js?v=867b2d344b7d",
  "/static/workspace_spatial.js?v=867b2d344b7d",
  "/static/vertical_and_upgrades.js?v=867b2d344b7d",
  "/static/voice_assistant.js?v=867b2d344b7d",
  "/static/kiosk.js?v=867b2d344b7d",
  "/static/kiosk.css?v=867b2d344b7d",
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
