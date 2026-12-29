/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-cd731ba23627";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=cd731ba23627",
  "/static/roles.js?v=cd731ba23627",
  "/static/ui.js?v=cd731ba23627",
  "/static/app.js?v=cd731ba23627",
  "/static/rooms.js?v=cd731ba23627",
  "/static/qr.js?v=cd731ba23627",
  "/static/bookings.js?v=cd731ba23627",
  "/static/allocation.js?v=cd731ba23627",
  "/static/exams.js?v=cd731ba23627",
  "/static/agent.js?v=cd731ba23627",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=cd731ba23627",
  "/static/plan_view.js?v=cd731ba23627",
  "/static/places.js?v=cd731ba23627",
  "/static/buildings.js?v=cd731ba23627",
  "/static/building_plans.js?v=cd731ba23627",
  "/static/way.js?v=cd731ba23627",
  "/static/foresight.js?v=cd731ba23627",
  "/static/tasks.js?v=cd731ba23627",
  "/static/parts.js?v=cd731ba23627",
  "/static/attendance.js?v=cd731ba23627",
  "/static/repairs.js?v=cd731ba23627",
  "/static/visitors.js?v=cd731ba23627",
  "/static/assistant.js?v=cd731ba23627",
  "/static/computers.js?v=cd731ba23627",
  "/static/institution.js?v=cd731ba23627",
  "/static/people.js?v=cd731ba23627",
  "/static/platform.js?v=cd731ba23627",
  "/static/platform_access.js?v=cd731ba23627",
  "/static/advanced.js?v=cd731ba23627",
  "/static/workspace_spatial.js?v=cd731ba23627",
  "/static/vertical_and_upgrades.js?v=cd731ba23627",
  "/static/voice_assistant.js?v=cd731ba23627",
  "/static/kiosk.js?v=cd731ba23627",
  "/static/kiosk.css?v=cd731ba23627",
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
