/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-299c3822035c";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=299c3822035c",
  "/static/roles.js?v=299c3822035c",
  "/static/ui.js?v=299c3822035c",
  "/static/app.js?v=299c3822035c",
  "/static/rooms.js?v=299c3822035c",
  "/static/qr.js?v=299c3822035c",
  "/static/bookings.js?v=299c3822035c",
  "/static/allocation.js?v=299c3822035c",
  "/static/exams.js?v=299c3822035c",
  "/static/agent.js?v=299c3822035c",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=299c3822035c",
  "/static/plan_view.js?v=299c3822035c",
  "/static/places.js?v=299c3822035c",
  "/static/buildings.js?v=299c3822035c",
  "/static/building_plans.js?v=299c3822035c",
  "/static/way.js?v=299c3822035c",
  "/static/foresight.js?v=299c3822035c",
  "/static/tasks.js?v=299c3822035c",
  "/static/parts.js?v=299c3822035c",
  "/static/attendance.js?v=299c3822035c",
  "/static/repairs.js?v=299c3822035c",
  "/static/visitors.js?v=299c3822035c",
  "/static/assistant.js?v=299c3822035c",
  "/static/computers.js?v=299c3822035c",
  "/static/institution.js?v=299c3822035c",
  "/static/people.js?v=299c3822035c",
  "/static/platform.js?v=299c3822035c",
  "/static/platform_access.js?v=299c3822035c",
  "/static/advanced.js?v=299c3822035c",
  "/static/workspace_spatial.js?v=299c3822035c",
  "/static/vertical_and_upgrades.js?v=299c3822035c",
  "/static/voice_assistant.js?v=299c3822035c",
  "/static/kiosk.js?v=299c3822035c",
  "/static/kiosk.css?v=299c3822035c",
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
