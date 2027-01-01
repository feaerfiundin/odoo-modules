/* Attendance Kiosk - Identification by badge or name and PIN, the PIN pad and the employee screen.
 * Part of the kiosk script: see kiosk_core.js for the order of the files.
 */
/* The kiosk files are classic scripts sharing the global scope of the kiosk page,
 * loaded in order outside the Odoo asset bundles (see kiosk_core.js): "use strict"
 * covers the whole file, the top-level names are global on purpose and the functions
 * run only after every file has loaded, so these three rules do not apply. */
/* eslint-disable strict, no-implicit-globals, no-use-before-define */
/* global NetworkError, OFFLINE_PIN_ATTEMPTS, T, doAction, dueQuestionnaires, el, eligibility, fmtStamp, isShown, mergeEmployee, personCard, questionnaire, request, resetTimer, sha256, show, showQuestionnaires, showResult, signInState, state, visitorExit */
/* exported buildKeypad, identifyBadge, offlineAllowed, selectName */
"use strict";

// ── Identification ──────────────────────────────────────────────────────
/*
 * Summary: Whether the kiosk may go on without the server; if not, show why
 * Return: Boolean
 */
function offlineAllowed() {
    if (state.config && state.config.offline) return true;
    showResult("error", T("The kiosk is offline"), [
        T("Please try again shortly or see your supervisor."),
    ]);
    return false;
}

/*
 * Summary: Identify a worker by badge: by the server, or offline by the hashed badge
 *          IDs of the roster; a visitor badge records the visitor's exit
 * Parameters: code - badge ID read by the scanner or the camera
 */
async function identifyBadge(code) {
    if (!state.config || !code) return;

    // A kiosk without badge identification reads only visitor badges
    if (!state.config.identify_badge) {
        if (state.config.visitors) visitorExit(code);
        return;
    }
    // Online first; offline, look for the hash of the badge in the roster
    try {
        const response = await request("/identify", {method: "badge", badge: code});
        if (response.ok && response.data.status === "visitor_badge")
            return visitorExit(code);
        return handleIdentify(response);
    } catch (e) {
        if (!(e instanceof NetworkError)) throw e;
    }
    if (!offlineAllowed()) return;
    const hash = await sha256(state.config.salt + ":" + code);
    const employee = hash && state.roster.find((e) => e.badge === hash);
    if (!employee) {
        showResult("error", T("Badge not recognised"), [
            T("Please try again or see your supervisor."),
        ]);
        return;
    }
    showEmployee(employee, null, null);
}

/*
 * Summary: A worker tapped their name: ask the PIN, or identify them at once
 * Parameters: employee - roster entry
 */
function selectName(employee) {
    if (state.config.require_pin) {
        state.current = {employee: employee};
        state.pin = "";
        $("k-pin-person").replaceChildren(...personCard(employee));
        $("k-pin-message").textContent = "";
        renderPin();
        show("pin");
    } else {
        identifyName(employee, "");
    }
}

/*
 * Summary: Identify a worker by name and PIN: by the server, or offline by the hashed
 *          PINs of the roster, with the same limit on wrong PINs
 * Parameters: employee - roster entry
 *             pin      - digits typed, empty when the kiosk asks no PIN
 */
async function identifyName(employee, pin) {
    // Online: the server checks the PIN and counts the wrong ones
    try {
        const response = await request("/identify", {
            method: "name",
            employee_id: employee.id,
            pin: pin,
        });
        if (response.data.code === "bad_pin" || response.status === 429) {
            pinError(response.data.message);
            return;
        }
        return handleIdentify(response);
    } catch (e) {
        if (!(e instanceof NetworkError)) throw e;
    }

    // Offline: compare the hash of the PIN with the roster, with the same limit on failures
    if (!offlineAllowed()) return;
    if (state.config.require_pin) {
        if (!employee.has_pin) {
            showResult("error", T("You do not have a PIN yet"), [
                T("Please see your supervisor."),
            ]);
            return;
        }
        const failures = (state.pinFailures[employee.id] || []).filter(
            (t) => Date.now() - t < 5 * 60 * 1000
        );
        if (failures.length >= OFFLINE_PIN_ATTEMPTS) {
            pinError(
                T("Too many wrong PINs. Please wait a few minutes and try again.")
            );
            return;
        }
        const hash = await sha256(state.config.salt + ":" + pin);
        if (!hash || hash !== employee.pin) {
            failures.push(Date.now());
            state.pinFailures[employee.id] = failures;
            pinError(T("Wrong PIN. Please try again."));
            return;
        }
    }
    showEmployee(employee, null, null);
}

/*
 * Summary: Show the employee screen after a successful identification, or the error
 * Parameters: response - answer of request('/identify')
 */
function handleIdentify(response) {
    if (!response.ok) {
        showResult(
            "error",
            response.data.message || T("Sign in is not available."),
            []
        );
        return;
    }
    const employee = mergeEmployee(response.data.employee);
    showEmployee(employee, response.data.ticket, response.data.due);
}

// ── PIN pad ─────────────────────────────────────────────────────────────
/*
 * Summary: Show one dot per digit typed, at least four
 */
function renderPin() {
    $("k-pin-dots").replaceChildren(
        ...Array.from({length: Math.max(4, state.pin.length)}, (_, i) =>
            el("span", {
                class: "k-pin-dot" + (i < state.pin.length ? " k-pin-dot-full" : ""),
            })
        )
    );
}

/*
 * Summary: Handle a key of the PIN pad: a digit (12 at most), back or OK
 * Parameters: key - '0'-'9', 'back' or 'ok'
 */
function pinKey(key) {
    resetTimer();
    if (key === "back") state.pin = state.pin.slice(0, -1);
    else if (key === "ok") {
        if (state.pin && state.current) identifyName(state.current.employee, state.pin);
        return;
    } else if (state.pin.length < 12) state.pin += key;
    $("k-pin-message").textContent = "";
    renderPin();
}

/*
 * Summary: Clear the PIN, show the message and shake the dots
 * Parameters: message - text to show, 'Wrong PIN.' by default
 */
function pinError(message) {
    state.pin = "";
    renderPin();
    $("k-pin-message").textContent = message || T("Wrong PIN.");
    const dots = $("k-pin-dots");
    dots.classList.remove("k-shake");
    // Read the layout so the browser starts the shake animation again
    dots.getBoundingClientRect();
    dots.classList.add("k-shake");
    if (!isShown("pin")) show("pin");
}

/*
 * Summary: Create the keys of the PIN pad
 */
function buildKeypad() {
    const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "back", "0", "ok"];
    $("k-keypad").replaceChildren(
        ...keys.map((key) =>
            el(
                "button",
                {
                    type: "button",
                    class: "k-key" + (key === "ok" ? " k-key-ok" : ""),
                    onclick: () => pinKey(key),
                },
                key === "back" ? "⌫" : key === "ok" ? T("OK") : key
            )
        )
    );
}

// ── Employee ────────────────────────────────────────────────────────────
/*
 * Summary: Show the identified worker with their state and the buttons they may use:
 *          sign out when signed in here, sign in when signed out, and both when
 *          signed in elsewhere, disabled when that kiosk refuses them
 * Parameters: employee - roster entry
 *             ticket   - ticket from the server, null offline
 *             due      - questionnaire ids due from the server, null to work them out
 */
function showEmployee(employee, ticket, due) {
    state.current = {employee: employee, ticket: ticket, due: due};
    const status = signInState(employee);
    const access = eligibility(employee);
    $("k-emp-person").replaceChildren(...personCard(employee));

    // Where the worker is signed in, and why they may be refused
    let statusText = "";
    if (status.state === "here")
        statusText = T("Signed in here since %s", fmtStamp(status.open.check_in));
    else if (status.state === "elsewhere")
        statusText = T(
            "Signed in at %s since %s",
            status.open.kiosk_name,
            fmtStamp(status.open.check_in)
        );
    else statusText = T("Not signed in");
    $("k-emp-status").textContent = statusText;

    const showWarnings = status.state !== "here" && access.ok;
    $("k-emp-warnings").replaceChildren(
        ...(showWarnings ? access.warnings : []).map((w) => el("li", {}, w))
    );
    const needsAccess = status.state !== "here";
    $("k-emp-reasons").replaceChildren(
        ...(needsAccess && !access.ok ? access.reasons : []).map((r) => el("li", {}, r))
    );

    // Buttons for what the worker may do from here
    const buttons = [];
    if (status.state === "here") {
        buttons.push(
            actionButton(T("Sign Out"), "k-btn-danger", () => doAction("sign_out"))
        );
    } else if (status.state === "out") {
        if (access.ok)
            buttons.push(actionButton(T("Sign In"), "k-btn-primary", startSignIn));
    } else {
        if (access.ok) {
            buttons.push(
                actionButton(
                    T("Sign In Here"),
                    "k-btn-primary",
                    startSignIn,
                    status.open.block_in
                        ? T("Sign out at %s first.", status.open.kiosk_name)
                        : null
                )
            );
        }
        buttons.push(
            actionButton(
                T("Sign Out"),
                "k-btn-danger",
                () => doAction("sign_out"),
                status.open.block_out
                    ? T("You must sign out at %s.", status.open.kiosk_name)
                    : null
            )
        );
    }
    $("k-emp-actions").replaceChildren(...buttons);
    show("employee");
}

/*
 * Summary: Big action button, disabled with the reason below it when refused
 * Parameters: label         - text of the button
 *             kind          - extra class, e.g. 'k-btn-primary'
 *             handler       - click handler
 *             blockedReason - text when the action is refused, null otherwise
 * Return: Element
 */
function actionButton(label, kind, handler, blockedReason) {
    return el(
        "div",
        {class: "k-action"},
        el(
            "button",
            {
                type: "button",
                class: "k-btn k-btn-lg " + kind,
                disabled: Boolean(blockedReason),
                onclick: handler,
            },
            label
        ),
        blockedReason ? el("div", {class: "k-action-note"}, blockedReason) : null
    );
}

/*
 * Summary: Ask the questionnaires due, or sign in straight away
 */
function startSignIn() {
    const current = state.current;
    const due = current.due || dueQuestionnaires(current.employee);
    const questionnaires = due.map(questionnaire).filter(Boolean);
    if (questionnaires.length) showQuestionnaires(questionnaires);
    else doAction("sign_in", []);
}
