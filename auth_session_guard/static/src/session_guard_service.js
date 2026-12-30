import { registry } from "@web/core/registry";
import { session } from "@web/session";

export const sessionGuardService = {
    start() {
        const cfg = session.session_guard;
        if (cfg && cfg.timeout && window.SessionGuard) {
            window.SessionGuard.start(cfg);
        }
    },
};

registry.category("services").add("auth_session_guard", sessionGuardService);
