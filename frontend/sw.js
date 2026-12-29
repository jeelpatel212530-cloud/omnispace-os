/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-c217d692634c";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=c217d692634c",
  "/static/roles.js?v=c217d692634c",
  "/static/ui.js?v=c217d692634c",
  "/static/app.js?v=c217d692634c",
  "/static/rooms.js?v=c217d692634c",
  "/static/qr.js?v=c217d692634c",
  "/static/bookings.js?v=c217d692634c",
  "/static/allocation.js?v=c217d692634c",
  "/static/exams.js?v=c217d692634c",
  "/static/agent.js?v=c217d692634c",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=c217d692634c",
  "/static/plan_view.js?v=c217d692634c",
  "/static/places.js?v=c217d692634c",
  "/static/buildings.js?v=c217d692634c",
  "/static/building_plans.js?v=c217d692634c",
  "/static/way.js?v=c217d692634c",
  "/static/foresight.js?v=c217d692634c",
  "/static/tasks.js?v=c217d692634c",
  "/static/parts.js?v=c217d692634c",
  "/static/attendance.js?v=c217d692634c",
  "/static/repairs.js?v=c217d692634c",
  "/static/visitors.js?v=c217d692634c",
  "/static/assistant.js?v=c217d692634c",
  "/static/computers.js?v=c217d692634c",
  "/static/institution.js?v=c217d692634c",
  "/static/people.js?v=c217d692634c",
  "/static/platform.js?v=c217d692634c",
  "/static/platform_access.js?v=c217d692634c",
  "/static/advanced.js?v=c217d692634c",
  "/static/workspace_spatial.js?v=c217d692634c",
  "/static/vertical_and_upgrades.js?v=c217d692634c",
  "/static/voice_assistant.js?v=c217d692634c",
  "/static/kiosk.js?v=c217d692634c",
  "/static/kiosk.css?v=c217d692634c",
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
