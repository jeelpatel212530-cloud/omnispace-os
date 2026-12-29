/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-b3c046c2c4a3";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=b3c046c2c4a3",
  "/static/roles.js?v=b3c046c2c4a3",
  "/static/ui.js?v=b3c046c2c4a3",
  "/static/app.js?v=b3c046c2c4a3",
  "/static/rooms.js?v=b3c046c2c4a3",
  "/static/qr.js?v=b3c046c2c4a3",
  "/static/bookings.js?v=b3c046c2c4a3",
  "/static/allocation.js?v=b3c046c2c4a3",
  "/static/exams.js?v=b3c046c2c4a3",
  "/static/agent.js?v=b3c046c2c4a3",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=b3c046c2c4a3",
  "/static/plan_view.js?v=b3c046c2c4a3",
  "/static/places.js?v=b3c046c2c4a3",
  "/static/buildings.js?v=b3c046c2c4a3",
  "/static/building_plans.js?v=b3c046c2c4a3",
  "/static/way.js?v=b3c046c2c4a3",
  "/static/foresight.js?v=b3c046c2c4a3",
  "/static/tasks.js?v=b3c046c2c4a3",
  "/static/parts.js?v=b3c046c2c4a3",
  "/static/attendance.js?v=b3c046c2c4a3",
  "/static/repairs.js?v=b3c046c2c4a3",
  "/static/visitors.js?v=b3c046c2c4a3",
  "/static/assistant.js?v=b3c046c2c4a3",
  "/static/computers.js?v=b3c046c2c4a3",
  "/static/institution.js?v=b3c046c2c4a3",
  "/static/people.js?v=b3c046c2c4a3",
  "/static/platform.js?v=b3c046c2c4a3",
  "/static/platform_access.js?v=b3c046c2c4a3",
  "/static/advanced.js?v=b3c046c2c4a3",
  "/static/workspace_spatial.js?v=b3c046c2c4a3",
  "/static/vertical_and_upgrades.js?v=b3c046c2c4a3",
  "/static/voice_assistant.js?v=b3c046c2c4a3",
  "/static/kiosk.js?v=b3c046c2c4a3",
  "/static/kiosk.css?v=b3c046c2c4a3",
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
