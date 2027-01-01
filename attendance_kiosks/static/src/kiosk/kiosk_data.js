/* Attendance Kiosk - Roster and settings kept on the device, sync of the offline events, and the
 * sign in rules mirrored from the server for offline use.
 * Part of the kiosk script: see kiosk_core.js for the order of the files.
 */
/* The kiosk files are classic scripts sharing the global scope of the kiosk page,
 * loaded in order outside the Odoo asset bundles (see kiosk_core.js): "use strict"
 * covers the whole file, the top-level names are global on purpose and the functions
 * run only after every file has loaded, so these three rules do not apply. */
/* eslint-disable strict, no-implicit-globals, no-use-before-define */
/* global NetworkError, STORE, isoDate, renderConfig, renderFooter, renderGrid, request, save, state */
/* exported applyEventLocally, dueQuestionnaires, eligibility, mergeEmployee, questionnaire, refresh, signInState, storeRoster, syncNow */
"use strict";

// ── Data ────────────────────────────────────────────────────────────────
/*
 * Summary: Worker of the roster with an id
 * Parameters: id - employee id
 * Return: Roster entry, or undefined
 */
function rosterById(id) {
    return state.roster.find((e) => e.id === id);
}

/*
 * Summary: Save the roster in localStorage, for the next start, only when the kiosk may
 *          work offline; otherwise remove any copy, so names and jobs do not stay on
 *          the device
 */
function storeRoster() {
    if (state.config && state.config.offline) {
        save("roster", state.roster);
    } else {
        try {
            localStorage.removeItem(STORE + "roster");
        } catch {
            /* Storage blocked: nothing saved anyway */
        }
    }
}

/*
 * Summary: Put fresh data of a worker from the server into the roster, keeping the
 *          hashes the identification answers leave out, then re-apply the events
 *          still waiting to sync, which the server has not seen yet
 * Parameters: fresh - employee data from the server
 * Return: The roster entry
 */
function mergeEmployee(fresh) {
    const existing = rosterById(fresh.id);
    if (existing) {
        // Identification responses leave out the hashed badge / PIN.
        Object.assign(existing, fresh, {
            badge: fresh.badge === undefined ? existing.badge : fresh.badge,
            pin: fresh.pin === undefined ? existing.pin : fresh.pin,
        });
    } else {
        state.roster.push(fresh);
    }
    // Re-apply anything this kiosk recorded that the server has not seen yet.
    const employee = rosterById(fresh.id);
    state.queue
        .filter((ev) => ev.employee_id === employee.id)
        .forEach((ev) => applyEventLocally(employee, ev));
    storeRoster();
    return employee;
}

/*
 * Summary: Download settings and roster again, at most every refresh_minutes unless
 *          forced, after syncing the queued events; network errors are ignored
 * Parameters: force - true to refresh now
 */
async function refresh(force) {
    const minutes = (state.config && state.config.refresh_minutes) || 15;
    if (!force && Date.now() - state.lastRefresh < minutes * 60 * 1000) return;
    try {
        // Queued events first, so the roster comes back with them applied
        await syncNow();
        const [config, roster] = await Promise.all([
            request("/config.json"),
            request("/roster.json", undefined, 30000),
        ]);
        if (config.ok && roster.ok) {
            state.config = config.data;
            save("config", state.config);
            state.roster = roster.data.employees || [];
            state.queue.forEach((ev) => {
                const employee = rosterById(ev.employee_id);
                if (employee) applyEventLocally(employee, ev);
            });
            storeRoster();
            state.lastRefresh = Date.now();
            save("refreshed", state.lastRefresh);
            renderConfig();
            renderGrid();
        }
    } catch (e) {
        if (!(e instanceof NetworkError)) console.error(e);
    }
}

/*
 * Summary: Send the events recorded offline and drop those the server has handled;
 *          only one sync runs at a time
 * Return: Promise of true when the queue is empty or was sent, false when the server refused it
 */
async function syncNow() {
    if (state.syncing || !state.queue.length) return true;
    state.syncing = true;
    try {
        const batch = state.queue.slice();
        const response = await request(
            "/sync",
            {
                // The server does not need the local "blocked" flag
                events: batch.map((event) => {
                    const sent = {...event};
                    delete sent.blocked;
                    return sent;
                }),
            },
            30000
        );
        if (!response.ok) return false;
        const done = new Set((response.data.results || []).map((r) => r.id));
        state.queue = state.queue.filter((ev) => !done.has(ev.id));
        save("queue", state.queue);
        renderFooter();
        return true;
    } finally {
        state.syncing = false;
    }
}

// ── Rules (mirrors the server, used offline) ────────────────────────────
/*
 * Summary: Offline copy of attendance.kiosk._kiosk_auto_sign_out_due, at the device's time
 * Parameters: checkIn - Date of the sign in
 * Return: Date of the automatic sign out, or null when it is off
 */
function autoSignOutAt(checkIn) {
    const auto = state.config && state.config.auto_sign_out;
    if (!auto || !auto.enabled) return null;
    if (auto.type === "duration") {
        return auto.hours > 0
            ? new Date(checkIn.getTime() + auto.hours * 3600 * 1000)
            : null;
    }
    const minutes = Math.min(Math.round(auto.time * 60), 24 * 60 - 1);
    const due = new Date(checkIn);
    due.setHours(Math.floor(minutes / 60), minutes % 60, 0, 0);
    if (due <= checkIn) due.setDate(due.getDate() + 1);
    return due;
}

/*
 * Summary: Open attendance of a worker, unless its automatic sign out has passed
 * Parameters: employee - roster entry
 * Return: The 'open' data of the roster, or null
 */
function openAttendance(employee) {
    const open = employee.open;
    if (!open) return null;
    if (open.auto_out && new Date(open.auto_out) <= new Date()) return null;
    return open;
}

/*
 * Summary: Where the worker is signed in
 * Parameters: employee - roster entry
 * Return: {state: 'out'}, or {state: 'here' or 'elsewhere', open}
 */
function signInState(employee) {
    const open = openAttendance(employee);
    if (!open) return {state: "out"};
    if (open.kiosk_id === state.config.id) return {state: "here", open: open};
    return {state: "elsewhere", open: open};
}

/*
 * Summary: Whether the worker may sign in, with the reasons and warnings from the server
 * Parameters: employee - roster entry
 * Return: {ok, reasons, warnings}
 */
function eligibility(employee) {
    const reasons = (employee.reasons || []).slice();
    return {ok: !reasons.length, reasons: reasons, warnings: employee.warnings || []};
}

/*
 * Summary: Offline copy of the questionnaire triggers (questionnaire line _is_due):
 *          questionnaires the worker must answer to sign in now
 * Parameters: employee - roster entry
 * Return: Array of questionnaire ids
 */
function dueQuestionnaires(employee) {
    const today = isoDate(new Date());
    const history = employee.history || {};
    const due = [];
    for (const line of state.config.lines || []) {
        if (!(employee.lines || []).includes(line.id)) continue;
        const fires = {
            always: true,
            first_of_day: !history.any || history.any < today,
            first_of_day_location: !history.loc || history.loc < today,
            first_at_location: !history.loc,
        }[line.trigger];
        if (fires && !due.includes(line.questionnaire_id))
            due.push(line.questionnaire_id);
    }
    return due;
}

/*
 * Summary: Questionnaire of the kiosk settings with an id
 * Parameters: id - questionnaire id
 * Return: Questionnaire data, or undefined
 */
function questionnaire(id) {
    return (state.config.questionnaires || []).find((q) => q.id === id);
}

/*
 * Summary: Update a worker in the roster as the server will once an offline event is
 *          synced: a sign in opens an attendance here (unless an answer refused it),
 *          a sign out closes it
 * Parameters: employee - roster entry, changed in place
 *             event    - queued event
 */
function applyEventLocally(employee, event) {
    if (event.action === "sign_in") {
        if (event.blocked) return;
        const time = new Date(event.time);
        const due = autoSignOutAt(time);
        employee.open = {
            kiosk_id: state.config.id,
            kiosk_name: state.config.name,
            check_in: event.time,
            auto_out: due ? due.toISOString() : null,
            block_in: false,
            block_out: false,
        };
        employee.history = {any: isoDate(time), loc: isoDate(time)};
    } else {
        employee.open = null;
    }
}
