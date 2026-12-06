// Cache the app shell so BMO opens instantly (MQTT uses websockets, which a service worker does not touch).
const CACHE = "bmo-v1";
const SHELL = ["./", "index.html", "mqtt.min.js", "manifest.webmanifest", "icon-192.png", "icon-512.png", "voice_lab.html", "gamepad_test.html"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET" || new URL(e.request.url).origin !== location.origin) return;
  e.respondWith(caches.match(e.request).then(hit => {
    const net = fetch(e.request).then(r => { caches.open(CACHE).then(c => c.put(e.request, r.clone())); return r; }).catch(() => hit);
    return hit || net;      // cache first (fast), refreshed in the background for next time
  }));
});
