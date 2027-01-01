/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-65ca197f60af";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=65ca197f60af",
  "/static/roles.js?v=65ca197f60af",
  "/static/ui.js?v=65ca197f60af",
  "/static/app.js?v=65ca197f60af",
  "/static/rooms.js?v=65ca197f60af",
  "/static/qr.js?v=65ca197f60af",
  "/static/bookings.js?v=65ca197f60af",
  "/static/allocation.js?v=65ca197f60af",
  "/static/exams.js?v=65ca197f60af",
  "/static/agent.js?v=65ca197f60af",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=65ca197f60af",
  "/static/plan_view.js?v=65ca197f60af",
  "/static/places.js?v=65ca197f60af",
  "/static/buildings.js?v=65ca197f60af",
  "/static/building_plans.js?v=65ca197f60af",
  "/static/way.js?v=65ca197f60af",
  "/static/foresight.js?v=65ca197f60af",
  "/static/tasks.js?v=65ca197f60af",
  "/static/parts.js?v=65ca197f60af",
  "/static/festive.js?v=65ca197f60af",
  "/static/festive_edit.js?v=65ca197f60af",
  "/static/year.js?v=65ca197f60af",
  "/static/attendance.js?v=65ca197f60af",
  "/static/repairs.js?v=65ca197f60af",
  "/static/visitors.js?v=65ca197f60af",
  "/static/assistant.js?v=65ca197f60af",
  "/static/computers.js?v=65ca197f60af",
  "/static/branches.js?v=65ca197f60af",
  "/static/world.json",
  "/static/institution.js?v=65ca197f60af",
  "/static/people.js?v=65ca197f60af",
  "/static/platform.js?v=65ca197f60af",
  "/static/platform_access.js?v=65ca197f60af",
  "/static/advanced.js?v=65ca197f60af",
  "/static/workspace_spatial.js?v=65ca197f60af",
  "/static/vertical_and_upgrades.js?v=65ca197f60af",
  "/static/voice_assistant.js?v=65ca197f60af",
  "/static/kiosk.js?v=65ca197f60af",
  "/static/kiosk.css?v=65ca197f60af",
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
