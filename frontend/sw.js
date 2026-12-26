/* OmniSpace Lightweight Service Worker (Network-First Freshness + Offline Fallback) */
const CACHE_NAME = "omnispace-shell-bac8fcae3275";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css?v=bac8fcae3275",
  "/static/roles.js?v=bac8fcae3275",
  "/static/ui.js?v=bac8fcae3275",
  "/static/app.js?v=bac8fcae3275",
  "/static/rooms.js?v=bac8fcae3275",
  "/static/bookings.js?v=bac8fcae3275",
  "/static/buildings.js?v=bac8fcae3275",
  "/static/repairs.js?v=bac8fcae3275",
  "/static/visitors.js?v=bac8fcae3275",
  "/static/assistant.js?v=bac8fcae3275",
  "/static/institution.js?v=bac8fcae3275",
  "/static/people.js?v=bac8fcae3275",
  "/static/platform.js?v=bac8fcae3275",
  "/static/platform_access.js?v=bac8fcae3275",
  "/static/advanced.js?v=bac8fcae3275",
  "/static/workspace_spatial.js?v=bac8fcae3275",
  "/static/vertical_and_upgrades.js?v=bac8fcae3275",
  "/static/voice_assistant.js?v=bac8fcae3275",
  "/static/kiosk.js?v=bac8fcae3275",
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
