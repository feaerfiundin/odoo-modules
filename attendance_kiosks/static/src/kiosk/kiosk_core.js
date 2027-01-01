/* Attendance Kiosk - stand-alone PWA, no Odoo web client.
 *
 * Online, the server identifies workers and records sign ins and sign outs.
 * Offline, the kiosk uses its cached roster (eligibility, hashed badge IDs and
 * PINs, sign in state and history) to make the same decisions, queues the
 * events in localStorage and syncs them when the connection returns.
 *
 * The script is split in files, loaded in this order by the kiosk page
 * (KIOSK_SCRIPTS in controllers/kiosk_app.py) and sharing one scope:
 *   kiosk_core.js      constants, state, helpers, network and screens
 *   kiosk_data.js      roster, settings, offline sync and sign in rules
 *   kiosk_home.js      home screen, name grid and search
 *   kiosk_identify.js  badge, name and PIN identification, employee screen
 *   kiosk_signing.js   questionnaires, sign in and sign out
 *   kiosk_scanner.js   badge scanners and camera
 *   kiosk_visitor.js   visitors
 *   kiosk.js           PWA set up and start, loaded last
 */
/* The kiosk files are classic scripts sharing the global scope of the kiosk page,
 * loaded in order outside the Odoo asset bundles (see kiosk_core.js): "use strict"
 * covers the whole file, the top-level names are global on purpose and the functions
 * run only after every file has loaded, so these three rules do not apply. */
/* eslint-disable strict, no-implicit-globals, no-use-before-define */
/* global $: off */
/* global closeSearch, renderFooter, renderGrid, syncNow */
/* exported $, BASE, HOME_TIMEOUT, LOCALE, NetworkError, OFFLINE_PIN_ATTEMPTS, PAGE_SIZE, SEARCH_LIMIT, STORE, SYNC_INTERVAL, T, avatar, el, fmtDate, fmtStamp, fmtTime, goHome, ignoreError, isShown, isoDate, load, personCard, request, resetTimer, save, sha256, show, showResult, state, uuid */
"use strict";

const TOKEN = document.body.dataset.token;
const BASE = "/kiosk/" + TOKEN;
const STORE = "attendance-kiosk:" + TOKEN + ":";
const HOME_TIMEOUT = 45 * 1000;
const RESULT_TIMEOUT = 6 * 1000;
const SYNC_INTERVAL = 30 * 1000;
const OFFLINE_PIN_ATTEMPTS = 5;
// Three rows of seven names on a tablet
const PAGE_SIZE = 21;
const SEARCH_LIMIT = 21;
const LOCALE = document.documentElement.lang || "en";

const state = {
    config: null,
    roster: [],
    queue: [],
    online: null,
    lastRefresh: 0,
    // {employee, ticket, due}
    current: null,
    pin: "",
    pinFailures: {},
    homeTimer: null,
    syncing: false,
    installPrompt: null,
    // Page of the name grid on the home screen
    page: 0,
    // Visitor registration waiting for the badge
    visitor: null,
};

class NetworkError extends Error {}

/*
 * Summary: Rejection handler for the background calls whose failure needs no action:
 *          a refused wake lock, or a sync that the next run tries again
 */
function ignoreError() {
    // Nothing to do: the caller retries on its own or can work without it
}

// ── Helpers ─────────────────────────────────────────────────────────────
const $ = (id) => document.getElementById(id);

// Translations of the texts below, rendered by the server in the kiosk's language
const I18N = (() => {
    try {
        return JSON.parse(document.body.dataset.i18n || "{}");
    } catch {
        return {};
    }
})();

/*
 * Summary: Translate a text and fill its %s placeholders in order
 * Parameters: text - English source text, as listed in controllers/kiosk_i18n.py
 *             args - values for the %s placeholders
 * Return: String in the kiosk's language, or the English text if not translated
 */
function T(text, ...args) {
    let i = 0;
    return (I18N[text] || text).replace(/%s/g, () =>
        String(i < args.length ? args[i++] : "")
    );
}

/*
 * Summary: Create a DOM element with attributes, event handlers and children
 * Parameters: tag      - element name
 *             attrs    - {name: value}; 'class' sets the class, 'on...' adds an event
 *                        listener, null/undefined/false are skipped, true sets an empty value
 *             children - nodes or texts, nested arrays allowed, null/false skipped
 * Return: Element
 */
function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
        if (value === null || value === undefined || value === false) continue;
        if (key === "class") node.className = value;
        else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
        else node.setAttribute(key, value === true ? "" : value);
    }
    for (const child of children.flat()) {
        if (child === null || child === undefined || child === false) continue;
        node.append(
            child instanceof Node ? child : document.createTextNode(String(child))
        );
    }
    return node;
}

/*
 * Summary: Read a value this kiosk saved in localStorage
 * Parameters: key      - name under the kiosk's prefix
 *             fallback - value when missing or unreadable
 * Return: Saved value, or fallback
 */
function load(key, fallback) {
    try {
        const raw = localStorage.getItem(STORE + key);
        return raw ? JSON.parse(raw) : fallback;
    } catch {
        return fallback;
    }
}

/*
 * Summary: Save a value in localStorage under the kiosk's prefix; a full storage is ignored
 * Parameters: key   - name under the kiosk's prefix
 *             value - value to store as JSON
 */
function save(key, value) {
    try {
        localStorage.setItem(STORE + key, JSON.stringify(value));
    } catch {
        /* Storage full or blocked: keep working in memory */
    }
}

/*
 * Summary: Random id for an offline event, with crypto.randomUUID where available
 * Return: String in the UUID v4 form
 */
function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
        const r = (Math.random() * 16) | 0;
        return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
    });
}

/*
 * Summary: SHA-256 of a text, as the server hashes badges and PINs (_kiosk_hash)
 * Parameters: text - '<salt>:<value>'
 * Return: Promise of the hexadecimal string, or of null where Web Crypto is missing (not HTTPS)
 */
async function sha256(text) {
    if (!(window.crypto && crypto.subtle)) return null;
    const data = new TextEncoder().encode(text);
    const digest = await crypto.subtle.digest("SHA-256", data);
    return Array.from(new Uint8Array(digest))
        .map((b) => b.toString(16).padStart(2, "0"))
        .join("");
}

// Dates at the device's time: pad(n) two digits, fmtTime 'hh:mm',
// fmtDate 'dd/mm/yyyy', isoDate 'yyyy-mm-dd' (the form the server uses for days)
const pad = (n) => String(n).padStart(2, "0");
const fmtTime = (d) => pad(d.getHours()) + ":" + pad(d.getMinutes());
const fmtDate = (d) =>
    pad(d.getDate()) + "/" + pad(d.getMonth() + 1) + "/" + d.getFullYear();
const isoDate = (d) =>
    d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());

/*
 * Summary: Time of an ISO timestamp, with the date when it is not today (device time)
 * Parameters: iso - ISO 8601 string, or empty
 * Return: String 'hh:mm' or 'dd/mm/yyyy hh:mm', empty without a timestamp
 */
function fmtStamp(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return isoDate(d) === isoDate(new Date())
        ? fmtTime(d)
        : fmtDate(d) + " " + fmtTime(d);
}

/*
 * Summary: Initials of the first two words of a name, for workers without a photo
 * Parameters: name - worker name
 * Return: String of one or two capital letters
 */
function initials(name) {
    return (name || "?")
        .split(/\s+/)
        .filter(Boolean)
        .slice(0, 2)
        .map((p) => p[0].toUpperCase())
        .join("");
}

/*
 * Summary: Photo of a worker, replaced by their initials when it does not load
 * Parameters: employee - worker from the roster
 *             size     - 'sm' for the name grid, 'lg' for the PIN and employee screens
 * Return: Element
 */
function avatar(employee, size) {
    const img = el("img", {
        class: "k-avatar k-avatar-" + size,
        alt: "",
        src: employee.avatar,
        loading: "lazy",
    });
    img.addEventListener("error", () =>
        img.replaceWith(
            el(
                "div",
                {class: "k-avatar k-avatar-" + size + " k-avatar-initials"},
                initials(employee.name)
            )
        )
    );
    return img;
}

// ── Network ─────────────────────────────────────────────────────────────
/*
 * Summary: Call a route of this kiosk and update the connection state: a network
 *          failure, a timeout or a 5xx answer mark the kiosk offline
 * Parameters: path    - route after /kiosk/<token>
 *             body    - value to POST as JSON; undefined for a GET
 *             timeout - milliseconds, 10 seconds by default
 * Return: Promise of {ok, status, data}; rejects with NetworkError when offline
 */
async function request(path, body, timeout) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout || 10000);
    const options =
        body === undefined
            ? {cache: "no-store", signal: controller.signal}
            : {
                  method: "POST",
                  headers: {"Content-Type": "application/json"},
                  body: JSON.stringify(body),
                  signal: controller.signal,
              };
    let response = null;
    try {
        response = await fetch(BASE + path, options);
    } catch (e) {
        setOnline(false);
        throw new NetworkError(e.message);
    } finally {
        clearTimeout(timer);
    }
    if (response.status >= 500) {
        setOnline(false);
        throw new NetworkError("Server error " + response.status);
    }
    setOnline(true);
    let data = {};
    try {
        data = await response.json();
    } catch {
        /* Not JSON */
    }
    return {ok: response.ok, status: response.status, data: data};
}

/*
 * Summary: Record whether the server answers, refresh the footer and sync the
 *          queued events when the connection comes back
 * Parameters: online - Boolean
 */
function setOnline(online) {
    if (state.online === online) return;
    state.online = online;
    renderFooter();
    if (online) syncNow().catch(ignoreError);
}

// ── Screens ─────────────────────────────────────────────────────────────
/*
 * Summary: Show one screen; any screen but home goes back home after a timeout
 * Parameters: screen  - name after 'screen-', e.g. 'pin'
 *             timeout - milliseconds, HOME_TIMEOUT by default
 */
function show(screen, timeout) {
    document
        .querySelectorAll(".k-screen")
        .forEach((s) => s.classList.toggle("k-active", s.id === "screen-" + screen));
    clearTimeout(state.homeTimer);
    if (screen !== "home") {
        state.homeTimer = setTimeout(goHome, timeout || HOME_TIMEOUT);
    }
    window.scrollTo(0, 0);
}

/*
 * Summary: Whether a screen is the one shown
 * Parameters: screen - name after 'screen-', e.g. 'home'
 * Return: Boolean
 */
function isShown(screen) {
    return $("screen-" + screen).classList.contains("k-active");
}

/*
 * Summary: Forget the current worker and PIN and show the first page of names
 */
function goHome() {
    state.current = null;
    state.visitor = null;
    state.pin = "";
    state.page = 0;
    closeSearch();
    renderGrid();
    show("home");
}

/*
 * Summary: Restart the countdown back to the home screen while someone uses the kiosk
 */
function resetTimer() {
    if (!isShown("home") && !isShown("result")) {
        clearTimeout(state.homeTimer);
        state.homeTimer = setTimeout(goHome, HOME_TIMEOUT);
    }
}

/*
 * Summary: Photo, name and job of a worker for the PIN and employee screens
 * Parameters: employee - roster entry
 * Return: Array of elements
 */
function personCard(employee) {
    return [
        avatar(employee, "lg"),
        el("div", {class: "k-person-name"}, employee.name),
        employee.job ? el("div", {class: "k-person-job"}, employee.job) : null,
    ];
}

/*
 * Summary: Show the result screen, which goes back home by itself, later after an error
 * Parameters: kind  - 'success', 'error' or 'info'
 *             title - main text
 *             lines - more texts, empty ones skipped
 */
function showResult(kind, title, lines) {
    $("k-result").replaceChildren(
        el(
            "div",
            {class: "k-result-icon k-result-" + kind},
            kind === "success" ? "✓" : kind === "info" ? "i" : "✕"
        ),
        el("div", {class: "k-result-title"}, title),
        ...(lines || [])
            .filter(Boolean)
            .map((line) => el("div", {class: "k-result-line"}, line))
    );
    show("result", kind === "success" ? RESULT_TIMEOUT : RESULT_TIMEOUT * 2);
}
