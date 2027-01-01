/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-dd1ab1c9fcdd";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=dd1ab1c9fcdd",
  "/static/roles.js?v=dd1ab1c9fcdd",
  "/static/ui.js?v=dd1ab1c9fcdd",
  "/static/app.js?v=dd1ab1c9fcdd",
  "/static/rooms.js?v=dd1ab1c9fcdd",
  "/static/qr.js?v=dd1ab1c9fcdd",
  "/static/bookings.js?v=dd1ab1c9fcdd",
  "/static/allocation.js?v=dd1ab1c9fcdd",
  "/static/exams.js?v=dd1ab1c9fcdd",
  "/static/agent.js?v=dd1ab1c9fcdd",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=dd1ab1c9fcdd",
  "/static/plan_view.js?v=dd1ab1c9fcdd",
  "/static/places.js?v=dd1ab1c9fcdd",
  "/static/buildings.js?v=dd1ab1c9fcdd",
  "/static/building_plans.js?v=dd1ab1c9fcdd",
  "/static/way.js?v=dd1ab1c9fcdd",
  "/static/foresight.js?v=dd1ab1c9fcdd",
  "/static/tasks.js?v=dd1ab1c9fcdd",
  "/static/parts.js?v=dd1ab1c9fcdd",
  "/static/festive.js?v=dd1ab1c9fcdd",
  "/static/festive_edit.js?v=dd1ab1c9fcdd",
  "/static/year.js?v=dd1ab1c9fcdd",
  "/static/attendance.js?v=dd1ab1c9fcdd",
  "/static/repairs.js?v=dd1ab1c9fcdd",
  "/static/visitors.js?v=dd1ab1c9fcdd",
  "/static/assistant.js?v=dd1ab1c9fcdd",
  "/static/computers.js?v=dd1ab1c9fcdd",
  "/static/branches.js?v=dd1ab1c9fcdd",
  "/static/world.json",
  "/static/institution.js?v=dd1ab1c9fcdd",
  "/static/people.js?v=dd1ab1c9fcdd",
  "/static/platform.js?v=dd1ab1c9fcdd",
  "/static/platform_access.js?v=dd1ab1c9fcdd",
  "/static/advanced.js?v=dd1ab1c9fcdd",
  "/static/workspace_spatial.js?v=dd1ab1c9fcdd",
  "/static/vertical_and_upgrades.js?v=dd1ab1c9fcdd",
  "/static/voice_assistant.js?v=dd1ab1c9fcdd",
  "/static/kiosk.js?v=dd1ab1c9fcdd",
  "/static/kiosk.css?v=dd1ab1c9fcdd",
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
