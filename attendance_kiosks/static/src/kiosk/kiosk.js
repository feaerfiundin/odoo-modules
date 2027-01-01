/* Attendance Kiosk - Entry point: PWA set up and start of the kiosk; loaded last.
 * Part of the kiosk script: see kiosk_core.js for the order of the files.
 */
/* The kiosk files are classic scripts sharing the global scope of the kiosk page,
 * loaded in order outside the Odoo asset bundles (see kiosk_core.js): "use strict"
 * covers the whole file, the top-level names are global on purpose and the functions
 * run only after every file has loaded, so these three rules do not apply. */
/* eslint-disable strict, no-implicit-globals */
/* global BASE, SYNC_INTERVAL, T, buildKeypad, closeSearch, goHome, identifyBadge, ignoreError, load, openCamera, openSearch, openVisitorForm, refresh, renderConfig, renderFooter, renderGrid, renderSearch, resetTimer, setupKeyboardWedge, setupSwipe, state, submitQuestionnaires, submitVisitorForm, syncNow, tickClock, turnPage, visitorSignIn */
/* exported start */
"use strict";

// ── PWA ─────────────────────────────────────────────────────────────────
/*
 * Summary: Register the service worker, offer the install button when the browser
 *          allows it, and keep the screen on while the kiosk is visible
 */
function setupPwa() {
    if ("serviceWorker" in navigator) {
        navigator.serviceWorker
            .register(BASE + "/sw.js", {scope: BASE})
            .catch((e) => console.warn("Service worker:", e));
    }
    window.addEventListener("beforeinstallprompt", (ev) => {
        ev.preventDefault();
        state.installPrompt = ev;
        renderFooter();
    });
    $("k-install-btn").addEventListener("click", async () => {
        if (!state.installPrompt) return;
        state.installPrompt.prompt();
        await state.installPrompt.userChoice;
        state.installPrompt = null;
        renderFooter();
    });
    // Keep the screen on while the kiosk is showing.
    const wake = () => {
        if (navigator.wakeLock && document.visibilityState === "visible") {
            navigator.wakeLock.request("screen").catch(ignoreError);
        }
    };
    document.addEventListener("visibilitychange", wake);
    wake();
}

// ── Start ───────────────────────────────────────────────────────────────
/*
 * Summary: Start the kiosk with the data saved on the device, then refresh it from
 *          the server; sync every SYNC_INTERVAL and refresh every minute (refresh
 *          itself waits for refresh_minutes)
 */
async function start() {
    state.config = load("config", null);
    state.roster = load("roster", []);
    state.queue = load("queue", []);
    state.lastRefresh = 0;

    // Start with what the device saved, so the kiosk works before the server answers
    buildKeypad();
    tickClock();
    setInterval(tickClock, 1000);
    renderConfig();
    renderFooter();
    renderGrid();
    setupKeyboardWedge();
    setupPwa();

    // Buttons and events
    document
        .querySelectorAll(".k-back")
        .forEach((b) => b.addEventListener("click", goHome));
    $("k-search").addEventListener("input", renderSearch);
    $("k-search-btn").addEventListener("click", openSearch);
    $("k-search-close").addEventListener("click", closeSearch);
    $("k-search-modal").addEventListener("click", (ev) => {
        if (ev.target.id === "k-search-modal") closeSearch();
    });
    $("k-page-prev").addEventListener("click", () => turnPage(-1));
    $("k-page-next").addEventListener("click", () => turnPage(1));
    setupSwipe();
    $("k-questionnaire-form").addEventListener("submit", submitQuestionnaires);
    $("k-camera-btn").addEventListener("click", () => openCamera(identifyBadge));
    $("k-visitor-btn").addEventListener("click", openVisitorForm);
    $("k-visitor-form").addEventListener("submit", submitVisitorForm);
    $("k-visitor-camera-btn").addEventListener("click", () =>
        openCamera(visitorSignIn)
    );
    document.addEventListener("pointerdown", resetTimer);
    document.addEventListener("keydown", resetTimer);
    window.addEventListener("online", () => refresh(true));

    // Fresh data from the server, then periodic sync and refresh
    await refresh(true);
    if (!state.config) {
        $("k-welcome").hidden = false;
        $("k-welcome").textContent = T(
            "This kiosk needs a connection the first time it starts."
        );
    }
    setInterval(() => syncNow().catch(ignoreError), SYNC_INTERVAL);
    setInterval(() => refresh(false), 60 * 1000);
}

start();
