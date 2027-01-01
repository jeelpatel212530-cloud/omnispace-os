/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-c0927f65e1bd";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=c0927f65e1bd",
  "/static/roles.js?v=c0927f65e1bd",
  "/static/ui.js?v=c0927f65e1bd",
  "/static/app.js?v=c0927f65e1bd",
  "/static/rooms.js?v=c0927f65e1bd",
  "/static/qr.js?v=c0927f65e1bd",
  "/static/bookings.js?v=c0927f65e1bd",
  "/static/allocation.js?v=c0927f65e1bd",
  "/static/exams.js?v=c0927f65e1bd",
  "/static/agent.js?v=c0927f65e1bd",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=c0927f65e1bd",
  "/static/plan_view.js?v=c0927f65e1bd",
  "/static/places.js?v=c0927f65e1bd",
  "/static/buildings.js?v=c0927f65e1bd",
  "/static/building_plans.js?v=c0927f65e1bd",
  "/static/architect.js?v=c0927f65e1bd",
  "/static/way.js?v=c0927f65e1bd",
  "/static/foresight.js?v=c0927f65e1bd",
  "/static/tasks.js?v=c0927f65e1bd",
  "/static/parts.js?v=c0927f65e1bd",
  "/static/festive.js?v=c0927f65e1bd",
  "/static/festive_edit.js?v=c0927f65e1bd",
  "/static/year.js?v=c0927f65e1bd",
  "/static/attendance.js?v=c0927f65e1bd",
  "/static/repairs.js?v=c0927f65e1bd",
  "/static/visitors.js?v=c0927f65e1bd",
  "/static/assistant.js?v=c0927f65e1bd",
  "/static/computers.js?v=c0927f65e1bd",
  "/static/branches.js?v=c0927f65e1bd",
  "/static/world.json",
  "/static/institution.js?v=c0927f65e1bd",
  "/static/people.js?v=c0927f65e1bd",
  "/static/platform.js?v=c0927f65e1bd",
  "/static/platform_access.js?v=c0927f65e1bd",
  "/static/advanced.js?v=c0927f65e1bd",
  "/static/workspace_spatial.js?v=c0927f65e1bd",
  "/static/vertical_and_upgrades.js?v=c0927f65e1bd",
  "/static/voice_assistant.js?v=c0927f65e1bd",
  "/static/kiosk.js?v=c0927f65e1bd",
  "/static/kiosk.css?v=c0927f65e1bd",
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
