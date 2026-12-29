/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-94cd40193d0f";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=94cd40193d0f",
  "/static/roles.js?v=94cd40193d0f",
  "/static/ui.js?v=94cd40193d0f",
  "/static/app.js?v=94cd40193d0f",
  "/static/rooms.js?v=94cd40193d0f",
  "/static/qr.js?v=94cd40193d0f",
  "/static/bookings.js?v=94cd40193d0f",
  "/static/allocation.js?v=94cd40193d0f",
  "/static/exams.js?v=94cd40193d0f",
  "/static/agent.js?v=94cd40193d0f",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=94cd40193d0f",
  "/static/plan_view.js?v=94cd40193d0f",
  "/static/places.js?v=94cd40193d0f",
  "/static/buildings.js?v=94cd40193d0f",
  "/static/building_plans.js?v=94cd40193d0f",
  "/static/way.js?v=94cd40193d0f",
  "/static/foresight.js?v=94cd40193d0f",
  "/static/tasks.js?v=94cd40193d0f",
  "/static/parts.js?v=94cd40193d0f",
  "/static/attendance.js?v=94cd40193d0f",
  "/static/repairs.js?v=94cd40193d0f",
  "/static/visitors.js?v=94cd40193d0f",
  "/static/assistant.js?v=94cd40193d0f",
  "/static/computers.js?v=94cd40193d0f",
  "/static/institution.js?v=94cd40193d0f",
  "/static/people.js?v=94cd40193d0f",
  "/static/platform.js?v=94cd40193d0f",
  "/static/platform_access.js?v=94cd40193d0f",
  "/static/advanced.js?v=94cd40193d0f",
  "/static/workspace_spatial.js?v=94cd40193d0f",
  "/static/vertical_and_upgrades.js?v=94cd40193d0f",
  "/static/voice_assistant.js?v=94cd40193d0f",
  "/static/kiosk.js?v=94cd40193d0f",
  "/static/kiosk.css?v=94cd40193d0f",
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
