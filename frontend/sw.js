/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-4236b45ba20b";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=4236b45ba20b",
  "/static/roles.js?v=4236b45ba20b",
  "/static/ui.js?v=4236b45ba20b",
  "/static/app.js?v=4236b45ba20b",
  "/static/rooms.js?v=4236b45ba20b",
  "/static/qr.js?v=4236b45ba20b",
  "/static/bookings.js?v=4236b45ba20b",
  "/static/allocation.js?v=4236b45ba20b",
  "/static/exams.js?v=4236b45ba20b",
  "/static/agent.js?v=4236b45ba20b",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=4236b45ba20b",
  "/static/plan_view.js?v=4236b45ba20b",
  "/static/buildings.js?v=4236b45ba20b",
  "/static/building_plans.js?v=4236b45ba20b",
  "/static/way.js?v=4236b45ba20b",
  "/static/foresight.js?v=4236b45ba20b",
  "/static/tasks.js?v=4236b45ba20b",
  "/static/parts.js?v=4236b45ba20b",
  "/static/attendance.js?v=4236b45ba20b",
  "/static/repairs.js?v=4236b45ba20b",
  "/static/visitors.js?v=4236b45ba20b",
  "/static/assistant.js?v=4236b45ba20b",
  "/static/computers.js?v=4236b45ba20b",
  "/static/institution.js?v=4236b45ba20b",
  "/static/people.js?v=4236b45ba20b",
  "/static/platform.js?v=4236b45ba20b",
  "/static/platform_access.js?v=4236b45ba20b",
  "/static/advanced.js?v=4236b45ba20b",
  "/static/workspace_spatial.js?v=4236b45ba20b",
  "/static/vertical_and_upgrades.js?v=4236b45ba20b",
  "/static/voice_assistant.js?v=4236b45ba20b",
  "/static/kiosk.js?v=4236b45ba20b",
  "/static/kiosk.css?v=4236b45ba20b",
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
