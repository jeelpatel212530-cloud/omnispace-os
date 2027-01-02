/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-3c25bb764d9f";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=3c25bb764d9f",
  "/static/roles.js?v=3c25bb764d9f",
  "/static/ui.js?v=3c25bb764d9f",
  "/static/app.js?v=3c25bb764d9f",
  "/static/rooms.js?v=3c25bb764d9f",
  "/static/qr.js?v=3c25bb764d9f",
  "/static/bookings.js?v=3c25bb764d9f",
  "/static/allocation.js?v=3c25bb764d9f",
  "/static/exams.js?v=3c25bb764d9f",
  "/static/agent.js?v=3c25bb764d9f",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=3c25bb764d9f",
  "/static/plan_view.js?v=3c25bb764d9f",
  "/static/places.js?v=3c25bb764d9f",
  "/static/buildings.js?v=3c25bb764d9f",
  "/static/building_plans.js?v=3c25bb764d9f",
  "/static/campus_map.js?v=3c25bb764d9f",
  "/static/architect.js?v=3c25bb764d9f",
  "/static/way.js?v=3c25bb764d9f",
  "/static/foresight.js?v=3c25bb764d9f",
  "/static/tasks.js?v=3c25bb764d9f",
  "/static/parts.js?v=3c25bb764d9f",
  "/static/festive.js?v=3c25bb764d9f",
  "/static/festive_edit.js?v=3c25bb764d9f",
  "/static/year.js?v=3c25bb764d9f",
  "/static/attendance.js?v=3c25bb764d9f",
  "/static/repairs.js?v=3c25bb764d9f",
  "/static/visitors.js?v=3c25bb764d9f",
  "/static/assistant.js?v=3c25bb764d9f",
  "/static/computers.js?v=3c25bb764d9f",
  "/static/branches.js?v=3c25bb764d9f",
  "/static/world.json",
  "/static/institution.js?v=3c25bb764d9f",
  "/static/people.js?v=3c25bb764d9f",
  "/static/platform.js?v=3c25bb764d9f",
  "/static/platform_access.js?v=3c25bb764d9f",
  "/static/advanced.js?v=3c25bb764d9f",
  "/static/workspace_spatial.js?v=3c25bb764d9f",
  "/static/vertical_and_upgrades.js?v=3c25bb764d9f",
  "/static/voice_assistant.js?v=3c25bb764d9f",
  "/static/kiosk.js?v=3c25bb764d9f",
  "/static/kiosk.css?v=3c25bb764d9f",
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
