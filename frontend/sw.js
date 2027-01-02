/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-d4e77253e41c";
// The detailed 3D view (vendor/three, building_*.js for it) is not here: it is half a megabyte, loaded and kept when somebody first opens it.
// Nor are the drawings for festivals: they are loaded and kept on the first day when something is shown
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=d4e77253e41c",
  "/static/roles.js?v=d4e77253e41c",
  "/static/ui.js?v=d4e77253e41c",
  "/static/app.js?v=d4e77253e41c",
  "/static/rooms.js?v=d4e77253e41c",
  "/static/qr.js?v=d4e77253e41c",
  "/static/bookings.js?v=d4e77253e41c",
  "/static/allocation.js?v=d4e77253e41c",
  "/static/exams.js?v=d4e77253e41c",
  "/static/agent.js?v=d4e77253e41c",
  "/static/vendor/jsQR.js",
  "/static/sources.js?v=d4e77253e41c",
  "/static/plan_view.js?v=d4e77253e41c",
  "/static/places.js?v=d4e77253e41c",
  "/static/buildings.js?v=d4e77253e41c",
  "/static/building_plans.js?v=d4e77253e41c",
  "/static/campus_map.js?v=d4e77253e41c",
  "/static/architect.js?v=d4e77253e41c",
  "/static/way.js?v=d4e77253e41c",
  "/static/foresight.js?v=d4e77253e41c",
  "/static/tasks.js?v=d4e77253e41c",
  "/static/parts.js?v=d4e77253e41c",
  "/static/festive.js?v=d4e77253e41c",
  "/static/festive_edit.js?v=d4e77253e41c",
  "/static/year.js?v=d4e77253e41c",
  "/static/attendance.js?v=d4e77253e41c",
  "/static/repairs.js?v=d4e77253e41c",
  "/static/visitors.js?v=d4e77253e41c",
  "/static/assistant.js?v=d4e77253e41c",
  "/static/computers.js?v=d4e77253e41c",
  "/static/branches.js?v=d4e77253e41c",
  "/static/world.json",
  "/static/institution.js?v=d4e77253e41c",
  "/static/people.js?v=d4e77253e41c",
  "/static/platform.js?v=d4e77253e41c",
  "/static/platform_access.js?v=d4e77253e41c",
  "/static/advanced.js?v=d4e77253e41c",
  "/static/workspace_spatial.js?v=d4e77253e41c",
  "/static/vertical_and_upgrades.js?v=d4e77253e41c",
  "/static/voice_assistant.js?v=d4e77253e41c",
  "/static/kiosk.js?v=d4e77253e41c",
  "/static/kiosk.css?v=d4e77253e41c",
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
