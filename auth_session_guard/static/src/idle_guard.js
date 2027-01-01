/* @odoo-module ignore */
/* The catch clauses keep their binding, which ES5 requires, even when unused */
/* eslint no-unused-vars: ["error", {"caughtErrors": "none"}] */
/*
 * Idle timer shared between tabs (localStorage). ES5 with no dependencies:
 * it works in the Odoo interface and in the lightweight terminal pages, even
 * with old browsers.
 *
 * cfg = {timeout: seconds, warning: seconds, ping_url, logout_url,
 *        texts: {continue, warning}} (texts translated by the server; the
 *        warning contains %s for the remaining seconds)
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
    var DEFAULT_TEXTS = {
        continue: "Continue",
        warning: "No activity: the session will close in %s seconds.",
    };

    /*
     * Summary: Current time
     * Return: Milliseconds since the epoch
     */
    function now() {
        return new Date().getTime();
    }
    /*
     * Summary: Last activity shared by all the tabs
     * Return: Milliseconds, 0 if missing or unreadable
     */
    function readLast() {
        try {
            return parseInt(window.localStorage.getItem(KEY_LAST), 10) || 0;
        } catch (e) {
            return 0;
        }
    }
    /*
     * Summary: Share the last activity with the other tabs
     * Parameters: t - time in milliseconds
     */
    function writeLast(t) {
        try {
            window.localStorage.setItem(KEY_LAST, String(t));
        } catch (e) {
            /* Private mode */
        }
    }

    var started = false;

    /*
     * Summary: Start the idle timer once per page: on activity it updates the shared
     *          time and pings the server, warns before the timeout and logs out after it
     * Parameters: cfg - configuration from the server (see above), ignored if empty or
     *                 without timeout
     */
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
        var texts = cfg.texts || {};
        var continueText = texts.continue || DEFAULT_TEXTS.continue;
        var warningText = texts.warning || DEFAULT_TEXTS.warning;

        // Opening the page counts as activity
        writeLast(localLast);

        /*
         * Summary: Tell the server the user is active (it updates the last activity);
         *          network errors are ignored
         */
        function ping() {
            lastPing = now();
            try {
                var xhr = new XMLHttpRequest();
                xhr.open("GET", cfg.ping_url, true);
                xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
                xhr.send();
            } catch (e) {
                /* No network */
            }
        }

        /*
         * Summary: Remove the warning bar
         */
        function hideWarning() {
            if (box && box.parentNode) {
                box.parentNode.removeChild(box);
            }
            box = null;
        }

        /*
         * Summary: User event: record the activity, share it at most every WRITE_EVERY,
         *          ping at most every PING_EVERY and hide the warning
         */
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

        /*
         * Summary: Stop the timer and open the logout page
         */
        function goToLogout() {
            done = true;
            window.location.href = cfg.logout_url;
        }

        /*
         * Summary: Timeout reached: tell the other tabs (storage event) and log out
         */
        function logout() {
            if (done) {
                return;
            }
            try {
                window.localStorage.setItem(KEY_OUT, String(now()));
            } catch (e) {
                /* Private mode */
            }
            goToLogout();
        }

        /*
         * Summary: Show (or update) the warning bar with the Continue button
         * Parameters: seconds - seconds left before the logout
         */
        function showWarning(seconds) {
            if (!box) {
                box = document.createElement("div");
                box.setAttribute("role", "alertdialog");
                box.style.cssText =
                    "position:fixed;left:0;right:0;bottom:0;z-index:2147483647;" +
                    "background:#fff3cd;color:#664d03;border-top:3px solid #ffc107;padding:14px;" +
                    "font:16px Arial,Helvetica,sans-serif;text-align:center;box-shadow:0 -2px 8px rgba(0,0,0,.25)";
                boxText = document.createElement("span");
                var btn = document.createElement("button");
                btn.type = "button";
                btn.appendChild(document.createTextNode(continueText));
                btn.style.cssText =
                    "margin-left:12px;padding:8px 18px;font-size:16px;font-weight:bold;" +
                    "background:#714b67;color:#fff;border:0;border-radius:4px;cursor:pointer";
                btn.onclick = function () {
                    activity();
                    ping();
                };
                box.appendChild(boxText);
                box.appendChild(btn);
                document.body.appendChild(box);
            }
            boxText.textContent = warningText.replace("%s", String(seconds));
        }

        /*
         * Summary: Every second: idle time from the latest activity of all the tabs, then
         *          logout, warning or nothing
         */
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

        // Activity events of the page, captured before the page handles them
        var events = [
            "mousedown",
            "mousemove",
            "keydown",
            "touchstart",
            "wheel",
            "scroll",
        ];
        for (var i = 0; i < events.length; i++) {
            window.addEventListener(events[i], activity, true);
        }

        // Other tabs: logout of one closes all, their activity removes the warning
        window.addEventListener("storage", function (ev) {
            if (ev.key === KEY_OUT && !done) {
                goToLogout();
            } else if (ev.key === KEY_LAST && box) {
                check();
            }
        });

        window.setInterval(check, 1000);
    }

    // Odoo interface: started by session_guard_service.esm.js with the session data
    window.SessionGuard = {start: start};

    // Simple pages: <script src="idle_guard.js" data-config='{...}'>
    var me = document.currentScript;
    if (me && me.getAttribute("data-config")) {
        try {
            start(JSON.parse(me.getAttribute("data-config")));
        } catch (e) {
            /* Invalid config */
        }
    }
})();
