/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-e0b8b8738626";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=e0b8b8738626",
  "/static/roles.js?v=e0b8b8738626",
  "/static/ui.js?v=e0b8b8738626",
  "/static/app.js?v=e0b8b8738626",
  "/static/rooms.js?v=e0b8b8738626",
  "/static/qr.js?v=e0b8b8738626",
  "/static/bookings.js?v=e0b8b8738626",
  "/static/allocation.js?v=e0b8b8738626",
  "/static/exams.js?v=e0b8b8738626",
  "/static/agent.js?v=e0b8b8738626",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=e0b8b8738626",
  "/static/plan_view.js?v=e0b8b8738626",
  "/static/places.js?v=e0b8b8738626",
  "/static/buildings.js?v=e0b8b8738626",
  "/static/building_plans.js?v=e0b8b8738626",
  "/static/way.js?v=e0b8b8738626",
  "/static/foresight.js?v=e0b8b8738626",
  "/static/tasks.js?v=e0b8b8738626",
  "/static/parts.js?v=e0b8b8738626",
  "/static/festive.js?v=e0b8b8738626",
  "/static/festive_edit.js?v=e0b8b8738626",
  "/static/year.js?v=e0b8b8738626",
  "/static/attendance.js?v=e0b8b8738626",
  "/static/repairs.js?v=e0b8b8738626",
  "/static/visitors.js?v=e0b8b8738626",
  "/static/assistant.js?v=e0b8b8738626",
  "/static/computers.js?v=e0b8b8738626",
  "/static/branches.js?v=e0b8b8738626",
  "/static/world.json",
  "/static/institution.js?v=e0b8b8738626",
  "/static/people.js?v=e0b8b8738626",
  "/static/platform.js?v=e0b8b8738626",
  "/static/platform_access.js?v=e0b8b8738626",
  "/static/advanced.js?v=e0b8b8738626",
  "/static/workspace_spatial.js?v=e0b8b8738626",
  "/static/vertical_and_upgrades.js?v=e0b8b8738626",
  "/static/voice_assistant.js?v=e0b8b8738626",
  "/static/kiosk.js?v=e0b8b8738626",
  "/static/kiosk.css?v=e0b8b8738626",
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
