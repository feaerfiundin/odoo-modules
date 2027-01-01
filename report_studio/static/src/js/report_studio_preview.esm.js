// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {Component, onWillStart, onWillUnmount, useState} from "@odoo/owl";
import {Dialog} from "@web/core/dialog/dialog";
import {_t} from "@web/core/l10n/translation";
import {useService} from "@web/core/utils/hooks";

// PDF preview in a popup, with the choice of the record.
export class PreviewDialog extends Component {
    static template = "report_studio.PreviewDialog";
    static components = {Dialog};
    static props = {
        close: Function,
        reportId: Number,
        definition: String,
        records: Array,
        recordId: [Number, Boolean],
    };

    /*
     * Summary: Services and state of the preview; the PDF is loaded before the popup
     *          opens and its URL is released on close
     */
    setup() {
        this.notification = useService("notification");
        this.state = useState({
            recordId: this.props.recordId,
            url: null,
            loading: false,
            error: "",
        });
        onWillStart(() => this.load());
        onWillUnmount(() => this.state.url && URL.revokeObjectURL(this.state.url));
    }

    /*
     * Summary: Another record chosen: load its preview
     * Parameters: ev - change event of the input
     */
    onRecordChange(ev) {
        this.state.recordId = parseInt(ev.target.value, 10);
        this.load();
    }

    /*
     * Summary: Load the PDF of the definition on the chosen record from the preview
     *          route; errors are shown in the popup
     * Return: Promise
     */
    async load() {
        if (!this.state.recordId) {
            this.state.error = _t("No record available for the preview.");
            return;
        }
        this.state.loading = true;
        this.state.error = "";
        const body = new FormData();
        body.append("report_id", this.props.reportId);
        body.append("res_id", this.state.recordId);
        body.append("definition", this.props.definition);
        body.append("csrf_token", odoo.csrf_token);
        try {
            const response = await fetch("/report_studio/preview", {
                method: "POST",
                body,
            });
            if (!response.ok) {
                const err = await response.json().catch(() => ({}));
                this.state.error = err.error || _t("Preview failed");
                this.notification.add(this.state.error, {type: "danger"});
                return;
            }
            const blob = await response.blob();
            if (this.state.url) URL.revokeObjectURL(this.state.url);
            this.state.url = URL.createObjectURL(blob);
        } finally {
            this.state.loading = false;
        }
    }
}
