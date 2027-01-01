/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-95de6dcf9b8a";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=95de6dcf9b8a",
  "/static/roles.js?v=95de6dcf9b8a",
  "/static/ui.js?v=95de6dcf9b8a",
  "/static/app.js?v=95de6dcf9b8a",
  "/static/rooms.js?v=95de6dcf9b8a",
  "/static/qr.js?v=95de6dcf9b8a",
  "/static/bookings.js?v=95de6dcf9b8a",
  "/static/allocation.js?v=95de6dcf9b8a",
  "/static/exams.js?v=95de6dcf9b8a",
  "/static/agent.js?v=95de6dcf9b8a",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=95de6dcf9b8a",
  "/static/plan_view.js?v=95de6dcf9b8a",
  "/static/places.js?v=95de6dcf9b8a",
  "/static/buildings.js?v=95de6dcf9b8a",
  "/static/building_plans.js?v=95de6dcf9b8a",
  "/static/architect.js?v=95de6dcf9b8a",
  "/static/way.js?v=95de6dcf9b8a",
  "/static/foresight.js?v=95de6dcf9b8a",
  "/static/tasks.js?v=95de6dcf9b8a",
  "/static/parts.js?v=95de6dcf9b8a",
  "/static/festive.js?v=95de6dcf9b8a",
  "/static/festive_edit.js?v=95de6dcf9b8a",
  "/static/year.js?v=95de6dcf9b8a",
  "/static/attendance.js?v=95de6dcf9b8a",
  "/static/repairs.js?v=95de6dcf9b8a",
  "/static/visitors.js?v=95de6dcf9b8a",
  "/static/assistant.js?v=95de6dcf9b8a",
  "/static/computers.js?v=95de6dcf9b8a",
  "/static/branches.js?v=95de6dcf9b8a",
  "/static/world.json",
  "/static/institution.js?v=95de6dcf9b8a",
  "/static/people.js?v=95de6dcf9b8a",
  "/static/platform.js?v=95de6dcf9b8a",
  "/static/platform_access.js?v=95de6dcf9b8a",
  "/static/advanced.js?v=95de6dcf9b8a",
  "/static/workspace_spatial.js?v=95de6dcf9b8a",
  "/static/vertical_and_upgrades.js?v=95de6dcf9b8a",
  "/static/voice_assistant.js?v=95de6dcf9b8a",
  "/static/kiosk.js?v=95de6dcf9b8a",
  "/static/kiosk.css?v=95de6dcf9b8a",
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
