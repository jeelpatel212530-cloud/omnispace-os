/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-26eb8fa8d7df";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=26eb8fa8d7df",
  "/static/roles.js?v=26eb8fa8d7df",
  "/static/ui.js?v=26eb8fa8d7df",
  "/static/app.js?v=26eb8fa8d7df",
  "/static/rooms.js?v=26eb8fa8d7df",
  "/static/qr.js?v=26eb8fa8d7df",
  "/static/bookings.js?v=26eb8fa8d7df",
  "/static/allocation.js?v=26eb8fa8d7df",
  "/static/exams.js?v=26eb8fa8d7df",
  "/static/agent.js?v=26eb8fa8d7df",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=26eb8fa8d7df",
  "/static/plan_view.js?v=26eb8fa8d7df",
  "/static/places.js?v=26eb8fa8d7df",
  "/static/buildings.js?v=26eb8fa8d7df",
  "/static/building_plans.js?v=26eb8fa8d7df",
  "/static/way.js?v=26eb8fa8d7df",
  "/static/foresight.js?v=26eb8fa8d7df",
  "/static/tasks.js?v=26eb8fa8d7df",
  "/static/parts.js?v=26eb8fa8d7df",
  "/static/festive.js?v=26eb8fa8d7df",
  "/static/festive_edit.js?v=26eb8fa8d7df",
  "/static/year.js?v=26eb8fa8d7df",
  "/static/attendance.js?v=26eb8fa8d7df",
  "/static/repairs.js?v=26eb8fa8d7df",
  "/static/visitors.js?v=26eb8fa8d7df",
  "/static/assistant.js?v=26eb8fa8d7df",
  "/static/computers.js?v=26eb8fa8d7df",
  "/static/branches.js?v=26eb8fa8d7df",
  "/static/world.json",
  "/static/institution.js?v=26eb8fa8d7df",
  "/static/people.js?v=26eb8fa8d7df",
  "/static/platform.js?v=26eb8fa8d7df",
  "/static/platform_access.js?v=26eb8fa8d7df",
  "/static/advanced.js?v=26eb8fa8d7df",
  "/static/workspace_spatial.js?v=26eb8fa8d7df",
  "/static/vertical_and_upgrades.js?v=26eb8fa8d7df",
  "/static/voice_assistant.js?v=26eb8fa8d7df",
  "/static/kiosk.js?v=26eb8fa8d7df",
  "/static/kiosk.css?v=26eb8fa8d7df",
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
