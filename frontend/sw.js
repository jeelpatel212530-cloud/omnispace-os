/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-5c847ad21a9d";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=5c847ad21a9d",
  "/static/roles.js?v=5c847ad21a9d",
  "/static/ui.js?v=5c847ad21a9d",
  "/static/app.js?v=5c847ad21a9d",
  "/static/rooms.js?v=5c847ad21a9d",
  "/static/qr.js?v=5c847ad21a9d",
  "/static/bookings.js?v=5c847ad21a9d",
  "/static/allocation.js?v=5c847ad21a9d",
  "/static/exams.js?v=5c847ad21a9d",
  "/static/agent.js?v=5c847ad21a9d",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=5c847ad21a9d",
  "/static/plan_view.js?v=5c847ad21a9d",
  "/static/buildings.js?v=5c847ad21a9d",
  "/static/building_plans.js?v=5c847ad21a9d",
  "/static/way.js?v=5c847ad21a9d",
  "/static/foresight.js?v=5c847ad21a9d",
  "/static/tasks.js?v=5c847ad21a9d",
  "/static/parts.js?v=5c847ad21a9d",
  "/static/attendance.js?v=5c847ad21a9d",
  "/static/repairs.js?v=5c847ad21a9d",
  "/static/visitors.js?v=5c847ad21a9d",
  "/static/assistant.js?v=5c847ad21a9d",
  "/static/computers.js?v=5c847ad21a9d",
  "/static/institution.js?v=5c847ad21a9d",
  "/static/people.js?v=5c847ad21a9d",
  "/static/platform.js?v=5c847ad21a9d",
  "/static/platform_access.js?v=5c847ad21a9d",
  "/static/advanced.js?v=5c847ad21a9d",
  "/static/workspace_spatial.js?v=5c847ad21a9d",
  "/static/vertical_and_upgrades.js?v=5c847ad21a9d",
  "/static/voice_assistant.js?v=5c847ad21a9d",
  "/static/kiosk.js?v=5c847ad21a9d",
  "/static/kiosk.css?v=5c847ad21a9d",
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
