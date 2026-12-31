/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-8198f6d1c81a";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=8198f6d1c81a",
  "/static/roles.js?v=8198f6d1c81a",
  "/static/ui.js?v=8198f6d1c81a",
  "/static/app.js?v=8198f6d1c81a",
  "/static/rooms.js?v=8198f6d1c81a",
  "/static/qr.js?v=8198f6d1c81a",
  "/static/bookings.js?v=8198f6d1c81a",
  "/static/allocation.js?v=8198f6d1c81a",
  "/static/exams.js?v=8198f6d1c81a",
  "/static/agent.js?v=8198f6d1c81a",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=8198f6d1c81a",
  "/static/plan_view.js?v=8198f6d1c81a",
  "/static/places.js?v=8198f6d1c81a",
  "/static/buildings.js?v=8198f6d1c81a",
  "/static/building_plans.js?v=8198f6d1c81a",
  "/static/way.js?v=8198f6d1c81a",
  "/static/foresight.js?v=8198f6d1c81a",
  "/static/tasks.js?v=8198f6d1c81a",
  "/static/parts.js?v=8198f6d1c81a",
  "/static/festive.js?v=8198f6d1c81a",
  "/static/festive_edit.js?v=8198f6d1c81a",
  "/static/year.js?v=8198f6d1c81a",
  "/static/attendance.js?v=8198f6d1c81a",
  "/static/repairs.js?v=8198f6d1c81a",
  "/static/visitors.js?v=8198f6d1c81a",
  "/static/assistant.js?v=8198f6d1c81a",
  "/static/computers.js?v=8198f6d1c81a",
  "/static/branches.js?v=8198f6d1c81a",
  "/static/world.json",
  "/static/institution.js?v=8198f6d1c81a",
  "/static/people.js?v=8198f6d1c81a",
  "/static/platform.js?v=8198f6d1c81a",
  "/static/platform_access.js?v=8198f6d1c81a",
  "/static/advanced.js?v=8198f6d1c81a",
  "/static/workspace_spatial.js?v=8198f6d1c81a",
  "/static/vertical_and_upgrades.js?v=8198f6d1c81a",
  "/static/voice_assistant.js?v=8198f6d1c81a",
  "/static/kiosk.js?v=8198f6d1c81a",
  "/static/kiosk.css?v=8198f6d1c81a",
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
