/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-fb3f97cd34cb";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=fb3f97cd34cb",
  "/static/roles.js?v=fb3f97cd34cb",
  "/static/ui.js?v=fb3f97cd34cb",
  "/static/app.js?v=fb3f97cd34cb",
  "/static/rooms.js?v=fb3f97cd34cb",
  "/static/qr.js?v=fb3f97cd34cb",
  "/static/bookings.js?v=fb3f97cd34cb",
  "/static/allocation.js?v=fb3f97cd34cb",
  "/static/exams.js?v=fb3f97cd34cb",
  "/static/agent.js?v=fb3f97cd34cb",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=fb3f97cd34cb",
  "/static/plan_view.js?v=fb3f97cd34cb",
  "/static/places.js?v=fb3f97cd34cb",
  "/static/buildings.js?v=fb3f97cd34cb",
  "/static/building_plans.js?v=fb3f97cd34cb",
  "/static/way.js?v=fb3f97cd34cb",
  "/static/foresight.js?v=fb3f97cd34cb",
  "/static/tasks.js?v=fb3f97cd34cb",
  "/static/parts.js?v=fb3f97cd34cb",
  "/static/attendance.js?v=fb3f97cd34cb",
  "/static/repairs.js?v=fb3f97cd34cb",
  "/static/visitors.js?v=fb3f97cd34cb",
  "/static/assistant.js?v=fb3f97cd34cb",
  "/static/computers.js?v=fb3f97cd34cb",
  "/static/institution.js?v=fb3f97cd34cb",
  "/static/people.js?v=fb3f97cd34cb",
  "/static/platform.js?v=fb3f97cd34cb",
  "/static/platform_access.js?v=fb3f97cd34cb",
  "/static/advanced.js?v=fb3f97cd34cb",
  "/static/workspace_spatial.js?v=fb3f97cd34cb",
  "/static/vertical_and_upgrades.js?v=fb3f97cd34cb",
  "/static/voice_assistant.js?v=fb3f97cd34cb",
  "/static/kiosk.js?v=fb3f97cd34cb",
  "/static/kiosk.css?v=fb3f97cd34cb",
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
