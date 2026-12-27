/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-d7d6d2bdd547";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=d7d6d2bdd547",
  "/static/roles.js?v=d7d6d2bdd547",
  "/static/ui.js?v=d7d6d2bdd547",
  "/static/app.js?v=d7d6d2bdd547",
  "/static/rooms.js?v=d7d6d2bdd547",
  "/static/qr.js?v=d7d6d2bdd547",
  "/static/bookings.js?v=d7d6d2bdd547",
  "/static/allocation.js?v=d7d6d2bdd547",
  "/static/exams.js?v=d7d6d2bdd547",
  "/static/agent.js?v=d7d6d2bdd547",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=d7d6d2bdd547",
  "/static/buildings.js?v=d7d6d2bdd547",
  "/static/building_plans.js?v=d7d6d2bdd547",
  "/static/attendance.js?v=d7d6d2bdd547",
  "/static/repairs.js?v=d7d6d2bdd547",
  "/static/visitors.js?v=d7d6d2bdd547",
  "/static/assistant.js?v=d7d6d2bdd547",
  "/static/institution.js?v=d7d6d2bdd547",
  "/static/people.js?v=d7d6d2bdd547",
  "/static/platform.js?v=d7d6d2bdd547",
  "/static/platform_access.js?v=d7d6d2bdd547",
  "/static/advanced.js?v=d7d6d2bdd547",
  "/static/workspace_spatial.js?v=d7d6d2bdd547",
  "/static/vertical_and_upgrades.js?v=d7d6d2bdd547",
  "/static/voice_assistant.js?v=d7d6d2bdd547",
  "/static/kiosk.js?v=d7d6d2bdd547",
  "/static/kiosk.css?v=d7d6d2bdd547",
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
