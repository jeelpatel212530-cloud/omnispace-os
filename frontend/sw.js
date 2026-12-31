/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-ca6ac0b943b1";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=ca6ac0b943b1",
  "/static/roles.js?v=ca6ac0b943b1",
  "/static/ui.js?v=ca6ac0b943b1",
  "/static/app.js?v=ca6ac0b943b1",
  "/static/rooms.js?v=ca6ac0b943b1",
  "/static/qr.js?v=ca6ac0b943b1",
  "/static/bookings.js?v=ca6ac0b943b1",
  "/static/allocation.js?v=ca6ac0b943b1",
  "/static/exams.js?v=ca6ac0b943b1",
  "/static/agent.js?v=ca6ac0b943b1",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=ca6ac0b943b1",
  "/static/plan_view.js?v=ca6ac0b943b1",
  "/static/places.js?v=ca6ac0b943b1",
  "/static/buildings.js?v=ca6ac0b943b1",
  "/static/building_plans.js?v=ca6ac0b943b1",
  "/static/way.js?v=ca6ac0b943b1",
  "/static/foresight.js?v=ca6ac0b943b1",
  "/static/tasks.js?v=ca6ac0b943b1",
  "/static/parts.js?v=ca6ac0b943b1",
  "/static/festive.js?v=ca6ac0b943b1",
  "/static/festive_edit.js?v=ca6ac0b943b1",
  "/static/year.js?v=ca6ac0b943b1",
  "/static/attendance.js?v=ca6ac0b943b1",
  "/static/repairs.js?v=ca6ac0b943b1",
  "/static/visitors.js?v=ca6ac0b943b1",
  "/static/assistant.js?v=ca6ac0b943b1",
  "/static/computers.js?v=ca6ac0b943b1",
  "/static/branches.js?v=ca6ac0b943b1",
  "/static/world.json",
  "/static/institution.js?v=ca6ac0b943b1",
  "/static/people.js?v=ca6ac0b943b1",
  "/static/platform.js?v=ca6ac0b943b1",
  "/static/platform_access.js?v=ca6ac0b943b1",
  "/static/advanced.js?v=ca6ac0b943b1",
  "/static/workspace_spatial.js?v=ca6ac0b943b1",
  "/static/vertical_and_upgrades.js?v=ca6ac0b943b1",
  "/static/voice_assistant.js?v=ca6ac0b943b1",
  "/static/kiosk.js?v=ca6ac0b943b1",
  "/static/kiosk.css?v=ca6ac0b943b1",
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
