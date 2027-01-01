/* Attendance Kiosk - Questionnaires, and sign in and sign out online and offline.
 * Part of the kiosk script: see kiosk_core.js for the order of the files.
 */
/* The kiosk files are classic scripts sharing the global scope of the kiosk page,
 * loaded in order outside the Odoo asset bundles (see kiosk_core.js): "use strict"
 * covers the whole file, the top-level names are global on purpose and the functions
 * run only after every file has loaded, so these three rules do not apply. */
/* eslint-disable strict, no-implicit-globals, no-use-before-define */
/* global HOME_TIMEOUT, NetworkError, T, applyEventLocally, el, eligibility, fmtStamp, fmtTime, mergeEmployee, offlineAllowed, questionnaire, refresh, renderFooter, renderGrid, request, resetTimer, save, show, showResult, signInState, state, storeRoster, syncNow, uuid */
/* exported doAction, showQuestionnaires, submitQuestionnaires */
"use strict";

// ── Questionnaires ──────────────────────────────────────────────────────
/*
 * Summary: Show the questionnaires to answer before signing in, with a longer timeout
 * Parameters: questionnaires - questionnaire data from the settings
 */
function showQuestionnaires(questionnaires) {
    state.current.questionnaires = questionnaires;
    state.current.answers = {};
    const blocks = questionnaires.map((q) =>
        el(
            "fieldset",
            {class: "k-questionnaire"},
            el("legend", {}, q.name),
            q.introduction ? el("p", {class: "k-intro"}, q.introduction) : null,
            ...q.questions.map((question) => renderQuestion(q, question))
        )
    );
    $("k-questionnaires").replaceChildren(...blocks);
    $("k-questionnaire-message").textContent = "";
    show("questionnaire", HOME_TIMEOUT * 3);
}

/*
 * Summary: Store the answer to a question of the current worker
 * Parameters: q        - questionnaire data
 *             question - question data
 *             answer   - {value} or {option_id}
 */
function setAnswer(q, question, answer) {
    const answers = state.current.answers;
    answers[q.id] = answers[q.id] || {};
    answers[q.id][question.id] = answer;
    resetTimer();
}

/*
 * Summary: Build the input of a question: yes/no and choices as big buttons, text and
 *          numbers as fields
 * Parameters: q        - questionnaire data
 *             question - question data
 * Return: Element
 */
function renderQuestion(q, question) {
    const name = "q" + question.id;
    let input = null;
    const choice = (options) =>
        el(
            "div",
            {class: "k-choices"},
            ...options.map((option) =>
                el(
                    "label",
                    {class: "k-choice"},
                    el("input", {
                        type: "radio",
                        name: name,
                        value: option.value,
                        onchange: () => setAnswer(q, question, option.answer),
                    }),
                    el("span", {}, option.label)
                )
            )
        );
    if (question.type === "yes_no") {
        input = choice([
            {value: "yes", label: T("Yes"), answer: {value: "yes"}},
            {value: "no", label: T("No"), answer: {value: "no"}},
        ]);
    } else if (question.type === "choice") {
        input = choice(
            question.options.map((o) => ({
                value: o.id,
                label: o.name,
                answer: {option_id: o.id},
            }))
        );
    } else {
        input = el("input", {
            type: question.type === "number" ? "number" : "text",
            inputmode: question.type === "number" ? "decimal" : null,
            class: "k-input",
            name: name,
            oninput: (ev) => setAnswer(q, question, {value: ev.target.value}),
        });
    }
    return el(
        "div",
        {class: "k-question", "data-question": question.id},
        el(
            "div",
            {class: "k-question-text"},
            question.name,
            question.required ? el("span", {class: "k-required"}, " *") : null
        ),
        question.help ? el("div", {class: "k-question-help"}, question.help) : null,
        input
    );
}

/*
 * Summary: Whether an answer has a value or a chosen option
 * Parameters: answer - {value} or {option_id}, or undefined
 * Return: Boolean
 */
function answered(answer) {
    return (
        answer &&
        ((answer.value !== undefined && String(answer.value).trim() !== "") ||
            answer.option_id)
    );
}

/*
 * Summary: Check that the required questions are answered, marking the missing ones,
 *          then sign in with the answers
 * Parameters: ev - submit event of the form
 */
function submitQuestionnaires(ev) {
    ev.preventDefault();
    const current = state.current;
    let missing = false;
    document
        .querySelectorAll(".k-question")
        .forEach((node) => node.classList.remove("k-question-missing"));
    for (const q of current.questionnaires) {
        for (const question of q.questions) {
            const answer = (current.answers[q.id] || {})[question.id];
            if (question.required && !answered(answer)) {
                missing = true;
                const node = document.querySelector(
                    '[data-question="' + question.id + '"]'
                );
                if (node) node.classList.add("k-question-missing");
            }
        }
    }
    if (missing) {
        $("k-questionnaire-message").textContent = T(
            "Please answer every question marked *."
        );
        return;
    }
    const answers = current.questionnaires.map((q) => ({
        questionnaire_id: q.id,
        answers: current.answers[q.id] || {},
    }));
    doAction("sign_in", answers);
}

/*
 * Summary: Offline copy of the blocking answers check: messages of the
 *          questionnaires whose answers refuse the sign in
 * Parameters: answers - [{questionnaire_id, answers}] as sent to the server
 * Return: Array of texts, empty when the sign in may go on
 */
function blockedMessages(answers) {
    const messages = [];
    for (const entry of answers) {
        const q = questionnaire(entry.questionnaire_id);
        if (!q) continue;
        const blocks = q.questions.some((question) => {
            const answer = entry.answers[question.id] || {};
            if (question.type === "yes_no")
                return answer.value && answer.value === question.blocking_answer;
            if (question.type === "choice")
                return question.options.some(
                    (o) => o.id === answer.option_id && o.blocks
                );
            return false;
        });
        if (blocks)
            messages.push(
                q.blocked_message || T("Based on your answers you cannot sign in.")
            );
    }
    return messages;
}

// ── Sign in / out ───────────────────────────────────────────────────────
/*
 * Summary: Sign in or out: by the server when online and the worker has a ticket,
 *          after sending the queued events; otherwise offline, if allowed
 * Parameters: action  - 'sign_in' or 'sign_out'
 *             answers - questionnaire answers for a sign in
 */
async function doAction(action, answers) {
    const current = state.current;
    if (!current) return;
    const employee = current.employee;
    if (current.ticket) {
        try {
            if (!(await syncNow())) throw new NetworkError("sync failed");
            const response = await request("/action", {
                ticket: current.ticket,
                employee_id: employee.id,
                action: action,
                answers: answers || [],
            });
            return handleActionResult(response);
        } catch (e) {
            if (!(e instanceof NetworkError)) throw e;
        }
    }
    if (!offlineAllowed()) return;
    offlineAction(employee, action, answers || []);
}

/*
 * Summary: Show the result of a sign in or sign out by the server, and update the grid
 * Parameters: response - answer of request('/action')
 */
function handleActionResult(response) {
    const data = response.data || {};
    if (data.employee) mergeEmployee(data.employee);
    const employee = state.current.employee;

    // The identification expired: start again
    if (data.code === "ticket") {
        showResult("error", T("Please scan your badge or select your name again."), []);
        return;
    }

    // Result screen for each outcome of the server
    switch (data.status) {
        case "signed_in":
            showWelcome(
                employee,
                T("Signed in at %s", fmtStamp(data.time)),
                data.transferred_from
            );
            break;
        case "signed_out":
            showGoodbye(employee, T("Signed out at %s", fmtStamp(data.time)));
            break;
        case "questionnaire_required": {
            const questionnaires = (data.questionnaire_ids || [])
                .map(questionnaire)
                .filter(Boolean);
            if (questionnaires.length) {
                showQuestionnaires(questionnaires);
                $("k-questionnaire-message").textContent = data.message || "";
            } else {
                refresh(true);
                showResult("error", T("Please try again"), [
                    T("The kiosk has been updated."),
                ]);
            }
            break;
        }
        case "blocked":
            showResult("error", T("You cannot sign in"), data.messages || []);
            break;
        case "refused":
            showResult("error", T("You cannot sign in here"), data.reasons || []);
            break;
        default:
            showResult(
                "error",
                data.message || T("Something went wrong. Please try again."),
                []
            );
    }
    renderGrid();
}

/*
 * Summary: Result screen of a sign in, online or offline
 * Parameters: employee        - roster entry
 *             timeLine        - translated line with the time of the sign in
 *             transferredFrom - name of the kiosk the worker was signed out of, or null
 */
function showWelcome(employee, timeLine, transferredFrom) {
    showResult("success", T("Welcome, %s", employee.name.split(" ")[0]), [
        timeLine,
        transferredFrom ? T("You have been signed out of %s.", transferredFrom) : null,
        ...eligibility(employee).warnings,
    ]);
}

/*
 * Summary: Result screen of a sign out, online or offline
 * Parameters: employee - roster entry
 *             timeLine - translated line with the time of the sign out
 */
function showGoodbye(employee, timeLine) {
    showResult("success", T("Goodbye, %s", employee.name.split(" ")[0]), [timeLine]);
}

/*
 * Summary: Record a sign in or sign out offline: queue the event, apply it to the
 *          roster and show the result
 * Parameters: employee - roster entry
 *             action   - 'sign_in' or 'sign_out'
 *             answers  - questionnaire answers for a sign in
 */
function offlineAction(employee, action, answers) {
    const now = new Date();
    const event = {
        id: uuid(),
        employee_id: employee.id,
        action: action,
        time: now.toISOString(),
        answers: answers,
    };
    const status = signInState(employee);
    const blocked = action === "sign_in" ? blockedMessages(answers) : [];
    event.blocked = blocked.length > 0;
    state.queue.push(event);
    save("queue", state.queue);
    applyEventLocally(employee, event);
    storeRoster();
    renderFooter();
    renderGrid();
    if (blocked.length) {
        showResult("error", T("You cannot sign in"), blocked);
    } else if (action === "sign_in") {
        showWelcome(
            employee,
            T("Signed in at %s (offline)", fmtTime(now)),
            status.state === "elsewhere" ? status.open.kiosk_name : null
        );
    } else {
        showGoodbye(employee, T("Signed out at %s (offline)", fmtTime(now)));
    }
}
