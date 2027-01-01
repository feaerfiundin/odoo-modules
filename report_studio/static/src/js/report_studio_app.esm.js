// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {
    ALIGNMENTS,
    BLOCK_GROUPS,
    BORDER_STYLES,
    BORDER_WIDTHS,
    COLUMN_COUNTS,
    FONT_SIZES,
    MARGIN_SIDES,
    SEPARATOR_STYLES,
    isX2many,
} from "./report_studio_blocks.esm";
import {
    Component,
    onWillStart,
    onWillUnmount,
    useEffect,
    useRef,
    useState,
} from "@odoo/owl";
import {SaveDialog, VersionsDialog} from "./editor_dialogs.esm";
import {CanvasMixin} from "./report_studio_canvas.esm";
import {CompanyColorInput} from "./company_color.esm";
import {ConfirmationDialog} from "@web/core/confirmation_dialog/confirmation_dialog";
import {Dropdown} from "@web/core/dropdown/dropdown";
import {DropdownItem} from "@web/core/dropdown/dropdown_item";
import {EditorMixin} from "./report_studio_editor.esm";
import {FieldSelector} from "./field_selector.esm";
import {GridSectionMixin} from "./report_studio_grid_section.esm";
import {LanguagesMixin} from "./report_studio_languages.esm";
import {PreviewDialog} from "./report_studio_preview.esm";
import {PropertiesMixin} from "./report_studio_properties.esm";
import {TemplatesMixin} from "./report_studio_templates.esm";
import {_t} from "@web/core/l10n/translation";
import {errorMessage} from "./report_studio_clean.esm";
import {registry} from "@web/core/registry";
import {totalWidth} from "./column_widths.esm";
import {useService} from "@web/core/utils/hooks";
import {user} from "@web/core/user";

export class ReportStudioApp extends EditorMixin(
    CanvasMixin(
        PropertiesMixin(TemplatesMixin(LanguagesMixin(GridSectionMixin(Component))))
    )
) {
    static template = "report_studio.App";
    static components = {Dropdown, DropdownItem, FieldSelector, CompanyColorInput};
    static props = ["*"];

    /*
     * Summary: State of the editor and services. Before the first render: user rights,
     *          languages and labels, then the editor, the new report page or the list
     *          depending on the action parameters
     */
    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.action = useService("action");
        this.fontSizes = FONT_SIZES;
        this.columnCounts = COLUMN_COUNTS;
        this.totalWidth = totalWidth;
        this.canvasRef = useRef("canvas");
        // Field loader for the field selectors (cached per model).
        this.loadFields = (model) => this.fetchFields(model);
        this.isX2many = isX2many;
        this.canvasTimer = null;
        this.state = useState({
            // New | edit (the list is the standard action_rs_report_list view)
            view: "new",
            // New report
            newName: "",
            newModel: "",
            newSource: "",
            models: [],
            sources: [],
            // Editor
            reportId: false,
            reportName: "",
            modelName: "",
            mode: "blocks",
            enabled: true,
            archived: false,
            canWrite: false,
            qwebText: "",
            definition: {children: []},
            selectedUid: null,
            fieldCache: {},
            fields: [],
            records: [],
            recordId: false,
            dirty: false,
            // Work saved without a new version
            hasDraft: false,
            draftComment: "",
            // Reusable blocks usable in this report (custom content)
            customBlocks: [],
            // Templates usable in this report, kind of the edited record
            templates: [],
            reportKind: "report",
            // Fields of the "Document Layout" group (editor of a layout)
            layoutFields: [],
            // Visual view
            canvasHtml: "",
            canvasError: "",
            canvasLoading: false,
            // Languages: the one of the base texts (main), the one being edited
            langs: [],
            mainLang: "",
            editLang: "",
        });
        onWillStart(async () => {
            const [editor, system] = await Promise.all([
                user.hasGroup("report_studio.group_rs_editor"),
                user.hasGroup("base.group_system"),
            ]);
            // Editors and administrators; an archived report is read only.
            this.userCanWrite = editor || system;
            // Free QWeb runs code on the server: system administrators only
            this.userCanEditQweb = system;
            this.state.canWrite = this.userCanWrite;
            const [languages, labels] = await Promise.all([
                this.orm.call("rs.report", "get_languages", []),
                this.orm.call("rs.report", "get_editor_labels", []),
            ]);
            this.setLabels(labels);
            this.state.langs = languages.langs;
            this.state.mainLang = languages.main;
            const params = this.props.action?.params || {};
            if (params.report_id) {
                await this.openEditor(params.report_id);
            } else if (params.new) {
                await this.openNew();
            } else {
                // Opened without parameters (old menu, reloaded URL): go to the list.
                this.goToList();
            }
        });
        onWillUnmount(() => clearTimeout(this.canvasTimer));
        // New HTML of the visual view: load it in the iframe keeping the scroll.
        // Also runs when the iframe appears (from "New" to the editor).
        useEffect(
            (html, frame) => {
                if (!frame || !html) return;
                const scroll = frame.contentWindow?.scrollY || 0;
                frame.onload = () => this.setupCanvas(frame, scroll);
                frame.srcdoc = html;
            },
            () => [this.state.canvasHtml, this.canvasRef.el]
        );
        // Selection changed: only update the highlight, without redrawing.
        useEffect(
            () => this.highlightSelection(),
            () => [this.state.selectedUid]
        );
    }

    /*
     * Summary: Translated labels of toolbox, margins, alignments and separator styles
     * Parameters: labels - labels from rs.report.get_editor_labels
     */
    setLabels(labels) {
        this.labels = labels;
        this.blockLabels = labels.blocks;
        this.baseBlockGroups = BLOCK_GROUPS.map((group) => ({
            label: labels.groups[group.key],
            items: group.items.map((item) => ({
                ...item,
                label: labels.blocks[item.type],
            })),
        }));
        this.marginSides = MARGIN_SIDES.map((side) => [side, labels.margins[side]]);
        this.alignments = ALIGNMENTS.map(([key, icon]) => [
            key,
            labels.aligns[key],
            icon,
        ]);
        this.separatorStyles = SEPARATOR_STYLES.map((key) => [
            key,
            labels.separators[key],
        ]);
        this.sectionPositions = ["flow", "header", "footer"].map((key) => [
            key,
            labels.section_positions[key],
        ]);
        this.widthModes = ["full", "percent", "mm"].map((key) => [
            key,
            labels.width_modes[key],
        ]);
        this.valigns = ["top", "middle", "bottom"].map((key) => [
            key,
            labels.valigns[key],
        ]);
        this.borderStyles = BORDER_STYLES.map((key) => [key, labels.borders[key]]);
        this.borderWidths = BORDER_WIDTHS;
        this.cssPresets = labels.css_classes;
    }

    /*
     * Summary: Toolbox groups: Content, Custom Content (only when there are reusable
     *          blocks for this report), Layout
     * Return: Array of groups {label, items}
     */
    get blockGroups() {
        const custom = this.state.customBlocks.map((block) => ({
            type: "custom",
            key: `custom_${block.id}`,
            customId: block.id,
            label: block.name,
            icon: "fa-cube",
        }));
        const groups = this.baseBlockGroups.map((g) => ({
            ...g,
            items: g.items.map((i) => ({...i, key: i.type})),
        }));
        if (!custom.length) return groups;
        return [
            groups[0],
            {label: this.labels.groups.custom, items: custom},
            ...groups.slice(1),
        ];
    }

    // ----- list -----

    /*
     * Summary: Back to the Saved Layouts list: restore the one we came from (with its
     *          search, filters and groupings), otherwise open it from scratch
     * Return: Promise
     */
    async goToList() {
        const stack = this.env.config?.breadcrumbs || [];
        if (stack.length > 1) {
            try {
                await this.action.restore();
                return;
            } catch {
                // No previous controller: open the list from scratch
            }
        }
        await this.action.doAction("report_studio.action_rs_report_list", {
            clearBreadcrumbs: true,
        });
    }

    /*
     * Summary: Back to the list (button of the new report page)
     * Return: Promise
     */
    showList() {
        return this.goToList();
    }

    // ----- new report -----

    /*
     * Summary: New report page: empty fields, models and starting documents from the
     *          server
     * Return: Promise
     */
    async openNew() {
        this.state.newName = "";
        this.state.newModel = "";
        this.state.newSource = "";
        this.state.models = await this.orm.call("rs.report", "get_model_options", []);
        this.state.sources = await this.orm.call("rs.report", "get_source_catalog", []);
        this.state.view = "new";
    }

    /*
     * Summary: Starting documents of Odoo and of the modules
     * Return: Array
     */
    get nativeSources() {
        return this.state.sources.filter((s) => s.key.startsWith("action:"));
    }

    /*
     * Summary: Starting documents among the Studio reports
     * Return: Array
     */
    get studioSources() {
        return this.state.sources.filter((s) => s.key.startsWith("report:"));
    }

    /*
     * Summary: Starting document chosen
     * Parameters: ev - change event of the input
     */
    onNewSourceChange(ev) {
        this.state.newSource = ev.target.value;
    }

    /*
     * Summary: Button "Open Visual Editor": a copy of the starting document after a
     *          confirmation, otherwise a new empty report; the name is required
     */
    onOpenVisualEditor() {
        if (!this.state.newName) {
            this.notification.add(_t("Enter the report name"), {type: "warning"});
            return;
        }
        if (this.state.newSource) {
            this.confirmCopy();
        } else {
            this.createNew();
        }
    }

    /*
     * Summary: Create an empty report on the chosen model and open it; the model is
     *          required
     * Return: Promise
     */
    async createNew() {
        if (!this.state.newModel) {
            this.notification.add(_t("Choose the model"), {type: "warning"});
            return;
        }
        const newId = await this.orm.call("rs.report", "create_new_report", [], {
            name: this.state.newName,
            model_name: this.state.newModel,
        });
        await this.openEditor(newId);
    }

    /*
     * Summary: Ask before creating the editable copy of the starting document, then
     *          open it
     */
    confirmCopy() {
        this.dialog.add(ConfirmationDialog, {
            title: _t("Create Editable Copy"),
            body: _t(
                "An editable copy of the selected document will be created, with its model. The original will not be changed. Do you want to continue?"
            ),
            confirmLabel: _t("Create Copy"),
            confirm: async () => {
                const newId = await this.orm.call(
                    "rs.report",
                    "create_from_source",
                    [],
                    {
                        name: this.state.newName,
                        source_key: this.state.newSource,
                    }
                );
                await this.openEditor(newId);
            },
            cancel: () => {
                // Cancel only closes the dialog
            },
        });
    }

    // ----- top bar -----

    /*
     * Summary: Active / inactive (not the archive: Actions > Archive in the list)
     * Parameters: ev - change event of the input
     * Return: Promise
     */
    async onToggleActive(ev) {
        const enabled = ev.target.checked;
        try {
            await this.orm.write("rs.report", [this.state.reportId], {enabled});
            this.state.enabled = enabled;
            this.notification.add(
                enabled ? _t("Report activated") : _t("Report deactivated"),
                {
                    type: "info",
                }
            );
        } catch (error) {
            ev.target.checked = this.state.enabled;
            this.notification.add(errorMessage(error, _t("Change failed")), {
                type: "danger",
            });
        }
    }

    /*
     * Summary: Save popup: new version or work in progress (draft), with the comment
     */
    saveVersion() {
        this.dialog.add(SaveDialog, {
            comment: this.state.draftComment,
            onSave: async ({newVersion, comment}) => {
                try {
                    if (newVersion) {
                        await this.orm.call(
                            "rs.report",
                            "action_save_version",
                            [[this.state.reportId]],
                            {
                                definition: this.currentDefinitionJson(),
                                comment: comment || false,
                            }
                        );
                    } else {
                        await this.orm.call(
                            "rs.report",
                            "save_draft",
                            [[this.state.reportId]],
                            {
                                definition: this.currentDefinitionJson(),
                                comment: comment || false,
                            }
                        );
                    }
                } catch (error) {
                    this.notification.add(errorMessage(error, _t("Save failed")), {
                        type: "danger",
                    });
                    return false;
                }
                this.state.dirty = false;
                this.state.hasDraft = !newVersion;
                this.state.draftComment = newVersion ? "" : comment;
                this.notification.add(
                    newVersion ? _t("Version saved") : _t("Draft saved"),
                    {
                        type: "success",
                    }
                );
                return true;
            },
        });
    }

    /*
     * Summary: Versions popup of the report
     */
    openVersions() {
        this.dialog.add(VersionsDialog, {
            reportId: this.state.reportId,
            reportName: this.state.reportName,
            canWrite: this.state.canWrite,
            hasDraft: this.state.hasDraft,
            onReload: () => this.selectReport(this.state.reportId),
            onOpenReport: (id) => this.openEditor(id),
        });
    }

    /*
     * Summary: Preview popup with the definition being edited
     */
    preview() {
        this.dialog.add(PreviewDialog, {
            reportId: this.state.reportId,
            definition: this.currentDefinitionJson(),
            records: this.state.records,
            recordId: this.state.recordId,
        });
    }
}

registry.category("actions").add("report_studio.editor", ReportStudioApp);
