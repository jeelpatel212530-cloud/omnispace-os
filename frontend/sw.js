/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-ac833d81066f";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=ac833d81066f",
  "/static/roles.js?v=ac833d81066f",
  "/static/ui.js?v=ac833d81066f",
  "/static/app.js?v=ac833d81066f",
  "/static/rooms.js?v=ac833d81066f",
  "/static/qr.js?v=ac833d81066f",
  "/static/bookings.js?v=ac833d81066f",
  "/static/allocation.js?v=ac833d81066f",
  "/static/exams.js?v=ac833d81066f",
  "/static/agent.js?v=ac833d81066f",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=ac833d81066f",
  "/static/plan_view.js?v=ac833d81066f",
  "/static/places.js?v=ac833d81066f",
  "/static/buildings.js?v=ac833d81066f",
  "/static/building_plans.js?v=ac833d81066f",
  "/static/way.js?v=ac833d81066f",
  "/static/foresight.js?v=ac833d81066f",
  "/static/tasks.js?v=ac833d81066f",
  "/static/parts.js?v=ac833d81066f",
  "/static/attendance.js?v=ac833d81066f",
  "/static/repairs.js?v=ac833d81066f",
  "/static/visitors.js?v=ac833d81066f",
  "/static/assistant.js?v=ac833d81066f",
  "/static/computers.js?v=ac833d81066f",
  "/static/institution.js?v=ac833d81066f",
  "/static/people.js?v=ac833d81066f",
  "/static/platform.js?v=ac833d81066f",
  "/static/platform_access.js?v=ac833d81066f",
  "/static/advanced.js?v=ac833d81066f",
  "/static/workspace_spatial.js?v=ac833d81066f",
  "/static/vertical_and_upgrades.js?v=ac833d81066f",
  "/static/voice_assistant.js?v=ac833d81066f",
  "/static/kiosk.js?v=ac833d81066f",
  "/static/kiosk.css?v=ac833d81066f",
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
