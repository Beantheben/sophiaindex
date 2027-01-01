/* Sophia Index service worker.
   Versioned caches. HTML and data are network-first so counts and hours stay current.
   Shell assets can fall back to cache when offline. */
var VERSION = "si-2027-01-01-3";
var SHELL = "shell-" + VERSION;
var DATA = "data-" + VERSION;
var SHELL_URLS = [
  "/",
  "/index.html",
  "/vendor/papaparse.min.js",
  "/events.js",
  "/welcome.js",
  "/fonts/fonts.css",
  "/manifest.webmanifest",
  "/favicon.svg",
  "/favicon-32.png",
  "/apple-touch-icon.png",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/data/courses.csv",
  "/data/labs.csv",
  "/data/ratings.csv"
];

self.addEventListener("install", function(event){
  event.waitUntil(
    caches.open(SHELL).then(function(cache){
      return cache.addAll(SHELL_URLS);
    }).then(function(){ return self.skipWaiting(); })
  );
});

self.addEventListener("activate", function(event){
  event.waitUntil(
    caches.keys().then(function(keys){
      return Promise.all(keys.filter(function(key){
        return key !== SHELL && key !== DATA;
      }).map(function(key){ return caches.delete(key); }));
    }).then(function(){ return self.clients.claim(); })
  );
});

self.addEventListener("message", function(event){
  if(event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

function isData(url){
  return url.pathname.indexOf("/data/") === 0 ||
    url.hostname.indexOf("docs.google.com") >= 0 ||
    url.hostname.indexOf("googleusercontent.com") >= 0;
}

function networkFirst(request, cacheName){
  return fetch(request).then(function(response){
    if(response && response.ok){
      var copy = response.clone();
      caches.open(cacheName).then(function(cache){ cache.put(request, copy); });
    }
    return response;
  }).catch(function(){
    return caches.match(request).then(function(hit){
      return hit || caches.match("/");
    });
  });
}

self.addEventListener("fetch", function(event){
  var request = event.request;
  if(request.method !== "GET") return;
  var url = new URL(request.url);
  if(url.origin !== self.location.origin && !isData(url)) return;
  if(isData(url) || request.mode === "navigate" || (request.headers.get("accept") || "").indexOf("text/html") >= 0){
    event.respondWith(networkFirst(request, isData(url) ? DATA : SHELL));
    return;
  }
  event.respondWith(
    fetch(request).then(function(response){
      if(response && response.ok && url.origin === self.location.origin){
        var copy = response.clone();
        caches.open(SHELL).then(function(cache){ cache.put(request, copy); });
      }
      return response;
    }).catch(function(){
      return caches.match(request);
    })
  );
});
