// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {cleanDefinition} from "./report_studio_clean.esm";
import {withUids} from "./report_studio_blocks.esm";

/*
 * Summary: Opening a report in the editor: fields of the models, sourced sections, custom blocks, records and the definition being edited.
 * Parameters: Base - component class to extend
 * Return: The class extended with these methods
 */
export const EditorMixin = (Base) =>
    class extends Base {
        // ----- editor -----

        /*
         * Summary: Open a report in the editor
         * Parameters: reportId - id of the rs.report
         * Return: Promise
         */
        async openEditor(reportId) {
            await this.selectReport(reportId);
            this.state.view = "edit";
        }

        /*
         * Summary: Fields of a model, read once and cached
         * Parameters: model - technical name of the model
         * Return: Promise of the field list
         */
        async fetchFields(model) {
            if (!this.state.fieldCache[model]) {
                this.state.fieldCache[model] = await this.orm.call(
                    "rs.report",
                    "get_model_fields",
                    [model]
                );
            }
            return this.state.fieldCache[model];
        }

        /*
         * Summary: Load the fields of the models reached by table and section sources,
         *          following the context of each block (sections with a source)
         * Parameters: blocks - blocks to visit
         *             model  - model of their paths
         * Return: Promise
         */
        async loadTableFields(blocks, model = this.state.modelName) {
            for (const block of blocks) {
                const base = block.use_document ? this.state.modelName : model;
                if (block.type === "table" || block.type === "section") {
                    await this.loadPath(block.source, base);
                }
                if (block.children) {
                    const inner =
                        block.type === "section" && block.source
                            ? this.relationOf(block.source, base)
                            : base;
                    await this.loadTableFields(block.children, inner || base);
                }
            }
        }

        /*
         * Summary: Model the paths of a block are relative to: the document model, or the
         *          model of the closest section with a source ("use_document" resets it)
         * Parameters: uid - _uid of the block
         * Return: String, technical name of the model
         */
        contextModel(uid) {
            const path = this.pathOfUid(uid);
            let model = this.state.modelName;
            if (path === null) return model;
            let list = this.state.definition.children;
            const indexes = path.split(".").map(Number);
            for (let i = 0; i < indexes.length; i++) {
                const node = list[indexes[i]];
                if (node.use_document) model = this.state.modelName;
                if (i === indexes.length - 1) break;
                if (node.type === "section" && node.source) {
                    model = this.relationOf(node.source, model) || model;
                }
                list = node.children;
            }
            return model;
        }

        /*
         * Summary: Is the block inside a section with a source (so it can opt out)?
         * Parameters: uid - _uid of the block
         * Return: Boolean
         */
        inSourcedSection(uid) {
            const path = this.pathOfUid(uid);
            if (!path) return false;
            let list = this.state.definition.children;
            let sourced = false;
            const indexes = path.split(".").map(Number);
            for (let i = 0; i < indexes.length - 1; i++) {
                const node = list[indexes[i]];
                if (node.use_document) sourced = false;
                if (node.type === "section" && node.source) sourced = true;
                list = node.children;
            }
            return sourced;
        }

        /*
         * Summary: Whether a field is a many2one (filter of the source selectors)
         * Parameters: field - field description
         * Return: Boolean
         */
        isMany2one(field) {
            return field.type === "many2one";
        }

        /*
         * Summary: Source of a section changed: load the fields of the new model, and
         *          those of the blocks inside
         * Parameters: block - block of the definition
         *             value - path of the source
         * Return: Promise
         */
        async onSectionSource(block, value) {
            block.source = value;
            this.markDirty();
            await this.loadPath(value, this.contextModel(block._uid));
            // Reload the fields used by the blocks inside, on the new model.
            await this.loadTableFields(this.state.definition.children);
        }

        /*
         * Summary: Fields of the document instead of those of the section source
         * Parameters: block - block of the definition
         *             ev    - change event of the input
         */
        onUseDocument(block, ev) {
            block.use_document = ev.target.checked;
            this.markDirty();
        }

        /*
         * Summary: Section width: mode (full, percent, mm) and value, with a default when
         *          a width mode has none
         * Parameters: block - block of the definition
         *             key   - "mode" or "value"
         *             ev    - change event of the input
         */
        onSectionWidth(block, key, ev) {
            block.width[key] =
                key === "value" ? Number(ev.target.value) || null : ev.target.value;
            if (key === "mode" && block.width.mode !== "full" && !block.width.value) {
                block.width.value = block.width.mode === "percent" ? 50 : 80;
            }
            this.markDirty();
        }

        /*
         * Summary: Positive section size up to 400, null when empty
         * Parameters: block - block of the definition
         *             key   - key of the size
         *             ev    - change event of the input
         */
        onSectionNumber(block, key, ev) {
            const value = Number(ev.target.value);
            block[key] = value > 0 ? Math.min(value, 400) : null;
            ev.target.value = block[key] || "";
            this.markDirty();
        }

        /*
         * Summary: Reusable blocks usable in this report (none on error)
         * Return: Promise
         */
        async loadCustomBlocks() {
            this.state.customBlocks = await this.orm
                .call("rs.report", "get_blocks_for_model", [
                    this.state.modelName,
                    this.state.reportId || false,
                ])
                .catch(() => []);
        }

        /*
         * Summary: Up to 50 records of the report model, for the visual view and the
         *          preview (none without the read access)
         * Return: Promise
         */
        async loadRecords() {
            try {
                this.state.records = await this.orm.searchRead(
                    this.state.modelName,
                    [],
                    ["display_name"],
                    {limit: 50}
                );
            } catch {
                this.state.records = [];
            }
            if (!this.state.records.find((r) => r.id === this.state.recordId)) {
                this.state.recordId = this.state.records.length
                    ? this.state.records[0].id
                    : false;
            }
        }

        /*
         * Summary: Load a report in the editor: settings, fields, the draft or the active
         *          version, reusable blocks, templates, records, then the visual view
         * Parameters: reportId - id of the rs.report
         * Return: Promise
         */
        async selectReport(reportId) {
            const [report] = await this.orm.read(
                "rs.report",
                [reportId],
                [
                    "name",
                    "model_name",
                    "current_version_id",
                    "report_mode",
                    "active",
                    "enabled",
                    "report_kind",
                ],
                {context: {active_test: false}}
            );
            this.state.reportId = reportId;
            this.state.reportName = report.name;
            this.state.modelName = report.model_name;
            this.state.mode = report.report_mode;
            this.state.reportKind = report.report_kind;
            this.state.archived = !report.active;
            this.state.canWrite = this.userCanWrite && report.active;
            this.state.enabled = report.enabled;
            this.state.fields = await this.fetchFields(report.model_name);
            this.state.layoutFields =
                report.report_kind === "layout"
                    ? await this.orm.call("rs.report", "get_layout_fields", [])
                    : [];
            const [extra] = await this.orm.read(
                "rs.report",
                [reportId],
                ["draft_definition", "draft_comment"],
                {
                    context: {active_test: false},
                }
            );
            const [version] = await this.orm.read(
                "rs.report.version",
                [report.current_version_id[0]],
                ["definition"]
            );
            // A draft (work saved without a new version) wins over the active version.
            this.state.hasDraft = Boolean(extra.draft_definition);
            this.state.draftComment = extra.draft_comment || "";
            const parsed = JSON.parse(extra.draft_definition || version.definition);
            await this.loadCustomBlocks();
            await this.loadTemplates();
            if (parsed.mode === "qweb") {
                this.state.mode = "qweb";
                this.state.qwebText = parsed.arch || "";
                this.state.definition = {children: []};
            } else {
                this.state.definition = {
                    layout: parsed.layout,
                    // Reports without base language (created before): the main Odoo one.
                    base_lang: parsed.base_lang || this.state.mainLang,
                    print_lang: {
                        enabled: false,
                        field: "partner_id",
                        ...(parsed.print_lang || {}),
                    },
                    children: (parsed.children || []).map(withUids),
                };
                await this.loadTableFields(this.state.definition.children);
            }
            this.state.selectedUid = null;
            this.state.editLang =
                this.state.definition.base_lang || this.state.mainLang;
            this.state.dirty = false;
            await this.loadRecords();
            this.refreshCanvas();
        }

        /*
         * Summary: Back to the list (button of the editor)
         * Return: Promise
         */
        backToList() {
            return this.showList();
        }

        /*
         * Summary: Definition being edited, as sent to the server
         * Return: JSON string
         */
        currentDefinitionJson() {
            if (this.state.mode === "qweb") {
                return JSON.stringify({mode: "qweb", arch: this.state.qwebText});
            }
            return JSON.stringify(cleanDefinition(this.state.definition));
        }
    };
