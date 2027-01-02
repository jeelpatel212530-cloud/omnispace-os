/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-231493ba2609";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=231493ba2609",
  "/static/roles.js?v=231493ba2609",
  "/static/ui.js?v=231493ba2609",
  "/static/app.js?v=231493ba2609",
  "/static/rooms.js?v=231493ba2609",
  "/static/qr.js?v=231493ba2609",
  "/static/bookings.js?v=231493ba2609",
  "/static/allocation.js?v=231493ba2609",
  "/static/exams.js?v=231493ba2609",
  "/static/agent.js?v=231493ba2609",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=231493ba2609",
  "/static/plan_view.js?v=231493ba2609",
  "/static/places.js?v=231493ba2609",
  "/static/buildings.js?v=231493ba2609",
  "/static/building_plans.js?v=231493ba2609",
  "/static/campus_map.js?v=231493ba2609",
  "/static/architect.js?v=231493ba2609",
  "/static/way.js?v=231493ba2609",
  "/static/foresight.js?v=231493ba2609",
  "/static/tasks.js?v=231493ba2609",
  "/static/parts.js?v=231493ba2609",
  "/static/festive.js?v=231493ba2609",
  "/static/festive_edit.js?v=231493ba2609",
  "/static/year.js?v=231493ba2609",
  "/static/attendance.js?v=231493ba2609",
  "/static/repairs.js?v=231493ba2609",
  "/static/visitors.js?v=231493ba2609",
  "/static/assistant.js?v=231493ba2609",
  "/static/computers.js?v=231493ba2609",
  "/static/branches.js?v=231493ba2609",
  "/static/world.json",
  "/static/institution.js?v=231493ba2609",
  "/static/people.js?v=231493ba2609",
  "/static/platform.js?v=231493ba2609",
  "/static/platform_access.js?v=231493ba2609",
  "/static/advanced.js?v=231493ba2609",
  "/static/workspace_spatial.js?v=231493ba2609",
  "/static/vertical_and_upgrades.js?v=231493ba2609",
  "/static/voice_assistant.js?v=231493ba2609",
  "/static/kiosk.js?v=231493ba2609",
  "/static/kiosk.css?v=231493ba2609",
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
