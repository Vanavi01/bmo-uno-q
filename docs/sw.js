// App shell cache for offline use. Network-first (revalidated) so a push shows up on the next open, no reinstall needed.
const CACHE = "bmo-v12";
const SHELL = ["./", "index.html", "mqtt.min.js", "manifest.webmanifest", "icon-192.png", "icon-512.png", "voice_lab.html", "gamepad_test.html", "calibrate.html", "input.js", "games.js", "arcade.js"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET" || new URL(e.request.url).origin !== location.origin) return;   // MQTT websockets are untouched
  e.respondWith(
    fetch(e.request, { cache: "no-cache" })          // revalidate with the server (cheap 304 when unchanged)
      .then(r => { const copy = r.clone(); caches.open(CACHE).then(c => c.put(e.request, copy)); return r; })
      .catch(() => caches.match(e.request))          // offline: fall back to the cached copy
  );
});
