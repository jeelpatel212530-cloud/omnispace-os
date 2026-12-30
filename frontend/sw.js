/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-7f7b76bb06dd";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=7f7b76bb06dd",
  "/static/roles.js?v=7f7b76bb06dd",
  "/static/ui.js?v=7f7b76bb06dd",
  "/static/app.js?v=7f7b76bb06dd",
  "/static/rooms.js?v=7f7b76bb06dd",
  "/static/qr.js?v=7f7b76bb06dd",
  "/static/bookings.js?v=7f7b76bb06dd",
  "/static/allocation.js?v=7f7b76bb06dd",
  "/static/exams.js?v=7f7b76bb06dd",
  "/static/agent.js?v=7f7b76bb06dd",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=7f7b76bb06dd",
  "/static/plan_view.js?v=7f7b76bb06dd",
  "/static/places.js?v=7f7b76bb06dd",
  "/static/buildings.js?v=7f7b76bb06dd",
  "/static/building_plans.js?v=7f7b76bb06dd",
  "/static/way.js?v=7f7b76bb06dd",
  "/static/foresight.js?v=7f7b76bb06dd",
  "/static/tasks.js?v=7f7b76bb06dd",
  "/static/parts.js?v=7f7b76bb06dd",
  "/static/festive.js?v=7f7b76bb06dd",
  "/static/festive_edit.js?v=7f7b76bb06dd",
  "/static/year.js?v=7f7b76bb06dd",
  "/static/attendance.js?v=7f7b76bb06dd",
  "/static/repairs.js?v=7f7b76bb06dd",
  "/static/visitors.js?v=7f7b76bb06dd",
  "/static/assistant.js?v=7f7b76bb06dd",
  "/static/computers.js?v=7f7b76bb06dd",
  "/static/institution.js?v=7f7b76bb06dd",
  "/static/people.js?v=7f7b76bb06dd",
  "/static/platform.js?v=7f7b76bb06dd",
  "/static/platform_access.js?v=7f7b76bb06dd",
  "/static/advanced.js?v=7f7b76bb06dd",
  "/static/workspace_spatial.js?v=7f7b76bb06dd",
  "/static/vertical_and_upgrades.js?v=7f7b76bb06dd",
  "/static/voice_assistant.js?v=7f7b76bb06dd",
  "/static/kiosk.js?v=7f7b76bb06dd",
  "/static/kiosk.css?v=7f7b76bb06dd",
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
