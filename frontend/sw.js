/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-66452be9d7af";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=66452be9d7af",
  "/static/roles.js?v=66452be9d7af",
  "/static/ui.js?v=66452be9d7af",
  "/static/app.js?v=66452be9d7af",
  "/static/rooms.js?v=66452be9d7af",
  "/static/qr.js?v=66452be9d7af",
  "/static/bookings.js?v=66452be9d7af",
  "/static/allocation.js?v=66452be9d7af",
  "/static/exams.js?v=66452be9d7af",
  "/static/agent.js?v=66452be9d7af",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=66452be9d7af",
  "/static/plan_view.js?v=66452be9d7af",
  "/static/places.js?v=66452be9d7af",
  "/static/buildings.js?v=66452be9d7af",
  "/static/building_plans.js?v=66452be9d7af",
  "/static/way.js?v=66452be9d7af",
  "/static/foresight.js?v=66452be9d7af",
  "/static/tasks.js?v=66452be9d7af",
  "/static/parts.js?v=66452be9d7af",
  "/static/festive.js?v=66452be9d7af",
  "/static/festive_edit.js?v=66452be9d7af",
  "/static/year.js?v=66452be9d7af",
  "/static/attendance.js?v=66452be9d7af",
  "/static/repairs.js?v=66452be9d7af",
  "/static/visitors.js?v=66452be9d7af",
  "/static/assistant.js?v=66452be9d7af",
  "/static/computers.js?v=66452be9d7af",
  "/static/branches.js?v=66452be9d7af",
  "/static/world.json",
  "/static/institution.js?v=66452be9d7af",
  "/static/people.js?v=66452be9d7af",
  "/static/platform.js?v=66452be9d7af",
  "/static/platform_access.js?v=66452be9d7af",
  "/static/advanced.js?v=66452be9d7af",
  "/static/workspace_spatial.js?v=66452be9d7af",
  "/static/vertical_and_upgrades.js?v=66452be9d7af",
  "/static/voice_assistant.js?v=66452be9d7af",
  "/static/kiosk.js?v=66452be9d7af",
  "/static/kiosk.css?v=66452be9d7af",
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
