/* License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl). */
import {useState} from "@odoo/owl";
import {AppMenuItem} from "@web_responsive/components/apps_menu_item/apps_menu_item.esm";
import {patch} from "@web/core/utils/patch";
import {useService} from "@web/core/utils/hooks";

export const DISCUSS_XMLID = "mail.menu_root_discuss";

/**
 * Stesso numero della campanella dei messaggi (MessagingMenu.counter di mail
 * e discuss): posta in arrivo da gestire, errori di invio e conversazioni con
 * messaggi non letti (una per conversazione).
 */
export function discussCounter(store) {
    let value =
        (store.inbox?.counter || 0) +
        (store.failures || []).reduce((acc, f) => acc + parseInt(f.notifications.length), 0);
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
    value += channels - channelsNeedaction;
    return Math.max(value, 0);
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
});
