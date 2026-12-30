/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-cb7112e5d810";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=cb7112e5d810",
  "/static/roles.js?v=cb7112e5d810",
  "/static/ui.js?v=cb7112e5d810",
  "/static/app.js?v=cb7112e5d810",
  "/static/rooms.js?v=cb7112e5d810",
  "/static/qr.js?v=cb7112e5d810",
  "/static/bookings.js?v=cb7112e5d810",
  "/static/allocation.js?v=cb7112e5d810",
  "/static/exams.js?v=cb7112e5d810",
  "/static/agent.js?v=cb7112e5d810",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=cb7112e5d810",
  "/static/plan_view.js?v=cb7112e5d810",
  "/static/places.js?v=cb7112e5d810",
  "/static/buildings.js?v=cb7112e5d810",
  "/static/building_plans.js?v=cb7112e5d810",
  "/static/way.js?v=cb7112e5d810",
  "/static/foresight.js?v=cb7112e5d810",
  "/static/tasks.js?v=cb7112e5d810",
  "/static/parts.js?v=cb7112e5d810",
  "/static/attendance.js?v=cb7112e5d810",
  "/static/repairs.js?v=cb7112e5d810",
  "/static/visitors.js?v=cb7112e5d810",
  "/static/assistant.js?v=cb7112e5d810",
  "/static/computers.js?v=cb7112e5d810",
  "/static/branches.js?v=cb7112e5d810",
  "/static/world.json",
  "/static/institution.js?v=cb7112e5d810",
  "/static/people.js?v=cb7112e5d810",
  "/static/platform.js?v=cb7112e5d810",
  "/static/platform_access.js?v=cb7112e5d810",
  "/static/advanced.js?v=cb7112e5d810",
  "/static/workspace_spatial.js?v=cb7112e5d810",
  "/static/vertical_and_upgrades.js?v=cb7112e5d810",
  "/static/voice_assistant.js?v=cb7112e5d810",
  "/static/kiosk.js?v=cb7112e5d810",
  "/static/kiosk.css?v=cb7112e5d810",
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
