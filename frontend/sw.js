/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-ac9a2beed166";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=ac9a2beed166",
  "/static/roles.js?v=ac9a2beed166",
  "/static/ui.js?v=ac9a2beed166",
  "/static/app.js?v=ac9a2beed166",
  "/static/rooms.js?v=ac9a2beed166",
  "/static/qr.js?v=ac9a2beed166",
  "/static/bookings.js?v=ac9a2beed166",
  "/static/allocation.js?v=ac9a2beed166",
  "/static/exams.js?v=ac9a2beed166",
  "/static/agent.js?v=ac9a2beed166",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=ac9a2beed166",
  "/static/plan_view.js?v=ac9a2beed166",
  "/static/places.js?v=ac9a2beed166",
  "/static/buildings.js?v=ac9a2beed166",
  "/static/building_plans.js?v=ac9a2beed166",
  "/static/campus_map.js?v=ac9a2beed166",
  "/static/architect.js?v=ac9a2beed166",
  "/static/way.js?v=ac9a2beed166",
  "/static/foresight.js?v=ac9a2beed166",
  "/static/tasks.js?v=ac9a2beed166",
  "/static/parts.js?v=ac9a2beed166",
  "/static/festive.js?v=ac9a2beed166",
  "/static/festive_edit.js?v=ac9a2beed166",
  "/static/year.js?v=ac9a2beed166",
  "/static/attendance.js?v=ac9a2beed166",
  "/static/repairs.js?v=ac9a2beed166",
  "/static/visitors.js?v=ac9a2beed166",
  "/static/assistant.js?v=ac9a2beed166",
  "/static/computers.js?v=ac9a2beed166",
  "/static/branches.js?v=ac9a2beed166",
  "/static/world.json",
  "/static/institution.js?v=ac9a2beed166",
  "/static/people.js?v=ac9a2beed166",
  "/static/platform.js?v=ac9a2beed166",
  "/static/platform_access.js?v=ac9a2beed166",
  "/static/advanced.js?v=ac9a2beed166",
  "/static/workspace_spatial.js?v=ac9a2beed166",
  "/static/vertical_and_upgrades.js?v=ac9a2beed166",
  "/static/voice_assistant.js?v=ac9a2beed166",
  "/static/kiosk.js?v=ac9a2beed166",
  "/static/kiosk.css?v=ac9a2beed166",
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
