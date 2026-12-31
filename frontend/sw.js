/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-840fb82ca108";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=840fb82ca108",
  "/static/roles.js?v=840fb82ca108",
  "/static/ui.js?v=840fb82ca108",
  "/static/app.js?v=840fb82ca108",
  "/static/rooms.js?v=840fb82ca108",
  "/static/qr.js?v=840fb82ca108",
  "/static/bookings.js?v=840fb82ca108",
  "/static/allocation.js?v=840fb82ca108",
  "/static/exams.js?v=840fb82ca108",
  "/static/agent.js?v=840fb82ca108",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=840fb82ca108",
  "/static/plan_view.js?v=840fb82ca108",
  "/static/places.js?v=840fb82ca108",
  "/static/buildings.js?v=840fb82ca108",
  "/static/building_plans.js?v=840fb82ca108",
  "/static/way.js?v=840fb82ca108",
  "/static/foresight.js?v=840fb82ca108",
  "/static/tasks.js?v=840fb82ca108",
  "/static/parts.js?v=840fb82ca108",
  "/static/festive.js?v=840fb82ca108",
  "/static/festive_edit.js?v=840fb82ca108",
  "/static/year.js?v=840fb82ca108",
  "/static/attendance.js?v=840fb82ca108",
  "/static/repairs.js?v=840fb82ca108",
  "/static/visitors.js?v=840fb82ca108",
  "/static/assistant.js?v=840fb82ca108",
  "/static/computers.js?v=840fb82ca108",
  "/static/branches.js?v=840fb82ca108",
  "/static/world.json",
  "/static/institution.js?v=840fb82ca108",
  "/static/people.js?v=840fb82ca108",
  "/static/platform.js?v=840fb82ca108",
  "/static/platform_access.js?v=840fb82ca108",
  "/static/advanced.js?v=840fb82ca108",
  "/static/workspace_spatial.js?v=840fb82ca108",
  "/static/vertical_and_upgrades.js?v=840fb82ca108",
  "/static/voice_assistant.js?v=840fb82ca108",
  "/static/kiosk.js?v=840fb82ca108",
  "/static/kiosk.css?v=840fb82ca108",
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
