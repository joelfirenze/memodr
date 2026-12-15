// Service worker: keeps the app shell and the last-seen pages available offline.
// Network first (so the app is never stale when the brain is reachable), cache as fallback.
const CACHE = 'memodr-v2';
const SHELL = ['/', '/index.html', '/styles.css', '/app.js', '/icon.svg', '/manifest.webmanifest'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
function stale(res) {
  const headers = new Headers(res.headers);
  headers.set('X-Memodr-Offline', '1');
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers });
}
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname === '/api/export') return;
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res.ok) caches.open(CACHE).then((c) => c.put(e.request, res.clone()));
        return res;
      })
      // Memodr isn't answering: show what was last seen, marked so the page can say Memodr has stopped
      .catch(() => caches.match(e.request).then((hit) => (hit && url.pathname.startsWith('/api/') ? stale(hit) : hit || caches.match('/index.html')))),
  );
});
