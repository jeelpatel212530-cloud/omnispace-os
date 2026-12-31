/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-521c6999adbf";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=521c6999adbf",
  "/static/roles.js?v=521c6999adbf",
  "/static/ui.js?v=521c6999adbf",
  "/static/app.js?v=521c6999adbf",
  "/static/rooms.js?v=521c6999adbf",
  "/static/qr.js?v=521c6999adbf",
  "/static/bookings.js?v=521c6999adbf",
  "/static/allocation.js?v=521c6999adbf",
  "/static/exams.js?v=521c6999adbf",
  "/static/agent.js?v=521c6999adbf",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=521c6999adbf",
  "/static/plan_view.js?v=521c6999adbf",
  "/static/places.js?v=521c6999adbf",
  "/static/buildings.js?v=521c6999adbf",
  "/static/building_plans.js?v=521c6999adbf",
  "/static/way.js?v=521c6999adbf",
  "/static/foresight.js?v=521c6999adbf",
  "/static/tasks.js?v=521c6999adbf",
  "/static/parts.js?v=521c6999adbf",
  "/static/festive.js?v=521c6999adbf",
  "/static/festive_edit.js?v=521c6999adbf",
  "/static/year.js?v=521c6999adbf",
  "/static/attendance.js?v=521c6999adbf",
  "/static/repairs.js?v=521c6999adbf",
  "/static/visitors.js?v=521c6999adbf",
  "/static/assistant.js?v=521c6999adbf",
  "/static/computers.js?v=521c6999adbf",
  "/static/branches.js?v=521c6999adbf",
  "/static/world.json",
  "/static/institution.js?v=521c6999adbf",
  "/static/people.js?v=521c6999adbf",
  "/static/platform.js?v=521c6999adbf",
  "/static/platform_access.js?v=521c6999adbf",
  "/static/advanced.js?v=521c6999adbf",
  "/static/workspace_spatial.js?v=521c6999adbf",
  "/static/vertical_and_upgrades.js?v=521c6999adbf",
  "/static/voice_assistant.js?v=521c6999adbf",
  "/static/kiosk.js?v=521c6999adbf",
  "/static/kiosk.css?v=521c6999adbf",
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
