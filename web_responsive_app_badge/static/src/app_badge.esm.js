/* License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */
import {useState} from "@odoo/owl";
import {AppMenuItem} from "@web_responsive/components/apps_menu_item/apps_menu_item.esm";
import {_t} from "@web/core/l10n/translation";
import {patch} from "@web/core/utils/patch";
import {useService} from "@web/core/utils/hooks";

export const DISCUSS_XMLID = "mail.menu_root_discuss";

/*
 * Summary: Inbox messages to process plus sending failures: MessagingMenu.counter
 *          of mail/static/src/core/web/messaging_menu_patch.js, without the prompts
 *          to install the app and to enable notifications
 * Parameters: store - mail.store service
 * Return: Number of items
 */
export function mailCounter(store) {
    return (
        (store.inbox?.counter || 0) +
        (store.failures || []).reduce(
            (acc, f) => acc + parseInt(f.notifications.length),
            0
        )
    );
}

/*
 * Summary: Conversations with unread messages, one per conversation: the part added
 *          by mail/static/src/discuss/core/web/messaging_menu_patch.js. Channel
 *          mentions are subtracted, as they are already counted by mailCounter
 *          through the inbox
 * Parameters: store - mail.store service
 * Return: Number, possibly negative: discussCounter adds mailCounter and keeps the
 *         total at 0 or more
 */
export function channelsCounter(store) {
    const threads = Object.values(store.Thread?.records || {});

    // Before the channels are loaded the server gives the count; afterwards it is
    // computed from the loaded conversations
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

    // Channel mentions, already in the inbox
    const channelsNeedaction = threads.reduce(
        (acc, thread) =>
            acc +
            (thread.model === "discuss.channel"
                ? thread.message_needaction_counter
                : 0),
        0
    );
    return channels - channelsNeedaction;
}

/*
 * Summary: Same number as the messaging menu bell: inbox to process, sending
 *          failures and conversations with unread messages
 * Parameters: store - mail.store service
 * Return: Number, never negative
 */
export function discussCounter(store) {
    return Math.max(mailCounter(store) + channelsCounter(store), 0);
}

// Badge on the Discuss icon of the web_responsive apps menu
patch(AppMenuItem.prototype, {
    /*
     * Summary: Only the Discuss icon reads the mail store; the other icons have no
     *          badge
     */
    setup() {
        super.setup();
        if (this.props.app.xmlid === DISCUSS_XMLID) {
            this.badgeStore = useState(useService("mail.store"));
        }
    },
    /*
     * Summary: Number shown on the badge
     * Return: Number of items to read, 0 for icons other than Discuss
     */
    get badgeCount() {
        return this.badgeStore ? discussCounter(this.badgeStore) : 0;
    },
    /*
     * Summary: Text of the badge, capped to fit the icon
     * Return: String, the count or "99+"
     */
    get badgeLabel() {
        const count = this.badgeCount;
        return count > 99 ? "99+" : String(count);
    },
    /*
     * Summary: Tooltip of the badge, translated
     * Return: String, e.g. "3 to read"
     */
    get badgeTitle() {
        return _t("%s to read", this.badgeCount);
    },
});
