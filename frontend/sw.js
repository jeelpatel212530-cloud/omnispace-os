/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-548f68759b6a";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=548f68759b6a",
  "/static/roles.js?v=548f68759b6a",
  "/static/ui.js?v=548f68759b6a",
  "/static/app.js?v=548f68759b6a",
  "/static/rooms.js?v=548f68759b6a",
  "/static/qr.js?v=548f68759b6a",
  "/static/bookings.js?v=548f68759b6a",
  "/static/allocation.js?v=548f68759b6a",
  "/static/exams.js?v=548f68759b6a",
  "/static/agent.js?v=548f68759b6a",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=548f68759b6a",
  "/static/buildings.js?v=548f68759b6a",
  "/static/building_plans.js?v=548f68759b6a",
  "/static/foresight.js?v=548f68759b6a",
  "/static/tasks.js?v=548f68759b6a",
  "/static/parts.js?v=548f68759b6a",
  "/static/attendance.js?v=548f68759b6a",
  "/static/repairs.js?v=548f68759b6a",
  "/static/visitors.js?v=548f68759b6a",
  "/static/assistant.js?v=548f68759b6a",
  "/static/institution.js?v=548f68759b6a",
  "/static/people.js?v=548f68759b6a",
  "/static/platform.js?v=548f68759b6a",
  "/static/platform_access.js?v=548f68759b6a",
  "/static/advanced.js?v=548f68759b6a",
  "/static/workspace_spatial.js?v=548f68759b6a",
  "/static/vertical_and_upgrades.js?v=548f68759b6a",
  "/static/voice_assistant.js?v=548f68759b6a",
  "/static/kiosk.js?v=548f68759b6a",
  "/static/kiosk.css?v=548f68759b6a",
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
