/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-a1b84b6a0c3b";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=a1b84b6a0c3b",
  "/static/roles.js?v=a1b84b6a0c3b",
  "/static/ui.js?v=a1b84b6a0c3b",
  "/static/app.js?v=a1b84b6a0c3b",
  "/static/rooms.js?v=a1b84b6a0c3b",
  "/static/qr.js?v=a1b84b6a0c3b",
  "/static/bookings.js?v=a1b84b6a0c3b",
  "/static/allocation.js?v=a1b84b6a0c3b",
  "/static/exams.js?v=a1b84b6a0c3b",
  "/static/agent.js?v=a1b84b6a0c3b",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=a1b84b6a0c3b",
  "/static/plan_view.js?v=a1b84b6a0c3b",
  "/static/places.js?v=a1b84b6a0c3b",
  "/static/buildings.js?v=a1b84b6a0c3b",
  "/static/building_plans.js?v=a1b84b6a0c3b",
  "/static/way.js?v=a1b84b6a0c3b",
  "/static/foresight.js?v=a1b84b6a0c3b",
  "/static/tasks.js?v=a1b84b6a0c3b",
  "/static/parts.js?v=a1b84b6a0c3b",
  "/static/festive.js?v=a1b84b6a0c3b",
  "/static/festive_edit.js?v=a1b84b6a0c3b",
  "/static/year.js?v=a1b84b6a0c3b",
  "/static/attendance.js?v=a1b84b6a0c3b",
  "/static/repairs.js?v=a1b84b6a0c3b",
  "/static/visitors.js?v=a1b84b6a0c3b",
  "/static/assistant.js?v=a1b84b6a0c3b",
  "/static/computers.js?v=a1b84b6a0c3b",
  "/static/branches.js?v=a1b84b6a0c3b",
  "/static/world.json",
  "/static/institution.js?v=a1b84b6a0c3b",
  "/static/people.js?v=a1b84b6a0c3b",
  "/static/platform.js?v=a1b84b6a0c3b",
  "/static/platform_access.js?v=a1b84b6a0c3b",
  "/static/advanced.js?v=a1b84b6a0c3b",
  "/static/workspace_spatial.js?v=a1b84b6a0c3b",
  "/static/vertical_and_upgrades.js?v=a1b84b6a0c3b",
  "/static/voice_assistant.js?v=a1b84b6a0c3b",
  "/static/kiosk.js?v=a1b84b6a0c3b",
  "/static/kiosk.css?v=a1b84b6a0c3b",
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
