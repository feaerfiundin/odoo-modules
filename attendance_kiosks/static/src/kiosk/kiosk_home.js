/* Attendance Kiosk - Home screen: header, name grid with pages, name search pop up, footer and clock.
 * Part of the kiosk script: see kiosk_core.js for the order of the files.
 */
/* The kiosk files are classic scripts sharing the global scope of the kiosk page,
 * loaded in order outside the Odoo asset bundles (see kiosk_core.js): "use strict"
 * covers the whole file, the top-level names are global on purpose and the functions
 * run only after every file has loaded, so these three rules do not apply. */
/* eslint-disable strict, no-implicit-globals, no-use-before-define */
/* global LOCALE, PAGE_SIZE, SEARCH_LIMIT, T, avatar, cameraAvailable, el, fmtDate, fmtTime, selectName, signInState, state */
/* exported closeSearch, openSearch, renderConfig, renderFooter, renderGrid, renderSearch, setupSwipe, tickClock, turnPage */
"use strict";

// ── Home ────────────────────────────────────────────────────────────────
/*
 * Summary: Apply the kiosk settings to the page: names, welcome text, name grid,
 *          lens and camera buttons, title of the home screen
 */
function renderConfig() {
    const config = state.config;
    if (!config) return;
    $("k-kiosk-name").textContent = config.name;
    $("k-kiosk-place").textContent = config.location + " · " + config.company;
    $("k-welcome").textContent = config.welcome || "";
    $("k-welcome").hidden = !config.welcome;
    $("k-name-select").hidden = !config.identify_name;
    $("k-search-btn").hidden = !config.identify_name;
    $("k-camera-btn").hidden = !(
        (config.identify_badge || config.visitors) &&
        cameraAvailable()
    );
    $("k-visitor-btn").hidden = !config.visitors;
    $("k-visitor-camera-btn").hidden = !cameraAvailable();
    $("k-home-title").textContent = config.identify_name
        ? T("Select your name")
        : T("Scan your badge to sign in or out");
}

/*
 * Summary: Build the button of one worker for the name grid or the search results
 * Parameters: employee - worker from the roster
 * Return: Button element that opens the PIN or the sign in screen
 */
function nameTile(employee) {
    const here = signInState(employee).state === "here";
    return el(
        "button",
        {
            type: "button",
            class: "k-tile" + (here ? " k-tile-in" : ""),
            onclick: () => {
                closeSearch();
                selectName(employee);
            },
        },
        avatar(employee, "sm"),
        el("span", {class: "k-tile-name"}, employee.name),
        here ? el("span", {class: "k-tile-status"}, T("Signed in")) : null
    );
}

/*
 * Summary: Show the current page of the name grid (PAGE_SIZE names) and the pager,
 *          which stays hidden when everybody fits on one page; refresh the search
 *          results too when the pop up is open
 */
function renderGrid() {
    if (!state.config || !state.config.identify_name) return;
    const roster = state.roster;
    const pages = Math.max(1, Math.ceil(roster.length / PAGE_SIZE));
    state.page = Math.min(Math.max(state.page, 0), pages - 1);

    // Names of the page, or a message while the roster is still loading
    const start = state.page * PAGE_SIZE;
    const tiles = roster.slice(start, start + PAGE_SIZE).map(nameTile);
    if (!tiles.length)
        tiles.push(el("div", {class: "k-empty"}, T("Loading workers...")));
    $("k-grid").replaceChildren(...tiles);

    // Pager
    $("k-pager").hidden = pages < 2;
    $("k-page-label").textContent = T("Page %s of %s", state.page + 1, pages);
    $("k-page-prev").disabled = state.page === 0;
    $("k-page-next").disabled = state.page >= pages - 1;
    if ($("k-search-modal").hidden === false) renderSearch();
}

/*
 * Summary: Move the name grid by some pages, without going past the first or the last
 * Parameters: delta - pages to move, -1 for the previous one and +1 for the next
 */
function turnPage(delta) {
    state.page += delta;
    renderGrid();
}

// ── Name search pop up ──────────────────────────────────────────────────
/*
 * Summary: Open the name search pop up with an empty field, ready to type
 */
function openSearch() {
    $("k-search").value = "";
    $("k-search-modal").hidden = false;
    renderSearch();
    $("k-search").focus();
}

/*
 * Summary: Close the name search pop up and clear its field
 */
function closeSearch() {
    $("k-search-modal").hidden = true;
    $("k-search").value = "";
}

/*
 * Summary: Show in the pop up the workers whose name contains the text typed,
 *          at most SEARCH_LIMIT of them
 */
function renderSearch() {
    const term = $("k-search").value.trim().toLowerCase();
    const found = term
        ? state.roster.filter((e) => e.name.toLowerCase().includes(term))
        : [];
    const tiles = found.slice(0, SEARCH_LIMIT).map(nameTile);
    if (!term) tiles.push(el("div", {class: "k-empty"}, T("Type part of your name.")));
    else if (!tiles.length)
        tiles.push(el("div", {class: "k-empty"}, T("No one matches that name.")));
    else if (found.length > SEARCH_LIMIT)
        tiles.push(el("div", {class: "k-empty"}, T("Keep typing to find your name.")));
    $("k-search-results").replaceChildren(...tiles);
}

/*
 * Summary: Turn the page of the name grid with a horizontal swipe, as on a phone gallery
 */
function setupSwipe() {
    const grid = $("k-grid");
    let startX = null;
    let swiped = false;
    grid.addEventListener("pointerdown", (ev) => {
        startX = ev.clientX;
    });
    grid.addEventListener("pointerup", (ev) => {
        if (startX === null) return;
        const dx = ev.clientX - startX;
        startX = null;
        swiped = Math.abs(dx) > 80;
        if (swiped) turnPage(dx < 0 ? 1 : -1);
    });

    // A swipe that ends on a name must not also select that worker
    grid.addEventListener(
        "click",
        (ev) => {
            if (!swiped) return;
            swiped = false;
            ev.stopPropagation();
            ev.preventDefault();
        },
        true
    );
}

/*
 * Summary: Show the connection state, the events waiting to sync and the install button
 */
function renderFooter() {
    const conn = $("k-conn");
    conn.textContent =
        state.online === false
            ? T("Offline")
            : state.online
              ? T("Online")
              : T("Connecting...");
    conn.className =
        "k-conn" +
        (state.online === false ? " k-conn-off" : state.online ? " k-conn-on" : "");
    const pending = $("k-pending");
    pending.hidden = !state.queue.length;
    pending.textContent = T("%s waiting to sync", state.queue.length);
    $("k-install-btn").hidden = !state.installPrompt;
}

/*
 * Summary: Show the time and the date in the header (device time)
 */
function tickClock() {
    const now = new Date();
    $("k-clock").textContent = fmtTime(now);
    $("k-date").textContent =
        now.toLocaleDateString(LOCALE, {weekday: "long"}) + " " + fmtDate(now);
}
