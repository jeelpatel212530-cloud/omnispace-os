/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-318a3dfb046f";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=318a3dfb046f",
  "/static/roles.js?v=318a3dfb046f",
  "/static/ui.js?v=318a3dfb046f",
  "/static/app.js?v=318a3dfb046f",
  "/static/rooms.js?v=318a3dfb046f",
  "/static/qr.js?v=318a3dfb046f",
  "/static/bookings.js?v=318a3dfb046f",
  "/static/allocation.js?v=318a3dfb046f",
  "/static/exams.js?v=318a3dfb046f",
  "/static/agent.js?v=318a3dfb046f",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=318a3dfb046f",
  "/static/buildings.js?v=318a3dfb046f",
  "/static/building_plans.js?v=318a3dfb046f",
  "/static/foresight.js?v=318a3dfb046f",
  "/static/tasks.js?v=318a3dfb046f",
  "/static/parts.js?v=318a3dfb046f",
  "/static/attendance.js?v=318a3dfb046f",
  "/static/repairs.js?v=318a3dfb046f",
  "/static/visitors.js?v=318a3dfb046f",
  "/static/assistant.js?v=318a3dfb046f",
  "/static/institution.js?v=318a3dfb046f",
  "/static/people.js?v=318a3dfb046f",
  "/static/platform.js?v=318a3dfb046f",
  "/static/platform_access.js?v=318a3dfb046f",
  "/static/advanced.js?v=318a3dfb046f",
  "/static/workspace_spatial.js?v=318a3dfb046f",
  "/static/vertical_and_upgrades.js?v=318a3dfb046f",
  "/static/voice_assistant.js?v=318a3dfb046f",
  "/static/kiosk.js?v=318a3dfb046f",
  "/static/kiosk.css?v=318a3dfb046f",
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
