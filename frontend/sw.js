/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-6dc9f7fe86a4";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=6dc9f7fe86a4",
  "/static/roles.js?v=6dc9f7fe86a4",
  "/static/ui.js?v=6dc9f7fe86a4",
  "/static/app.js?v=6dc9f7fe86a4",
  "/static/rooms.js?v=6dc9f7fe86a4",
  "/static/qr.js?v=6dc9f7fe86a4",
  "/static/bookings.js?v=6dc9f7fe86a4",
  "/static/allocation.js?v=6dc9f7fe86a4",
  "/static/exams.js?v=6dc9f7fe86a4",
  "/static/agent.js?v=6dc9f7fe86a4",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=6dc9f7fe86a4",
  "/static/plan_view.js?v=6dc9f7fe86a4",
  "/static/places.js?v=6dc9f7fe86a4",
  "/static/buildings.js?v=6dc9f7fe86a4",
  "/static/building_plans.js?v=6dc9f7fe86a4",
  "/static/way.js?v=6dc9f7fe86a4",
  "/static/foresight.js?v=6dc9f7fe86a4",
  "/static/tasks.js?v=6dc9f7fe86a4",
  "/static/parts.js?v=6dc9f7fe86a4",
  "/static/festive.js?v=6dc9f7fe86a4",
  "/static/festive_edit.js?v=6dc9f7fe86a4",
  "/static/year.js?v=6dc9f7fe86a4",
  "/static/attendance.js?v=6dc9f7fe86a4",
  "/static/repairs.js?v=6dc9f7fe86a4",
  "/static/visitors.js?v=6dc9f7fe86a4",
  "/static/assistant.js?v=6dc9f7fe86a4",
  "/static/computers.js?v=6dc9f7fe86a4",
  "/static/branches.js?v=6dc9f7fe86a4",
  "/static/world.json",
  "/static/institution.js?v=6dc9f7fe86a4",
  "/static/people.js?v=6dc9f7fe86a4",
  "/static/platform.js?v=6dc9f7fe86a4",
  "/static/platform_access.js?v=6dc9f7fe86a4",
  "/static/advanced.js?v=6dc9f7fe86a4",
  "/static/workspace_spatial.js?v=6dc9f7fe86a4",
  "/static/vertical_and_upgrades.js?v=6dc9f7fe86a4",
  "/static/voice_assistant.js?v=6dc9f7fe86a4",
  "/static/kiosk.js?v=6dc9f7fe86a4",
  "/static/kiosk.css?v=6dc9f7fe86a4",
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
