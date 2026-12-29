/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-0e54fe19a9bc";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=0e54fe19a9bc",
  "/static/roles.js?v=0e54fe19a9bc",
  "/static/ui.js?v=0e54fe19a9bc",
  "/static/app.js?v=0e54fe19a9bc",
  "/static/rooms.js?v=0e54fe19a9bc",
  "/static/qr.js?v=0e54fe19a9bc",
  "/static/bookings.js?v=0e54fe19a9bc",
  "/static/allocation.js?v=0e54fe19a9bc",
  "/static/exams.js?v=0e54fe19a9bc",
  "/static/agent.js?v=0e54fe19a9bc",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=0e54fe19a9bc",
  "/static/plan_view.js?v=0e54fe19a9bc",
  "/static/places.js?v=0e54fe19a9bc",
  "/static/buildings.js?v=0e54fe19a9bc",
  "/static/building_plans.js?v=0e54fe19a9bc",
  "/static/way.js?v=0e54fe19a9bc",
  "/static/foresight.js?v=0e54fe19a9bc",
  "/static/tasks.js?v=0e54fe19a9bc",
  "/static/parts.js?v=0e54fe19a9bc",
  "/static/attendance.js?v=0e54fe19a9bc",
  "/static/repairs.js?v=0e54fe19a9bc",
  "/static/visitors.js?v=0e54fe19a9bc",
  "/static/assistant.js?v=0e54fe19a9bc",
  "/static/computers.js?v=0e54fe19a9bc",
  "/static/institution.js?v=0e54fe19a9bc",
  "/static/people.js?v=0e54fe19a9bc",
  "/static/platform.js?v=0e54fe19a9bc",
  "/static/platform_access.js?v=0e54fe19a9bc",
  "/static/advanced.js?v=0e54fe19a9bc",
  "/static/workspace_spatial.js?v=0e54fe19a9bc",
  "/static/vertical_and_upgrades.js?v=0e54fe19a9bc",
  "/static/voice_assistant.js?v=0e54fe19a9bc",
  "/static/kiosk.js?v=0e54fe19a9bc",
  "/static/kiosk.css?v=0e54fe19a9bc",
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
