/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-c0e95203ae77";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=c0e95203ae77",
  "/static/roles.js?v=c0e95203ae77",
  "/static/ui.js?v=c0e95203ae77",
  "/static/app.js?v=c0e95203ae77",
  "/static/rooms.js?v=c0e95203ae77",
  "/static/qr.js?v=c0e95203ae77",
  "/static/bookings.js?v=c0e95203ae77",
  "/static/allocation.js?v=c0e95203ae77",
  "/static/exams.js?v=c0e95203ae77",
  "/static/agent.js?v=c0e95203ae77",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=c0e95203ae77",
  "/static/plan_view.js?v=c0e95203ae77",
  "/static/places.js?v=c0e95203ae77",
  "/static/buildings.js?v=c0e95203ae77",
  "/static/building_plans.js?v=c0e95203ae77",
  "/static/way.js?v=c0e95203ae77",
  "/static/foresight.js?v=c0e95203ae77",
  "/static/tasks.js?v=c0e95203ae77",
  "/static/parts.js?v=c0e95203ae77",
  "/static/attendance.js?v=c0e95203ae77",
  "/static/repairs.js?v=c0e95203ae77",
  "/static/visitors.js?v=c0e95203ae77",
  "/static/assistant.js?v=c0e95203ae77",
  "/static/computers.js?v=c0e95203ae77",
  "/static/institution.js?v=c0e95203ae77",
  "/static/people.js?v=c0e95203ae77",
  "/static/platform.js?v=c0e95203ae77",
  "/static/platform_access.js?v=c0e95203ae77",
  "/static/advanced.js?v=c0e95203ae77",
  "/static/workspace_spatial.js?v=c0e95203ae77",
  "/static/vertical_and_upgrades.js?v=c0e95203ae77",
  "/static/voice_assistant.js?v=c0e95203ae77",
  "/static/kiosk.js?v=c0e95203ae77",
  "/static/kiosk.css?v=c0e95203ae77",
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
