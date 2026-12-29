/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-83e2928a051e";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=83e2928a051e",
  "/static/roles.js?v=83e2928a051e",
  "/static/ui.js?v=83e2928a051e",
  "/static/app.js?v=83e2928a051e",
  "/static/rooms.js?v=83e2928a051e",
  "/static/qr.js?v=83e2928a051e",
  "/static/bookings.js?v=83e2928a051e",
  "/static/allocation.js?v=83e2928a051e",
  "/static/exams.js?v=83e2928a051e",
  "/static/agent.js?v=83e2928a051e",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=83e2928a051e",
  "/static/plan_view.js?v=83e2928a051e",
  "/static/buildings.js?v=83e2928a051e",
  "/static/building_plans.js?v=83e2928a051e",
  "/static/way.js?v=83e2928a051e",
  "/static/foresight.js?v=83e2928a051e",
  "/static/tasks.js?v=83e2928a051e",
  "/static/parts.js?v=83e2928a051e",
  "/static/attendance.js?v=83e2928a051e",
  "/static/repairs.js?v=83e2928a051e",
  "/static/visitors.js?v=83e2928a051e",
  "/static/assistant.js?v=83e2928a051e",
  "/static/computers.js?v=83e2928a051e",
  "/static/institution.js?v=83e2928a051e",
  "/static/people.js?v=83e2928a051e",
  "/static/platform.js?v=83e2928a051e",
  "/static/platform_access.js?v=83e2928a051e",
  "/static/advanced.js?v=83e2928a051e",
  "/static/workspace_spatial.js?v=83e2928a051e",
  "/static/vertical_and_upgrades.js?v=83e2928a051e",
  "/static/voice_assistant.js?v=83e2928a051e",
  "/static/kiosk.js?v=83e2928a051e",
  "/static/kiosk.css?v=83e2928a051e",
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
