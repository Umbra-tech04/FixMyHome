{% load static %}// FixMyHome service worker. Only the "Nincs internet" page and the files it needs are cached; every other page
// always comes from the network, so nothing a logged-in user sees is stored on the phone.
// TODO(shortcut): the cached copy only refreshes when this file changes, bump CACHE when the offline page or its CSS changes.
const CACHE = 'fmh-offline-v1';
const OFFLINE = '{% url "offline" %}';
const ASSETS = [
  OFFLINE,
  '{% static "css/base.css" %}',
  '{% static "vendor/fonts.css" %}',
  '{% static "vendor/fonts/space-grotesk-latin-23.woff2" %}',
  '{% static "vendor/fonts/space-grotesk-latin-ext-22.woff2" %}',
  '{% static "vendor/fonts/jetbrains-mono-latin-21.woff2" %}',
  '{% static "vendor/fonts/jetbrains-mono-latin-ext-20.woff2" %}',
];

self.addEventListener('install', event => {
  // Fetched without cookies: the cached offline page is the visitor's version, with nobody's session in it.
  event.waitUntil(caches.open(CACHE)
    .then(cache => cache.addAll(ASSETS.map(url => new Request(url, { credentials: 'omit' }))))
    .then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(key => key !== CACHE).map(key => caches.delete(key))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(() => caches.match(OFFLINE)));
  } else if (ASSETS.includes(new URL(request.url).pathname)) {
    event.respondWith(fetch(request).catch(() => caches.match(request)));
  }
});
