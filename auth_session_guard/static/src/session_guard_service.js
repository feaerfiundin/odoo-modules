import { registry } from "@web/core/registry";
import { session } from "@web/session";

/*
 * Summary: Web client service: starts the idle timer with the parameters that
 *          the server puts in the session data (session_guard), when there is a
 *          timeout
 */
export const sessionGuardService = {
    start() {
        const cfg = session.session_guard;
        if (cfg && cfg.timeout && window.SessionGuard) {
            window.SessionGuard.start(cfg);
        }
    },
};

registry.category("services").add("auth_session_guard", sessionGuardService);
