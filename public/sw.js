/* El Manantial · caché de páginas y recursos para seguir trabajando sin señal. */
"use strict";

var CACHE_VERSION = "el-manantial-v11";
var STATIC_CACHE = CACHE_VERSION + "-static";
var PAGE_CACHE = CACHE_VERSION + "-pages";
var MAX_PAGE_ENTRIES = 1000;
var NETWORK_TIMEOUT_MS = 5000;
var STATIC_ASSETS = [
  "/css/app.css",
  "/js/offline.js",
  "/js/app.js",
  "/js/pasture.js",
  "/js/chart.umd.min.js",
  "/favicon.svg"
];

var OFFLINE_FALLBACK =
  '<!doctype html><html lang="es"><head><meta charset="utf-8">' +
  '<meta name="viewport" content="width=device-width, initial-scale=1">' +
  "<title>Sin conexión · El Manantial</title></head>" +
  '<body style="margin:0;font-family:system-ui,sans-serif;background:#edf5f6;color:#0f2b32;padding:32px 20px;text-align:center">' +
  '<h1 style="font-size:1.6rem;margin:0 0 10px">Sin conexión</h1>' +
  "<p style=\"margin:0 0 22px;color:#365158\">Esta página no está disponible en este dispositivo. Vuelve al listado de animales para seguir trabajando; los cambios pendientes se sincronizarán al recuperar la señal.</p>" +
  '<a href="/animales?estado=Activo" style="display:inline-block;padding:12px 20px;border-radius:12px;background:#0e7582;color:#fff;text-decoration:none;font-weight:700">Ir a animales</a>' +
  "</body></html>";

function isCacheable(url) {
  if (url.origin !== self.location.origin) {
    return false;
  }
  if (
    url.pathname.indexOf("/medios/") === 0 ||
    url.pathname.indexOf("/exportar/") === 0 ||
    url.pathname.indexOf("/offline/") === 0 ||
    url.pathname.indexOf("/acceso-edicion") === 0 ||
    url.pathname === "/salir-edicion" ||
    url.pathname === "/salud"
  ) {
    return false;
  }
  if (url.searchParams && url.searchParams.get("fragment") === "1") {
    return false;
  }
  return true;
}

function isStaticAsset(url) {
  return (
    url.pathname.indexOf("/css/") === 0 ||
    url.pathname.indexOf("/js/") === 0 ||
    url.pathname === "/favicon.svg" ||
    url.pathname === "/favicon.ico"
  );
}

function prunePageCache(cache) {
  return cache.keys().then(function (keys) {
    if (keys.length <= MAX_PAGE_ENTRIES) {
      return null;
    }
    var remove = keys.slice(0, keys.length - MAX_PAGE_ENTRIES);
    return Promise.all(
      remove.map(function (request) {
        return cache.delete(request).catch(function () {
          return false;
        });
      })
    );
  });
}

function cacheResponse(cacheName, request, response) {
  if (!response || response.status !== 200) {
    return Promise.resolve(null);
  }
  if (cacheName === PAGE_CACHE) {
    var contentType = response.headers.get("Content-Type") || "";
    if (contentType.indexOf("text/html") === -1) {
      return Promise.resolve(null);
    }
  }
  var copy = response.clone();
  return caches
    .open(cacheName)
    .then(function (cache) {
      return cache.put(request, copy).then(function () {
        if (cacheName === PAGE_CACHE) {
          return prunePageCache(cache);
        }
        return null;
      });
    })
    .catch(function () {
      return null;
    });
}

function offlineFallback() {
  return caches
    .match("/animales?estado=Activo")
    .then(function (list) {
      if (list) {
        return list;
      }
      return caches.match("/animales").then(function (animalsPage) {
        if (animalsPage) {
          return animalsPage;
        }
        return caches.match("/").then(function (home) {
          if (home) {
            return home;
          }
          return new Response(OFFLINE_FALLBACK, {
            status: 503,
            headers: { "Content-Type": "text/html; charset=utf-8" }
          });
        });
      });
    });
}

self.addEventListener("install", function (event) {
  event.waitUntil(
    caches
      .open(STATIC_CACHE)
      .then(function (cache) {
        return Promise.all(
          STATIC_ASSETS.map(function (url) {
            return fetch(url, { credentials: "same-origin" })
              .then(function (response) {
                if (response && response.ok) {
                  return cache.put(url, response);
                }
                return null;
              })
              .catch(function () {
                return null;
              });
          })
        );
      })
      .then(function () {
        return self.skipWaiting();
      })
  );
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches
      .keys()
      .then(function (keys) {
        return Promise.all(
          keys.map(function (key) {
            if (key.indexOf(CACHE_VERSION) !== 0) {
              return caches.delete(key);
            }
            return null;
          })
        );
      })
      .then(function () {
        return self.clients.claim();
      })
      .then(function () {
        return self.clients.matchAll({ includeUncontrolled: true }).then(function (clients) {
          for (var i = 0; i < clients.length; i += 1) {
            clients[i].postMessage({ type: "OFFLINE_CACHE_UPDATED" });
          }
        });
      })
  );
});

self.addEventListener("fetch", function (event) {
  var request = event.request;
  if (request.method !== "GET") {
    return;
  }
  var url = new URL(request.url);
  if (!isCacheable(url)) {
    return;
  }

  if (isStaticAsset(url)) {
    var cachedStaticPromise = caches.match(request);
    var refreshNetwork = fetch(request)
      .then(function (response) {
        if (response && response.ok) {
          return cacheResponse(STATIC_CACHE, request, response.clone()).then(function () {
            return response;
          });
        }
        return response;
      })
      .catch(function () {
        return null;
      });
    event.respondWith(
      cachedStaticPromise.then(function (cached) {
        if (cached) {
          event.waitUntil(refreshNetwork);
          return cached;
        }
        return refreshNetwork.then(function (response) {
          return response || new Response("", { status: 503 });
        });
      })
    );
    return;
  }

  event.respondWith(
    caches.match(request).then(function (cached) {
      var network = fetch(request)
        .then(function (response) {
          if (response && response.ok) {
            return cacheResponse(PAGE_CACHE, request, response.clone()).then(function () {
              return response;
            });
          }
          return response;
        })
        .catch(function () {
          return null;
        });
      if (cached) {
        event.waitUntil(network);
        return Promise.race([
          network.then(function (response) {
            return response || cached;
          }),
          new Promise(function (resolve) {
            setTimeout(function () {
              resolve(cached);
            }, NETWORK_TIMEOUT_MS);
          })
        ]);
      }
      return network.then(function (response) {
        if (response) {
          return response;
        }
        return offlineFallback();
      });
    })
  );
});

self.addEventListener("message", function (event) {
  var data = event.data || {};
  if (data.type !== "OFFLINE_PREFETCH" || !Array.isArray(data.urls)) {
    return;
  }
  var urls = data.urls.slice(0, 700);
  event.waitUntil(
    caches.open(PAGE_CACHE).then(function () {
      var index = 0;
      var done = 0;
      var failed = 0;
      function worker() {
        if (index >= urls.length) {
          return Promise.resolve();
        }
        var url = urls[index];
        index += 1;
        return fetch(url, { credentials: "same-origin" })
          .then(function (response) {
            if (response && response.ok) {
              return cacheResponse(PAGE_CACHE, url, response.clone()).then(function () {
                done += 1;
              });
            }
            failed += 1;
            return null;
          })
          .catch(function () {
            failed += 1;
            return null;
          })
          .then(worker);
      }
      var workers = [];
      for (var i = 0; i < 4; i += 1) {
        workers.push(worker());
      }
      return Promise.all(workers).then(function () {
        return self.clients.matchAll({ includeUncontrolled: true }).then(function (clients) {
          for (var c = 0; c < clients.length; c += 1) {
            clients[c].postMessage({
              type: "OFFLINE_PRIMED",
              total: urls.length,
              done: done,
              failed: failed
            });
          }
        });
      });
    })
  );
});
