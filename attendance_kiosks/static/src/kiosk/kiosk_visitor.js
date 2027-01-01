/* Attendance Kiosk - Visitors: registration, visitor badge and exit.
 * Part of the kiosk script: see kiosk_core.js for the order of the files.
 */
/* The kiosk files are classic scripts sharing the global scope of the kiosk page,
 * loaded in order outside the Odoo asset bundles (see kiosk_core.js): "use strict"
 * covers the whole file, the top-level names are global on purpose and the functions
 * run only after every file has loaded, so these three rules do not apply. */
/* eslint-disable strict, no-implicit-globals */
/* global NetworkError, T, closeSearch, el, request, resetTimer, show, showResult, state */
/* exported openVisitorForm, submitVisitorForm, visitorExit, visitorSignIn */
"use strict";

// ── Visitors ────────────────────────────────────────────────────────────
/*
 * Summary: Open the visitor registration with empty fields, the hosts of the kiosk and
 *          the privacy notice, when there is one
 */
function openVisitorForm() {
    const visitors = state.config && state.config.visitors;
    if (!visitors) return;
    closeSearch();
    ["k-visitor-company", "k-visitor-name", "k-visitor-email"].forEach((id) => {
        $(id).value = "";
    });
    $("k-visitor-host").replaceChildren(
        el("option", {value: ""}, T("Choose...")),
        ...visitors.hosts.map((host) =>
            el("option", {value: String(host.id)}, host.name)
        )
    );
    $("k-visitor-privacy").hidden = !visitors.privacy_notice;
    $("k-visitor-privacy-text").textContent = visitors.privacy_notice;
    $("k-visitor-privacy-ok").checked = false;
    $("k-visitor-message").textContent = "";
    show("visitor");
}

/*
 * Summary: Check the registration and ask for a visitor badge; the server checks it
 *          all again when the badge is passed
 * Parameters: ev - submit event of the form
 */
function submitVisitorForm(ev) {
    ev.preventDefault();
    const visitors = state.config.visitors;
    const data = {
        visitor_company: $("k-visitor-company").value.trim(),
        visitor_name: $("k-visitor-name").value.trim(),
        email: $("k-visitor-email").value.trim(),
        host_id: parseInt($("k-visitor-host").value, 10) || null,
        privacy_accepted: $("k-visitor-privacy-ok").checked,
    };

    // Every field is required, the email must look like one, the notice must be read
    let message = "";
    if (!data.visitor_company || !data.visitor_name || !data.email || !data.host_id) {
        message = T("Please fill in every field marked *.");
    } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(data.email)) {
        message = T("Please enter a valid email address.");
    } else if (visitors.privacy_notice && !data.privacy_accepted) {
        message = T("Please confirm that you have read the privacy notice.");
    }
    $("k-visitor-message").textContent = message;
    if (message) return;

    // Wait for the badge: blur the fields so the scanner's keys reach the kiosk
    state.visitor = data;
    if (document.activeElement) document.activeElement.blur();
    $("k-visitor-badge-message").textContent = "";
    show("visitor-badge");
}

/*
 * Summary: Send a visitor request to the server; without a connection show that
 *          visitors need the kiosk online
 * Parameters: path - visitor route after /kiosk/<token>
 *             body - value to send as JSON
 * Return: Promise of the answer of request(), or null when the kiosk is offline
 */
async function visitorRequest(path, body) {
    try {
        return await request(path, body);
    } catch (e) {
        if (!(e instanceof NetworkError)) throw e;
        showResult("error", T("The kiosk is offline"), [
            T("Visitors can register only when the kiosk is online."),
        ]);
        return null;
    }
}

/*
 * Summary: Register the visitor with the badge they passed; a refused badge keeps the
 *          badge screen open with the reason, so another badge can be passed
 * Parameters: code - code of the visitor badge
 */
async function visitorSignIn(code) {
    if (!state.visitor) return;
    const response = await visitorRequest(
        "/visitor/sign_in",
        Object.assign({badge: code}, state.visitor)
    );
    if (!response) return;
    if (!response.ok) {
        $("k-visitor-badge-message").textContent =
            response.data.message || T("Please try again or see your supervisor.");
        resetTimer();
        return;
    }
    state.visitor = null;
    showResult("success", T("Welcome, %s", response.data.visitor), [
        T("%s has been told that you are here.", response.data.host),
        T("Visitor badge: %s", response.data.badge),
    ]);
}

/*
 * Summary: Record the exit of the visitor who passed their badge on the home screen
 * Parameters: code - code of the visitor badge
 */
async function visitorExit(code) {
    const response = await visitorRequest("/visitor/sign_out", {badge: code});
    if (!response) return;
    if (!response.ok) {
        showResult(
            response.status === 409 ? "info" : "error",
            response.data.message || T("Badge not recognised"),
            []
        );
        return;
    }
    showResult("success", T("Goodbye, %s", response.data.visitor), [
        T("Please put visitor badge %s back next to the kiosk.", response.data.badge),
    ]);
}
