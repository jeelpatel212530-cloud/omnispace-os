/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-293a475088eb";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=293a475088eb",
  "/static/roles.js?v=293a475088eb",
  "/static/ui.js?v=293a475088eb",
  "/static/app.js?v=293a475088eb",
  "/static/rooms.js?v=293a475088eb",
  "/static/qr.js?v=293a475088eb",
  "/static/bookings.js?v=293a475088eb",
  "/static/allocation.js?v=293a475088eb",
  "/static/exams.js?v=293a475088eb",
  "/static/agent.js?v=293a475088eb",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=293a475088eb",
  "/static/plan_view.js?v=293a475088eb",
  "/static/places.js?v=293a475088eb",
  "/static/buildings.js?v=293a475088eb",
  "/static/building_plans.js?v=293a475088eb",
  "/static/way.js?v=293a475088eb",
  "/static/foresight.js?v=293a475088eb",
  "/static/tasks.js?v=293a475088eb",
  "/static/parts.js?v=293a475088eb",
  "/static/festive.js?v=293a475088eb",
  "/static/festive_edit.js?v=293a475088eb",
  "/static/year.js?v=293a475088eb",
  "/static/attendance.js?v=293a475088eb",
  "/static/repairs.js?v=293a475088eb",
  "/static/visitors.js?v=293a475088eb",
  "/static/assistant.js?v=293a475088eb",
  "/static/computers.js?v=293a475088eb",
  "/static/branches.js?v=293a475088eb",
  "/static/world.json",
  "/static/institution.js?v=293a475088eb",
  "/static/people.js?v=293a475088eb",
  "/static/platform.js?v=293a475088eb",
  "/static/platform_access.js?v=293a475088eb",
  "/static/advanced.js?v=293a475088eb",
  "/static/workspace_spatial.js?v=293a475088eb",
  "/static/vertical_and_upgrades.js?v=293a475088eb",
  "/static/voice_assistant.js?v=293a475088eb",
  "/static/kiosk.js?v=293a475088eb",
  "/static/kiosk.css?v=293a475088eb",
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
