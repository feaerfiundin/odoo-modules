/* Attendance Kiosk service worker.
 * Served from /kiosk/<token>/sw.js with __KIOSK_SCOPE__ replaced by /kiosk/<token>
 * and __KIOSK_OFFLINE__ by true or false (Allow Offline Use of the kiosk).
 * Caches the app shell and static files so the kiosk opens offline, and the
 * worker photos only when the kiosk may work offline. Kiosk data (config, roster,
 * sign ins) is handled by the kiosk script (kiosk_core.js and the files after it).
 */
(function () {
    "use strict";

    const SCOPE = "__KIOSK_SCOPE__";
    const OFFLINE = "__KIOSK_OFFLINE__" === "true";
    const CACHE = "attendance-kiosk-" + SCOPE.split("/").pop().slice(0, 12) + "-v2";
    const SHELL = [
        SCOPE,
        "/attendance_kiosks/static/src/kiosk/kiosk.css",
        "/attendance_kiosks/static/src/kiosk/kiosk_core.js",
        "/attendance_kiosks/static/src/kiosk/kiosk_data.js",
        "/attendance_kiosks/static/src/kiosk/kiosk_home.js",
        "/attendance_kiosks/static/src/kiosk/kiosk_identify.js",
        "/attendance_kiosks/static/src/kiosk/kiosk_signing.js",
        "/attendance_kiosks/static/src/kiosk/kiosk_scanner.js",
        "/attendance_kiosks/static/src/kiosk/kiosk_visitor.js",
        "/attendance_kiosks/static/src/kiosk/kiosk.js",
        "/attendance_kiosks/static/src/img/icon-192.png",
    ];
    const NETWORK_TIMEOUT = 5000;

    self.addEventListener("install", (event) => {
        self.skipWaiting();
        event.waitUntil(
            caches
                .open(CACHE)
                .then((cache) => cache.addAll(SHELL))
                .catch(() => {
                    // A file missing from the shell must not stop the installation
                })
        );
    });

    /*
     * Summary: Delete the worker photos cached while the kiosk could work offline
     * Return: Promise
     */
    async function forgetPhotos() {
        const cache = await caches.open(CACHE);
        const requests = await cache.keys();
        await Promise.all(
            requests
                .filter((request) =>
                    new URL(request.url).pathname.startsWith(SCOPE + "/avatar/")
                )
                .map((request) => cache.delete(request))
        );
    }

    self.addEventListener("activate", (event) => {
        event.waitUntil(
            caches
                .keys()
                .then((keys) =>
                    Promise.all(
                        keys
                            .filter(
                                (key) =>
                                    key.startsWith(
                                        "attendance-kiosk-" +
                                            SCOPE.split("/").pop().slice(0, 12)
                                    ) && key !== CACHE
                            )
                            .map((key) => caches.delete(key))
                    )
                )
                .then(() => (OFFLINE ? null : forgetPhotos()))
                .then(() => self.clients.claim())
        );
    });

    /*
     * Summary: Make a promise fail after NETWORK_TIMEOUT
     * Parameters: promise - promise to wait for
     * Return: Promise with the same result, or rejected with 'timeout'
     */
    function withTimeout(promise) {
        return new Promise((resolve, reject) => {
            const timer = setTimeout(
                () => reject(new Error("timeout")),
                NETWORK_TIMEOUT
            );
            promise.then(
                (r) => {
                    clearTimeout(timer);
                    resolve(r);
                },
                (e) => {
                    clearTimeout(timer);
                    reject(e);
                }
            );
        });
    }

    /*
     * Summary: Network first, so updates arrive straight away; the cached copy when
     *          offline or slow
     * Parameters: request - fetch request
     * Return: Promise of the response
     */
    async function networkFirst(request) {
        const cache = await caches.open(CACHE);
        try {
            const response = await withTimeout(fetch(request));
            if (response && response.ok) cache.put(request, response.clone());
            return response;
        } catch (e) {
            const cached = await cache.match(request, {ignoreSearch: true});
            if (cached) return cached;
            throw e;
        }
    }

    /*
     * Summary: Cached copy first for worker photos, refreshed in the background
     * Parameters: request - fetch request
     * Return: Promise of the response
     */
    async function cacheFirst(request) {
        const cache = await caches.open(CACHE);
        const cached = await cache.match(request);
        const network = fetch(request)
            .then((response) => {
                if (response && response.ok) cache.put(request, response.clone());
                return response;
            })
            .catch(() => cached);
        return cached || network;
    }

    self.addEventListener("fetch", (event) => {
        const request = event.request;
        if (request.method !== "GET") return;
        const url = new URL(request.url);
        if (url.origin !== self.location.origin) return;
        const path = url.pathname;
        if (path === SCOPE || path === SCOPE + "/") {
            event.respondWith(networkFirst(request));
        } else if (OFFLINE && path.startsWith(SCOPE + "/avatar/")) {
            event.respondWith(cacheFirst(request));
        } else if (path.startsWith("/attendance_kiosks/static/")) {
            event.respondWith(networkFirst(request));
        }
        // Everything else (config, roster, manifest) goes straight to the network.
    });
})();
