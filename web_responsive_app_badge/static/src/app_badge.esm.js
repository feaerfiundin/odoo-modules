/* License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */
import {useState} from "@odoo/owl";
import {AppMenuItem} from "@web_responsive/components/apps_menu_item/apps_menu_item.esm";
import {_t} from "@web/core/l10n/translation";
import {patch} from "@web/core/utils/patch";
import {useService} from "@web/core/utils/hooks";

export const DISCUSS_XMLID = "mail.menu_root_discuss";

/**
 * Inbox to process and sending failures: MessagingMenu.counter of
 * mail/static/src/core/web/messaging_menu_patch.js, without the prompts to
 * install the app and to enable notifications.
 */
export function mailCounter(store) {
    return (
        (store.inbox?.counter || 0) +
        (store.failures || []).reduce((acc, f) => acc + parseInt(f.notifications.length), 0)
    );
}

/**
 * Conversations with unread messages, one per conversation: the part added by
 * mail/static/src/discuss/core/web/messaging_menu_patch.js. It removes channel
 * mentions, already counted in mailCounter through the inbox.
 */
export function channelsCounter(store) {
    const threads = Object.values(store.Thread?.records || {});
    const channels =
        store.channels?.status !== "fetched"
            ? store.initChannelsUnreadCounter || 0
            : threads.filter(
                  (thread) =>
                      thread.displayToSelf &&
                      !thread.isMuted &&
                      (thread.selfMember?.message_unread_counter ||
                          thread.message_needaction_counter)
              ).length;
    const channelsNeedaction = threads.reduce(
        (acc, thread) =>
            acc + (thread.model === "discuss.channel" ? thread.message_needaction_counter : 0),
        0
    );
    return channels - channelsNeedaction;
}

/**
 * Same number as the messaging menu bell: inbox to process, sending failures and
 * conversations with unread messages.
 */
export function discussCounter(store) {
    return Math.max(mailCounter(store) + channelsCounter(store), 0);
}

patch(AppMenuItem.prototype, {
    setup() {
        super.setup();
        if (this.props.app.xmlid === DISCUSS_XMLID) {
            this.badgeStore = useState(useService("mail.store"));
        }
    },
    get badgeCount() {
        return this.badgeStore ? discussCounter(this.badgeStore) : 0;
    },
    get badgeLabel() {
        const count = this.badgeCount;
        return count > 99 ? "99+" : String(count);
    },
    get badgeTitle() {
        return _t("%s to read", this.badgeCount);
    },
});
