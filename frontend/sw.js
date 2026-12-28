/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-a0c6955db0b6";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=a0c6955db0b6",
  "/static/roles.js?v=a0c6955db0b6",
  "/static/ui.js?v=a0c6955db0b6",
  "/static/app.js?v=a0c6955db0b6",
  "/static/rooms.js?v=a0c6955db0b6",
  "/static/qr.js?v=a0c6955db0b6",
  "/static/bookings.js?v=a0c6955db0b6",
  "/static/allocation.js?v=a0c6955db0b6",
  "/static/exams.js?v=a0c6955db0b6",
  "/static/agent.js?v=a0c6955db0b6",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=a0c6955db0b6",
  "/static/plan_view.js?v=a0c6955db0b6",
  "/static/buildings.js?v=a0c6955db0b6",
  "/static/building_plans.js?v=a0c6955db0b6",
  "/static/way.js?v=a0c6955db0b6",
  "/static/foresight.js?v=a0c6955db0b6",
  "/static/tasks.js?v=a0c6955db0b6",
  "/static/parts.js?v=a0c6955db0b6",
  "/static/attendance.js?v=a0c6955db0b6",
  "/static/repairs.js?v=a0c6955db0b6",
  "/static/visitors.js?v=a0c6955db0b6",
  "/static/assistant.js?v=a0c6955db0b6",
  "/static/computers.js?v=a0c6955db0b6",
  "/static/institution.js?v=a0c6955db0b6",
  "/static/people.js?v=a0c6955db0b6",
  "/static/platform.js?v=a0c6955db0b6",
  "/static/platform_access.js?v=a0c6955db0b6",
  "/static/advanced.js?v=a0c6955db0b6",
  "/static/workspace_spatial.js?v=a0c6955db0b6",
  "/static/vertical_and_upgrades.js?v=a0c6955db0b6",
  "/static/voice_assistant.js?v=a0c6955db0b6",
  "/static/kiosk.js?v=a0c6955db0b6",
  "/static/kiosk.css?v=a0c6955db0b6",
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
