/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-b49aaf41cc3e";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=b49aaf41cc3e",
  "/static/roles.js?v=b49aaf41cc3e",
  "/static/ui.js?v=b49aaf41cc3e",
  "/static/app.js?v=b49aaf41cc3e",
  "/static/rooms.js?v=b49aaf41cc3e",
  "/static/qr.js?v=b49aaf41cc3e",
  "/static/bookings.js?v=b49aaf41cc3e",
  "/static/allocation.js?v=b49aaf41cc3e",
  "/static/exams.js?v=b49aaf41cc3e",
  "/static/agent.js?v=b49aaf41cc3e",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=b49aaf41cc3e",
  "/static/plan_view.js?v=b49aaf41cc3e",
  "/static/places.js?v=b49aaf41cc3e",
  "/static/buildings.js?v=b49aaf41cc3e",
  "/static/building_plans.js?v=b49aaf41cc3e",
  "/static/way.js?v=b49aaf41cc3e",
  "/static/foresight.js?v=b49aaf41cc3e",
  "/static/tasks.js?v=b49aaf41cc3e",
  "/static/parts.js?v=b49aaf41cc3e",
  "/static/attendance.js?v=b49aaf41cc3e",
  "/static/repairs.js?v=b49aaf41cc3e",
  "/static/visitors.js?v=b49aaf41cc3e",
  "/static/assistant.js?v=b49aaf41cc3e",
  "/static/computers.js?v=b49aaf41cc3e",
  "/static/institution.js?v=b49aaf41cc3e",
  "/static/people.js?v=b49aaf41cc3e",
  "/static/platform.js?v=b49aaf41cc3e",
  "/static/platform_access.js?v=b49aaf41cc3e",
  "/static/advanced.js?v=b49aaf41cc3e",
  "/static/workspace_spatial.js?v=b49aaf41cc3e",
  "/static/vertical_and_upgrades.js?v=b49aaf41cc3e",
  "/static/voice_assistant.js?v=b49aaf41cc3e",
  "/static/kiosk.js?v=b49aaf41cc3e",
  "/static/kiosk.css?v=b49aaf41cc3e",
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
