/** @odoo-module ignore */
/*
 * Timer di inattività condiviso fra le schede (localStorage). ES5 senza
 * dipendenze: funziona nell'interfaccia di Odoo e nelle pagine leggere del
 * terminale, anche con browser vecchi.
 *
 * cfg = {timeout: secondi, warning: secondi, ping_url, logout_url}
 */
(function () {
    "use strict";
    if (window.SessionGuard) {
        return;
    }
    var KEY_LAST = "auth_session_guard_last";
    var KEY_OUT = "auth_session_guard_logout";
    var PING_EVERY = 60000;
    var WRITE_EVERY = 5000;

    function now() { return new Date().getTime(); }
    function readLast() {
        try { return parseInt(window.localStorage.getItem(KEY_LAST), 10) || 0; } catch (e) { return 0; }
    }
    function writeLast(t) {
        try { window.localStorage.setItem(KEY_LAST, String(t)); } catch (e) { /* privata */ }
    }

    var started = false;

    function start(cfg) {
        if (started || !cfg || !cfg.timeout) {
            return;
        }
        started = true;
        var timeoutMs = cfg.timeout * 1000;
        var warningMs = Math.max((cfg.warning || 0) * 1000, 0);
        var localLast = now();
        var lastWrite = 0;
        var lastPing = now();
        var done = false;
        var box = null;
        var boxText = null;

        writeLast(localLast);

        function ping() {
            lastPing = now();
            try {
                var xhr = new XMLHttpRequest();
                xhr.open("GET", cfg.ping_url, true);
                xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
                xhr.send();
            } catch (e) { /* rete assente */ }
        }

        function activity() {
            if (done) {
                return;
            }
            var t = now();
            localLast = t;
            if (t - lastWrite > WRITE_EVERY) {
                lastWrite = t;
                writeLast(t);
            }
            if (t - lastPing > PING_EVERY) {
                ping();
            }
            if (box) {
                hideWarning();
            }
        }

        function goToLogout() {
            done = true;
            window.location.href = cfg.logout_url;
        }

        function logout() {
            if (done) {
                return;
            }
            try { window.localStorage.setItem(KEY_OUT, String(now())); } catch (e) { /* privata */ }
            goToLogout();
        }

        function showWarning(seconds) {
            if (!box) {
                box = document.createElement("div");
                box.setAttribute("role", "alertdialog");
                box.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:2147483647;" +
                    "background:#fff3cd;color:#664d03;border-top:3px solid #ffc107;padding:14px;" +
                    "font:16px Arial,Helvetica,sans-serif;text-align:center;box-shadow:0 -2px 8px rgba(0,0,0,.25)";
                boxText = document.createElement("span");
                var btn = document.createElement("button");
                btn.type = "button";
                btn.appendChild(document.createTextNode("Continua"));
                btn.style.cssText = "margin-left:12px;padding:8px 18px;font-size:16px;font-weight:bold;" +
                    "background:#714b67;color:#fff;border:0;border-radius:4px;cursor:pointer";
                btn.onclick = function () { activity(); ping(); };
                box.appendChild(boxText);
                box.appendChild(btn);
                document.body.appendChild(box);
            }
            boxText.textContent = "Nessuna attività: la sessione si chiude tra " + seconds + " secondi.";
        }

        function hideWarning() {
            if (box && box.parentNode) {
                box.parentNode.removeChild(box);
            }
            box = null;
        }

        function check() {
            if (done) {
                return;
            }
            var idle = now() - Math.max(readLast(), localLast);
            if (idle >= timeoutMs) {
                logout();
            } else if (warningMs && idle >= timeoutMs - warningMs) {
                showWarning(Math.ceil((timeoutMs - idle) / 1000));
            } else if (box) {
                hideWarning();
            }
        }

        var events = ["mousedown", "mousemove", "keydown", "touchstart", "wheel", "scroll"];
        for (var i = 0; i < events.length; i++) {
            window.addEventListener(events[i], activity, true);
        }
        window.addEventListener("storage", function (ev) {
            if (ev.key === KEY_OUT && !done) {
                goToLogout();
            } else if (ev.key === KEY_LAST && box) {
                check();
            }
        });
        window.setInterval(check, 1000);
    }

    window.SessionGuard = {start: start};

    // Pagine semplici: <script src="idle_guard.js" data-config='{...}'>
    var me = document.currentScript;
    if (me && me.getAttribute("data-config")) {
        try { start(JSON.parse(me.getAttribute("data-config"))); } catch (e) { /* config errata */ }
    }
})();
