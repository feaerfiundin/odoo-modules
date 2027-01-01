// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {Component, onWillStart, useState} from "@odoo/owl";
import {deserializeDateTime, formatDateTime} from "@web/core/l10n/dates";
import {ConfirmationDialog} from "@web/core/confirmation_dialog/confirmation_dialog";
import {Dialog} from "@web/core/dialog/dialog";
import {_t} from "@web/core/l10n/translation";
import {useService} from "@web/core/utils/hooks";

/*
 * Summary: Readable message from an Odoo RPC error
 * Parameters: error    - error of an RPC call
 *             fallback - text when the error has no message
 * Return: String
 */
function errorMessage(error, fallback) {
    return (
        error?.data?.message ||
        (typeof error?.message === "string" && error.message) ||
        fallback
    );
}

// Popup "Versions": list with comments (editable), activate, restore as a new
// version, copy into a new report, delete (never the active version), and
// discard the draft when there is one.
export class VersionsDialog extends Component {
    static template = "report_studio.VersionsDialog";
    static components = {Dialog};
    static props = {
        close: Function,
        reportId: Number,
        reportName: String,
        canWrite: Boolean,
        hasDraft: Boolean,
        onReload: Function,
        onOpenReport: Function,
    };

    /*
     * Summary: Services and state of the Versions dialog; the versions are loaded
     *          before it opens
     */
    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.state = useState({
            versions: [],
            copyNames: {},
            hasDraft: this.props.hasDraft,
        });
        onWillStart(() => this.load());
    }

    /*
     * Summary: Load the versions of the report, newest first, with date and author
     */
    async load() {
        const versions = await this.orm.searchRead(
            "rs.report.version",
            [["report_id", "=", this.props.reportId]],
            ["version_no", "comment", "is_active", "user_id", "create_date"],
            {order: "version_no desc"}
        );
        this.state.versions = versions.map((v) => ({
            ...v,
            date: v.create_date
                ? formatDateTime(deserializeDateTime(v.create_date))
                : "",
            author: v.user_id ? v.user_id[1] : "",
        }));
    }

    /*
     * Summary: Call a method of the report; a failure is notified and raised again
     * Parameters: method - method of rs.report
     *             args   - arguments after the report ids
     * Return: Result of the call
     */
    async call(method, ...args) {
        try {
            return await this.orm.call("rs.report", method, [
                [this.props.reportId],
                ...args,
            ]);
        } catch (error) {
            this.notification.add(errorMessage(error, _t("Change failed")), {
                type: "danger",
            });
            throw error;
        }
    }

    /*
     * Summary: Change the comment of a version
     * Parameters: version - version row
     *             ev      - change event of the input
     */
    async onComment(version, ev) {
        await this.call("set_version_comment", version.id, ev.target.value);
        version.comment = ev.target.value;
    }

    /*
     * Summary: With a draft, activating or restoring a version discards it (the editor
     *          shows the draft otherwise): ask first
     * Return: Promise of a boolean: true to go on
     */
    confirmDiscardDraft() {
        if (!this.state.hasDraft) {
            return Promise.resolve(true);
        }
        return new Promise((resolve) => {
            this.dialog.add(
                ConfirmationDialog,
                {
                    title: _t("Discard the draft?"),
                    body: _t(
                        "There is a draft: activating or restoring a version discards it. Do you want to continue?"
                    ),
                    confirmLabel: _t("Discard the draft and continue"),
                    confirm: async () => {
                        await this.call("discard_draft");
                        this.state.hasDraft = false;
                        resolve(true);
                    },
                    cancel: () => resolve(false),
                },
                {onClose: () => resolve(false)}
            );
        });
    }

    /*
     * Summary: Make a version the active one, after the draft confirmation
     * Parameters: version - version row
     */
    async activate(version) {
        if (!(await this.confirmDiscardDraft())) {
            return;
        }
        await this.call("activate_version_by_id", version.id);
        this.notification.add(
            _t("Version %s is now the active one", version.version_no),
            {
                type: "success",
            }
        );
        await this.load();
        await this.props.onReload();
    }

    /*
     * Summary: Restore a version as a new version, after the draft confirmation
     * Parameters: version - version row
     */
    async restore(version) {
        if (!(await this.confirmDiscardDraft())) {
            return;
        }
        await this.call("restore_version_by_id", version.id);
        this.notification.add(_t("Version restored as a new version"), {
            type: "success",
        });
        await this.load();
        await this.props.onReload();
    }

    /*
     * Summary: Copy a version into a new report and open it
     * Parameters: version - version row
     */
    async copy(version) {
        const name =
            (this.state.copyNames[version.id] || "").trim() ||
            _t("%s (copy)", this.props.reportName);
        const newId = await this.call("copy_version_by_id", version.id, name);
        this.props.close();
        await this.props.onOpenReport(newId);
        this.notification.add(_t("New report created from the copy"), {
            type: "success",
        });
    }

    /*
     * Summary: Delete a version, after a confirmation
     * Parameters: version - version row
     */
    delete(version) {
        this.dialog.add(ConfirmationDialog, {
            title: _t("Delete Version"),
            body: _t("Delete version %s? This cannot be undone.", version.version_no),
            confirmLabel: _t("Delete the version"),
            confirm: async () => {
                await this.call("delete_version_by_id", version.id);
                await this.load();
            },
            cancel: () => {
                // Cancel only closes the dialog
            },
        });
    }

    /*
     * Summary: Discard the draft, after a confirmation
     */
    async discardDraft() {
        await this.call("discard_draft");
        this.state.hasDraft = false;
        this.notification.add(_t("Draft discarded"), {type: "info"});
        await this.props.onReload();
    }
}

// Popup of the Save button: new version or only the work in progress (draft,
// not printed), with the comment of the version.
export class SaveDialog extends Component {
    static template = "report_studio.SaveDialog";
    static components = {Dialog};
    static props = {
        close: Function,
        comment: {type: String, optional: true},
        onSave: Function,
    };

    /*
     * Summary: State of the Save dialog: new version or draft, comment
     */
    setup() {
        this.state = useState({
            newVersion: true,
            comment: this.props.comment || "",
            saving: false,
        });
    }

    /*
     * Summary: Save through the editor callback; the dialog closes when it succeeds
     */
    async save() {
        this.state.saving = true;
        try {
            const done = await this.props.onSave({
                newVersion: this.state.newVersion,
                comment: this.state.comment.trim(),
            });
            if (done) {
                this.props.close();
            }
        } finally {
            this.state.saving = false;
        }
    }
}

// Popup "Save as Block": name and model of the reusable block.
export class SaveBlockDialog extends Component {
    static template = "report_studio.SaveBlockDialog";
    static components = {Dialog};
    static props = {
        close: Function,
        caption: String,
        // [{model, label, prefix}]: the report model, or a linked model when all
        // the field paths of the block go through the same many2one field.
        models: Array,
        onSave: Function,
    };

    /*
     * Summary: State of the Save as Block dialog: name and model (the last option by
     *          default)
     */
    setup() {
        this.state = useState({
            name: "",
            choice: this.props.models.length - 1,
            saving: false,
        });
    }

    /*
     * Summary: Save the block through the editor callback; the dialog closes when it
     *          succeeds
     */
    async save() {
        this.state.saving = true;
        try {
            const done = await this.props.onSave({
                name: this.state.name,
                option: this.props.models[this.state.choice],
            });
            if (done) {
                this.props.close();
            }
        } finally {
            this.state.saving = false;
        }
    }
}

// Popup asking which field links the document to the model of a reusable
// block (e.g. Customer or Delivery Address for a contact block).
export class LinkDialog extends Component {
    static template = "report_studio.LinkDialog";
    static components = {Dialog};
    static props = {
        close: Function,
        blockName: String,
        links: Array,
        onChoose: Function,
    };

    /*
     * Summary: Question of the dialog with the block name
     * Return: String
     */
    get question() {
        return _t(
            'Which data of the document should the block "%s" show?',
            this.props.blockName
        );
    }

    /*
     * Summary: Choose a field and close
     * Parameters: link - chosen link {field, label}
     */
    choose(link) {
        this.props.onChoose(link);
        this.props.close();
    }
}

// Popup of the Template button: the active templates usable in this report.
export class TemplatePickDialog extends Component {
    static template = "report_studio.TemplatePickDialog";
    static components = {Dialog};
    static props = {
        close: Function,
        templates: Array,
        onChoose: Function,
    };

    /*
     * Summary: Choose a template and close
     * Parameters: template - chosen template
     */
    choose(template) {
        this.props.close();
        this.props.onChoose(template);
    }
}

// Popup "Save as Template": name of the new template.
export class SaveTemplateDialog extends Component {
    static template = "report_studio.SaveTemplateDialog";
    static components = {Dialog};
    static props = {
        close: Function,
        onSave: Function,
    };

    /*
     * Summary: State of the Save as Template dialog: the name
     */
    setup() {
        this.state = useState({name: "", saving: false});
    }

    /*
     * Summary: Save the template through the editor callback; the dialog closes when
     *          it succeeds
     */
    async save() {
        this.state.saving = true;
        try {
            if (await this.props.onSave(this.state.name)) {
                this.props.close();
            }
        } finally {
            this.state.saving = false;
        }
    }
}
