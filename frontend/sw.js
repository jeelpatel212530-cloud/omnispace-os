/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-fe2586e1a1be";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=fe2586e1a1be",
  "/static/roles.js?v=fe2586e1a1be",
  "/static/ui.js?v=fe2586e1a1be",
  "/static/app.js?v=fe2586e1a1be",
  "/static/rooms.js?v=fe2586e1a1be",
  "/static/qr.js?v=fe2586e1a1be",
  "/static/bookings.js?v=fe2586e1a1be",
  "/static/allocation.js?v=fe2586e1a1be",
  "/static/exams.js?v=fe2586e1a1be",
  "/static/agent.js?v=fe2586e1a1be",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=fe2586e1a1be",
  "/static/plan_view.js?v=fe2586e1a1be",
  "/static/places.js?v=fe2586e1a1be",
  "/static/buildings.js?v=fe2586e1a1be",
  "/static/building_plans.js?v=fe2586e1a1be",
  "/static/way.js?v=fe2586e1a1be",
  "/static/foresight.js?v=fe2586e1a1be",
  "/static/tasks.js?v=fe2586e1a1be",
  "/static/parts.js?v=fe2586e1a1be",
  "/static/festive.js?v=fe2586e1a1be",
  "/static/festive_edit.js?v=fe2586e1a1be",
  "/static/year.js?v=fe2586e1a1be",
  "/static/attendance.js?v=fe2586e1a1be",
  "/static/repairs.js?v=fe2586e1a1be",
  "/static/visitors.js?v=fe2586e1a1be",
  "/static/assistant.js?v=fe2586e1a1be",
  "/static/computers.js?v=fe2586e1a1be",
  "/static/branches.js?v=fe2586e1a1be",
  "/static/world.json",
  "/static/institution.js?v=fe2586e1a1be",
  "/static/people.js?v=fe2586e1a1be",
  "/static/platform.js?v=fe2586e1a1be",
  "/static/platform_access.js?v=fe2586e1a1be",
  "/static/advanced.js?v=fe2586e1a1be",
  "/static/workspace_spatial.js?v=fe2586e1a1be",
  "/static/vertical_and_upgrades.js?v=fe2586e1a1be",
  "/static/voice_assistant.js?v=fe2586e1a1be",
  "/static/kiosk.js?v=fe2586e1a1be",
  "/static/kiosk.css?v=fe2586e1a1be",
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
