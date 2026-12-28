/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-bf5d6155d885";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=bf5d6155d885",
  "/static/roles.js?v=bf5d6155d885",
  "/static/ui.js?v=bf5d6155d885",
  "/static/app.js?v=bf5d6155d885",
  "/static/rooms.js?v=bf5d6155d885",
  "/static/qr.js?v=bf5d6155d885",
  "/static/bookings.js?v=bf5d6155d885",
  "/static/allocation.js?v=bf5d6155d885",
  "/static/exams.js?v=bf5d6155d885",
  "/static/agent.js?v=bf5d6155d885",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=bf5d6155d885",
  "/static/plan_view.js?v=bf5d6155d885",
  "/static/buildings.js?v=bf5d6155d885",
  "/static/building_plans.js?v=bf5d6155d885",
  "/static/way.js?v=bf5d6155d885",
  "/static/foresight.js?v=bf5d6155d885",
  "/static/tasks.js?v=bf5d6155d885",
  "/static/parts.js?v=bf5d6155d885",
  "/static/attendance.js?v=bf5d6155d885",
  "/static/repairs.js?v=bf5d6155d885",
  "/static/visitors.js?v=bf5d6155d885",
  "/static/assistant.js?v=bf5d6155d885",
  "/static/institution.js?v=bf5d6155d885",
  "/static/people.js?v=bf5d6155d885",
  "/static/platform.js?v=bf5d6155d885",
  "/static/platform_access.js?v=bf5d6155d885",
  "/static/advanced.js?v=bf5d6155d885",
  "/static/workspace_spatial.js?v=bf5d6155d885",
  "/static/vertical_and_upgrades.js?v=bf5d6155d885",
  "/static/voice_assistant.js?v=bf5d6155d885",
  "/static/kiosk.js?v=bf5d6155d885",
  "/static/kiosk.css?v=bf5d6155d885",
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
