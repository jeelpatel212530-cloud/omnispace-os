/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-c2596b64f783";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=c2596b64f783",
  "/static/roles.js?v=c2596b64f783",
  "/static/ui.js?v=c2596b64f783",
  "/static/app.js?v=c2596b64f783",
  "/static/rooms.js?v=c2596b64f783",
  "/static/qr.js?v=c2596b64f783",
  "/static/bookings.js?v=c2596b64f783",
  "/static/allocation.js?v=c2596b64f783",
  "/static/exams.js?v=c2596b64f783",
  "/static/agent.js?v=c2596b64f783",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=c2596b64f783",
  "/static/plan_view.js?v=c2596b64f783",
  "/static/places.js?v=c2596b64f783",
  "/static/buildings.js?v=c2596b64f783",
  "/static/building_plans.js?v=c2596b64f783",
  "/static/way.js?v=c2596b64f783",
  "/static/foresight.js?v=c2596b64f783",
  "/static/tasks.js?v=c2596b64f783",
  "/static/parts.js?v=c2596b64f783",
  "/static/festive.js?v=c2596b64f783",
  "/static/festive_edit.js?v=c2596b64f783",
  "/static/year.js?v=c2596b64f783",
  "/static/attendance.js?v=c2596b64f783",
  "/static/repairs.js?v=c2596b64f783",
  "/static/visitors.js?v=c2596b64f783",
  "/static/assistant.js?v=c2596b64f783",
  "/static/computers.js?v=c2596b64f783",
  "/static/branches.js?v=c2596b64f783",
  "/static/world.json",
  "/static/institution.js?v=c2596b64f783",
  "/static/people.js?v=c2596b64f783",
  "/static/platform.js?v=c2596b64f783",
  "/static/platform_access.js?v=c2596b64f783",
  "/static/advanced.js?v=c2596b64f783",
  "/static/workspace_spatial.js?v=c2596b64f783",
  "/static/vertical_and_upgrades.js?v=c2596b64f783",
  "/static/voice_assistant.js?v=c2596b64f783",
  "/static/kiosk.js?v=c2596b64f783",
  "/static/kiosk.css?v=c2596b64f783",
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
