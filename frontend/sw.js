/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-ad56af493988";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=ad56af493988",
  "/static/roles.js?v=ad56af493988",
  "/static/ui.js?v=ad56af493988",
  "/static/app.js?v=ad56af493988",
  "/static/rooms.js?v=ad56af493988",
  "/static/qr.js?v=ad56af493988",
  "/static/bookings.js?v=ad56af493988",
  "/static/allocation.js?v=ad56af493988",
  "/static/exams.js?v=ad56af493988",
  "/static/agent.js?v=ad56af493988",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=ad56af493988",
  "/static/plan_view.js?v=ad56af493988",
  "/static/places.js?v=ad56af493988",
  "/static/buildings.js?v=ad56af493988",
  "/static/building_plans.js?v=ad56af493988",
  "/static/way.js?v=ad56af493988",
  "/static/foresight.js?v=ad56af493988",
  "/static/tasks.js?v=ad56af493988",
  "/static/parts.js?v=ad56af493988",
  "/static/festive.js?v=ad56af493988",
  "/static/festive_edit.js?v=ad56af493988",
  "/static/year.js?v=ad56af493988",
  "/static/attendance.js?v=ad56af493988",
  "/static/repairs.js?v=ad56af493988",
  "/static/visitors.js?v=ad56af493988",
  "/static/assistant.js?v=ad56af493988",
  "/static/computers.js?v=ad56af493988",
  "/static/branches.js?v=ad56af493988",
  "/static/world.json",
  "/static/institution.js?v=ad56af493988",
  "/static/people.js?v=ad56af493988",
  "/static/platform.js?v=ad56af493988",
  "/static/platform_access.js?v=ad56af493988",
  "/static/advanced.js?v=ad56af493988",
  "/static/workspace_spatial.js?v=ad56af493988",
  "/static/vertical_and_upgrades.js?v=ad56af493988",
  "/static/voice_assistant.js?v=ad56af493988",
  "/static/kiosk.js?v=ad56af493988",
  "/static/kiosk.css?v=ad56af493988",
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
