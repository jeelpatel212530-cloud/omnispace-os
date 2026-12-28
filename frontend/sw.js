/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-f0a3afabd477";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=f0a3afabd477",
  "/static/roles.js?v=f0a3afabd477",
  "/static/ui.js?v=f0a3afabd477",
  "/static/app.js?v=f0a3afabd477",
  "/static/rooms.js?v=f0a3afabd477",
  "/static/qr.js?v=f0a3afabd477",
  "/static/bookings.js?v=f0a3afabd477",
  "/static/allocation.js?v=f0a3afabd477",
  "/static/exams.js?v=f0a3afabd477",
  "/static/agent.js?v=f0a3afabd477",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=f0a3afabd477",
  "/static/plan_view.js?v=f0a3afabd477",
  "/static/buildings.js?v=f0a3afabd477",
  "/static/building_plans.js?v=f0a3afabd477",
  "/static/way.js?v=f0a3afabd477",
  "/static/foresight.js?v=f0a3afabd477",
  "/static/tasks.js?v=f0a3afabd477",
  "/static/parts.js?v=f0a3afabd477",
  "/static/attendance.js?v=f0a3afabd477",
  "/static/repairs.js?v=f0a3afabd477",
  "/static/visitors.js?v=f0a3afabd477",
  "/static/assistant.js?v=f0a3afabd477",
  "/static/computers.js?v=f0a3afabd477",
  "/static/institution.js?v=f0a3afabd477",
  "/static/people.js?v=f0a3afabd477",
  "/static/platform.js?v=f0a3afabd477",
  "/static/platform_access.js?v=f0a3afabd477",
  "/static/advanced.js?v=f0a3afabd477",
  "/static/workspace_spatial.js?v=f0a3afabd477",
  "/static/vertical_and_upgrades.js?v=f0a3afabd477",
  "/static/voice_assistant.js?v=f0a3afabd477",
  "/static/kiosk.js?v=f0a3afabd477",
  "/static/kiosk.css?v=f0a3afabd477",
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
