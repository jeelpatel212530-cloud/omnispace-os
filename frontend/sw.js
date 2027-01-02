/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-18690de07c2c";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=18690de07c2c",
  "/static/roles.js?v=18690de07c2c",
  "/static/ui.js?v=18690de07c2c",
  "/static/app.js?v=18690de07c2c",
  "/static/rooms.js?v=18690de07c2c",
  "/static/qr.js?v=18690de07c2c",
  "/static/bookings.js?v=18690de07c2c",
  "/static/allocation.js?v=18690de07c2c",
  "/static/exams.js?v=18690de07c2c",
  "/static/agent.js?v=18690de07c2c",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=18690de07c2c",
  "/static/plan_view.js?v=18690de07c2c",
  "/static/places.js?v=18690de07c2c",
  "/static/buildings.js?v=18690de07c2c",
  "/static/building_plans.js?v=18690de07c2c",
  "/static/campus_map.js?v=18690de07c2c",
  "/static/architect.js?v=18690de07c2c",
  "/static/way.js?v=18690de07c2c",
  "/static/foresight.js?v=18690de07c2c",
  "/static/tasks.js?v=18690de07c2c",
  "/static/parts.js?v=18690de07c2c",
  "/static/festive.js?v=18690de07c2c",
  "/static/festive_edit.js?v=18690de07c2c",
  "/static/year.js?v=18690de07c2c",
  "/static/attendance.js?v=18690de07c2c",
  "/static/repairs.js?v=18690de07c2c",
  "/static/visitors.js?v=18690de07c2c",
  "/static/assistant.js?v=18690de07c2c",
  "/static/computers.js?v=18690de07c2c",
  "/static/branches.js?v=18690de07c2c",
  "/static/world.json",
  "/static/institution.js?v=18690de07c2c",
  "/static/people.js?v=18690de07c2c",
  "/static/platform.js?v=18690de07c2c",
  "/static/platform_access.js?v=18690de07c2c",
  "/static/advanced.js?v=18690de07c2c",
  "/static/workspace_spatial.js?v=18690de07c2c",
  "/static/vertical_and_upgrades.js?v=18690de07c2c",
  "/static/voice_assistant.js?v=18690de07c2c",
  "/static/kiosk.js?v=18690de07c2c",
  "/static/kiosk.css?v=18690de07c2c",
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
