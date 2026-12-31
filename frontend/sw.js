/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-ecba3f7d732a";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=ecba3f7d732a",
  "/static/roles.js?v=ecba3f7d732a",
  "/static/ui.js?v=ecba3f7d732a",
  "/static/app.js?v=ecba3f7d732a",
  "/static/rooms.js?v=ecba3f7d732a",
  "/static/qr.js?v=ecba3f7d732a",
  "/static/bookings.js?v=ecba3f7d732a",
  "/static/allocation.js?v=ecba3f7d732a",
  "/static/exams.js?v=ecba3f7d732a",
  "/static/agent.js?v=ecba3f7d732a",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=ecba3f7d732a",
  "/static/plan_view.js?v=ecba3f7d732a",
  "/static/places.js?v=ecba3f7d732a",
  "/static/buildings.js?v=ecba3f7d732a",
  "/static/building_plans.js?v=ecba3f7d732a",
  "/static/way.js?v=ecba3f7d732a",
  "/static/foresight.js?v=ecba3f7d732a",
  "/static/tasks.js?v=ecba3f7d732a",
  "/static/parts.js?v=ecba3f7d732a",
  "/static/festive.js?v=ecba3f7d732a",
  "/static/festive_edit.js?v=ecba3f7d732a",
  "/static/year.js?v=ecba3f7d732a",
  "/static/attendance.js?v=ecba3f7d732a",
  "/static/repairs.js?v=ecba3f7d732a",
  "/static/visitors.js?v=ecba3f7d732a",
  "/static/assistant.js?v=ecba3f7d732a",
  "/static/computers.js?v=ecba3f7d732a",
  "/static/branches.js?v=ecba3f7d732a",
  "/static/world.json",
  "/static/institution.js?v=ecba3f7d732a",
  "/static/people.js?v=ecba3f7d732a",
  "/static/platform.js?v=ecba3f7d732a",
  "/static/platform_access.js?v=ecba3f7d732a",
  "/static/advanced.js?v=ecba3f7d732a",
  "/static/workspace_spatial.js?v=ecba3f7d732a",
  "/static/vertical_and_upgrades.js?v=ecba3f7d732a",
  "/static/voice_assistant.js?v=ecba3f7d732a",
  "/static/kiosk.js?v=ecba3f7d732a",
  "/static/kiosk.css?v=ecba3f7d732a",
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
