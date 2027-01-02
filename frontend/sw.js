/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-e3289a09a86b";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=e3289a09a86b",
  "/static/roles.js?v=e3289a09a86b",
  "/static/ui.js?v=e3289a09a86b",
  "/static/app.js?v=e3289a09a86b",
  "/static/rooms.js?v=e3289a09a86b",
  "/static/qr.js?v=e3289a09a86b",
  "/static/bookings.js?v=e3289a09a86b",
  "/static/allocation.js?v=e3289a09a86b",
  "/static/exams.js?v=e3289a09a86b",
  "/static/agent.js?v=e3289a09a86b",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=e3289a09a86b",
  "/static/plan_view.js?v=e3289a09a86b",
  "/static/places.js?v=e3289a09a86b",
  "/static/buildings.js?v=e3289a09a86b",
  "/static/building_plans.js?v=e3289a09a86b",
  "/static/campus_map.js?v=e3289a09a86b",
  "/static/architect.js?v=e3289a09a86b",
  "/static/way.js?v=e3289a09a86b",
  "/static/foresight.js?v=e3289a09a86b",
  "/static/tasks.js?v=e3289a09a86b",
  "/static/parts.js?v=e3289a09a86b",
  "/static/festive.js?v=e3289a09a86b",
  "/static/festive_edit.js?v=e3289a09a86b",
  "/static/year.js?v=e3289a09a86b",
  "/static/attendance.js?v=e3289a09a86b",
  "/static/repairs.js?v=e3289a09a86b",
  "/static/visitors.js?v=e3289a09a86b",
  "/static/assistant.js?v=e3289a09a86b",
  "/static/computers.js?v=e3289a09a86b",
  "/static/branches.js?v=e3289a09a86b",
  "/static/world.json",
  "/static/institution.js?v=e3289a09a86b",
  "/static/people.js?v=e3289a09a86b",
  "/static/platform.js?v=e3289a09a86b",
  "/static/platform_access.js?v=e3289a09a86b",
  "/static/advanced.js?v=e3289a09a86b",
  "/static/workspace_spatial.js?v=e3289a09a86b",
  "/static/vertical_and_upgrades.js?v=e3289a09a86b",
  "/static/voice_assistant.js?v=e3289a09a86b",
  "/static/kiosk.js?v=e3289a09a86b",
  "/static/kiosk.css?v=e3289a09a86b",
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
