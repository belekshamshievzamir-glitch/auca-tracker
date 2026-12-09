// Кэширует оболочку приложения, чтобы оно открывалось мгновенно. Данные (/api) всегда из сети.
const CACHE = "auca-v6";
const SHELL = ["/", "/index.html", "/styles.css", "/app.js", "/mode.js", "/localapi.js", "/icon.svg", "/manifest.webmanifest"];
self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL))); self.skipWaiting(); });
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
  self.clients.claim();
});
// Сеть с таймаутом: если ответа нет за 2.5 с (медленный туннель), показываем кэш, а свежую версию докладываем в фоне.
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/")) return;
  const net = fetch(e.request, { cache: "no-store" }).then((r) => {
    if (r.ok) { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); }
    return r;
  });
  const cached = caches.match(e.request, { ignoreSearch: true })
    .then((r) => r || (e.request.mode === "navigate" ? caches.match("/") : undefined));
  const timeout = new Promise((res) => setTimeout(res, 2500)).then(() => cached);
  e.respondWith(
    Promise.race([net, timeout]).then((r) => r || net)
      .catch(() => cached.then((r) => r || net))
  );
  e.waitUntil(net.catch(() => {}));
});
