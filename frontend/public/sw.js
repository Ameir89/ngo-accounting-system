// frontend/public/sw.js
//
// Retired service worker (Phase 7). The earlier worker answered every request
// from a cache (index.html included, so users could be kept on an old
// release), cached files that do not exist in a production build, and sent
// requests the Content-Security-Policy now blocks. The app no longer registers
// a worker; this file only removes the old one from browsers that installed it.

self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(names.map((name) => caches.delete(name)));
      await self.registration.unregister();
      const windows = await self.clients.matchAll({ type: 'window' });
      windows.forEach((client) => client.navigate(client.url));
    })()
  );
});
