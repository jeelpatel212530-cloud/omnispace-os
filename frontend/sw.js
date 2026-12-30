/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-ee2729d54be0";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=ee2729d54be0",
  "/static/roles.js?v=ee2729d54be0",
  "/static/ui.js?v=ee2729d54be0",
  "/static/app.js?v=ee2729d54be0",
  "/static/rooms.js?v=ee2729d54be0",
  "/static/qr.js?v=ee2729d54be0",
  "/static/bookings.js?v=ee2729d54be0",
  "/static/allocation.js?v=ee2729d54be0",
  "/static/exams.js?v=ee2729d54be0",
  "/static/agent.js?v=ee2729d54be0",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=ee2729d54be0",
  "/static/plan_view.js?v=ee2729d54be0",
  "/static/places.js?v=ee2729d54be0",
  "/static/buildings.js?v=ee2729d54be0",
  "/static/building_plans.js?v=ee2729d54be0",
  "/static/way.js?v=ee2729d54be0",
  "/static/foresight.js?v=ee2729d54be0",
  "/static/tasks.js?v=ee2729d54be0",
  "/static/parts.js?v=ee2729d54be0",
  "/static/festive.js?v=ee2729d54be0",
  "/static/festive_edit.js?v=ee2729d54be0",
  "/static/year.js?v=ee2729d54be0",
  "/static/attendance.js?v=ee2729d54be0",
  "/static/repairs.js?v=ee2729d54be0",
  "/static/visitors.js?v=ee2729d54be0",
  "/static/assistant.js?v=ee2729d54be0",
  "/static/computers.js?v=ee2729d54be0",
  "/static/institution.js?v=ee2729d54be0",
  "/static/people.js?v=ee2729d54be0",
  "/static/platform.js?v=ee2729d54be0",
  "/static/platform_access.js?v=ee2729d54be0",
  "/static/advanced.js?v=ee2729d54be0",
  "/static/workspace_spatial.js?v=ee2729d54be0",
  "/static/vertical_and_upgrades.js?v=ee2729d54be0",
  "/static/voice_assistant.js?v=ee2729d54be0",
  "/static/kiosk.js?v=ee2729d54be0",
  "/static/kiosk.css?v=ee2729d54be0",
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
