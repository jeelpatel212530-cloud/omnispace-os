/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-a2d0c09c9def";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=a2d0c09c9def",
  "/static/roles.js?v=a2d0c09c9def",
  "/static/ui.js?v=a2d0c09c9def",
  "/static/app.js?v=a2d0c09c9def",
  "/static/rooms.js?v=a2d0c09c9def",
  "/static/qr.js?v=a2d0c09c9def",
  "/static/bookings.js?v=a2d0c09c9def",
  "/static/allocation.js?v=a2d0c09c9def",
  "/static/exams.js?v=a2d0c09c9def",
  "/static/agent.js?v=a2d0c09c9def",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=a2d0c09c9def",
  "/static/plan_view.js?v=a2d0c09c9def",
  "/static/places.js?v=a2d0c09c9def",
  "/static/buildings.js?v=a2d0c09c9def",
  "/static/building_plans.js?v=a2d0c09c9def",
  "/static/way.js?v=a2d0c09c9def",
  "/static/foresight.js?v=a2d0c09c9def",
  "/static/tasks.js?v=a2d0c09c9def",
  "/static/parts.js?v=a2d0c09c9def",
  "/static/festive.js?v=a2d0c09c9def",
  "/static/festive_edit.js?v=a2d0c09c9def",
  "/static/year.js?v=a2d0c09c9def",
  "/static/attendance.js?v=a2d0c09c9def",
  "/static/repairs.js?v=a2d0c09c9def",
  "/static/visitors.js?v=a2d0c09c9def",
  "/static/assistant.js?v=a2d0c09c9def",
  "/static/computers.js?v=a2d0c09c9def",
  "/static/institution.js?v=a2d0c09c9def",
  "/static/people.js?v=a2d0c09c9def",
  "/static/platform.js?v=a2d0c09c9def",
  "/static/platform_access.js?v=a2d0c09c9def",
  "/static/advanced.js?v=a2d0c09c9def",
  "/static/workspace_spatial.js?v=a2d0c09c9def",
  "/static/vertical_and_upgrades.js?v=a2d0c09c9def",
  "/static/voice_assistant.js?v=a2d0c09c9def",
  "/static/kiosk.js?v=a2d0c09c9def",
  "/static/kiosk.css?v=a2d0c09c9def",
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
