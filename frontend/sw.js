/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-f40e1697bb3f";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=f40e1697bb3f",
  "/static/roles.js?v=f40e1697bb3f",
  "/static/ui.js?v=f40e1697bb3f",
  "/static/app.js?v=f40e1697bb3f",
  "/static/rooms.js?v=f40e1697bb3f",
  "/static/qr.js?v=f40e1697bb3f",
  "/static/bookings.js?v=f40e1697bb3f",
  "/static/allocation.js?v=f40e1697bb3f",
  "/static/exams.js?v=f40e1697bb3f",
  "/static/agent.js?v=f40e1697bb3f",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=f40e1697bb3f",
  "/static/plan_view.js?v=f40e1697bb3f",
  "/static/places.js?v=f40e1697bb3f",
  "/static/buildings.js?v=f40e1697bb3f",
  "/static/building_plans.js?v=f40e1697bb3f",
  "/static/way.js?v=f40e1697bb3f",
  "/static/foresight.js?v=f40e1697bb3f",
  "/static/tasks.js?v=f40e1697bb3f",
  "/static/parts.js?v=f40e1697bb3f",
  "/static/festive.js?v=f40e1697bb3f",
  "/static/festive_edit.js?v=f40e1697bb3f",
  "/static/year.js?v=f40e1697bb3f",
  "/static/attendance.js?v=f40e1697bb3f",
  "/static/repairs.js?v=f40e1697bb3f",
  "/static/visitors.js?v=f40e1697bb3f",
  "/static/assistant.js?v=f40e1697bb3f",
  "/static/computers.js?v=f40e1697bb3f",
  "/static/branches.js?v=f40e1697bb3f",
  "/static/world.json",
  "/static/institution.js?v=f40e1697bb3f",
  "/static/people.js?v=f40e1697bb3f",
  "/static/platform.js?v=f40e1697bb3f",
  "/static/platform_access.js?v=f40e1697bb3f",
  "/static/advanced.js?v=f40e1697bb3f",
  "/static/workspace_spatial.js?v=f40e1697bb3f",
  "/static/vertical_and_upgrades.js?v=f40e1697bb3f",
  "/static/voice_assistant.js?v=f40e1697bb3f",
  "/static/kiosk.js?v=f40e1697bb3f",
  "/static/kiosk.css?v=f40e1697bb3f",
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
