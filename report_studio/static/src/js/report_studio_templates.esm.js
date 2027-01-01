// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {
    FIXED_TYPES,
    nextUid,
    walkRootPaths,
    withPathPrefix,
    withUids,
} from "./report_studio_blocks.esm";
import {
    LinkDialog,
    SaveBlockDialog,
    SaveTemplateDialog,
    TemplatePickDialog,
} from "./editor_dialogs.esm";
import {addColumn, removeColumn, setWidth} from "./column_widths.esm";
import {cleanBlock, cleanDefinition, errorMessage} from "./report_studio_clean.esm";
import {ConfirmationDialog} from "@web/core/confirmation_dialog/confirmation_dialog";
import {TableStyleDialog} from "./table_style_dialog.esm";
import {_t} from "@web/core/l10n/translation";

/*
 * Summary: Templates, custom blocks and the columns of tables.
 * Parameters: Base - component class to extend
 * Return: The class extended with these methods
 */
export const TemplatesMixin = (Base) =>
    class extends Base {
        // ----- templates (page level, referenced, never copied) -----

        /*
         * Summary: Templates usable in this report (reports only, none on error)
         * Return: Promise
         */
        async loadTemplates() {
            this.state.templates =
                this.state.reportKind === "report"
                    ? await this.orm
                          .call("rs.report", "get_templates_for_model", [
                              this.state.modelName,
                          ])
                          .catch(() => [])
                    : [];
        }

        /*
         * Summary: Name of a template
         * Parameters: templateId - id of the template
         * Return: String, "#id" when unknown
         */
        templateName(templateId) {
            return (
                this.state.templates?.find((t) => t.id === templateId)?.name ||
                `#${templateId}`
            );
        }

        /*
         * Summary: Template button: choose a template to insert
         * Return: Promise
         */
        async openTemplatePick() {
            await this.loadTemplates();
            this.dialog.add(TemplatePickDialog, {
                templates: this.state.templates,
                onChoose: (template) => this.insertTemplate(template),
            });
        }

        /*
         * Summary: Reference to the template, on the page: after the page level block that
         *          contains the selection, otherwise at the end
         * Parameters: template - chosen template
         * Return: Promise
         */
        async insertTemplate(template) {
            let link = "";
            if (!template.same_model) {
                let choice = template.links.length === 1 ? template.links[0] : null;
                if (!choice) {
                    choice = await new Promise((resolve) => {
                        this.dialog.add(
                            LinkDialog,
                            {
                                blockName: template.name,
                                links: template.links,
                                onChoose: resolve,
                            },
                            {onClose: () => resolve(null)}
                        );
                    });
                }
                if (!choice) return;
                link = choice.name;
            }
            const block = withUids({type: "template", template_id: template.id, link});
            const root = this.state.definition.children;
            const path = this.pathOfUid(this.state.selectedUid);
            const index = path === null ? root.length : Number(path.split(".")[0]) + 1;
            root.splice(index, 0, block);
            this.state.selectedUid = block._uid;
            this.markDirty();
        }

        /*
         * Summary: "Save as Template": the blocks of the page become a new template
         */
        openSaveTemplate() {
            this.dialog.add(SaveTemplateDialog, {
                onSave: async (name) => {
                    try {
                        await this.orm.call(
                            "rs.report",
                            "create_template_from_editor",
                            [
                                name,
                                this.state.modelName,
                                cleanDefinition(this.state.definition).children,
                            ]
                        );
                    } catch (error) {
                        this.notification.add(errorMessage(error, _t("Save failed")), {
                            type: "danger",
                        });
                        return false;
                    }
                    await this.loadTemplates();
                    this.notification.add(
                        _t("Template saved: insert it with the Template button"),
                        {
                            type: "success",
                        }
                    );
                    return true;
                },
            });
        }

        /*
         * Summary: Template page (form) in a new breadcrumb step
         * Parameters: templateId - id of the template
         */
        openTemplate(templateId) {
            const open = () =>
                this.action.doAction({
                    type: "ir.actions.act_window",
                    res_model: "rs.report",
                    res_id: templateId,
                    views: [[false, "form"]],
                    target: "current",
                });
            if (!this.state.dirty) return open();
            this.dialog.add(ConfirmationDialog, {
                title: _t("Unsaved changes"),
                body: _t(
                    "The changes of the report not saved yet will be lost. Open the template anyway?"
                ),
                confirmLabel: _t("Open the template"),
                confirm: open,
                cancel: () => {
                    // Cancel only closes the dialog
                },
            });
        }

        /*
         * Summary: Copy of a reusable block for this report: its paths get the prefix of
         *          the linking field (asked when the document has more than one)
         * Parameters: customId - id of the reusable block
         * Return: Promise of the block, or null
         */
        async customBlockCopy(customId) {
            const custom = this.state.customBlocks.find((b) => b.id === customId);
            if (!custom) return null;
            let prefix = "";
            if (!custom.same_model) {
                let link = custom.links.length === 1 ? custom.links[0] : null;
                if (!link) {
                    link = await new Promise((resolve) => {
                        this.dialog.add(
                            LinkDialog,
                            {
                                blockName: custom.name,
                                links: custom.links,
                                onChoose: resolve,
                            },
                            {onClose: () => resolve(null)}
                        );
                    });
                }
                if (!link) return null;
                prefix = `${link.name}.`;
            }
            // A section without source becomes a section on the link (its fields
            // stay relative to it); any other block gets the prefix on its paths.
            const definition = custom.definition;
            const asSource =
                prefix && definition.type === "section" && !definition.source;
            const block = withUids(
                asSource
                    ? {...definition, source: prefix.slice(0, -1)}
                    : withPathPrefix(definition, prefix)
            );
            const sources = [];
            walkRootPaths(
                block,
                (b, key) => key === "source" && sources.push(b.source)
            );
            for (const source of sources) await this.loadPath(source);
            return block;
        }

        /*
         * Summary: "Save as Block": the selected block becomes a reusable block, on the
         *          document model or on the model linked by a common many2one prefix
         */
        openSaveBlock() {
            const sel = this.selected;
            if (!sel || FIXED_TYPES.includes(sel.type)) return;
            const block = cleanBlock(sel);
            const paths = [];
            walkRootPaths(block, (b, key) => paths.push(b[key]));
            const models = [
                {
                    model: this.state.modelName,
                    prefix: "",
                    label: _t("Fields of the document (%s)", this.state.modelName),
                },
            ];
            const first = paths.length ? paths[0].split(".")[0] : "";
            const link =
                first && paths.every((p) => p === first || p.startsWith(first + "."))
                    ? this.state.fields.find(
                          (f) => f.name === first && f.type === "many2one"
                      )
                    : null;
            if (link) {
                models.push({
                    model: link.relation,
                    prefix: `${first}.`,
                    label: _t(
                        "Fields of %(field)s (%(model)s): reusable in every document linked to it",
                        {
                            field: link.string,
                            model: link.relation,
                        }
                    ),
                });
            }
            this.dialog.add(SaveBlockDialog, {
                caption: this.blockCaption(sel),
                models,
                onSave: async ({name, option}) => {
                    try {
                        await this.orm.call("rs.report", "create_block_from_editor", [
                            name,
                            option.model,
                            withPathPrefix(block, option.prefix, true),
                        ]);
                    } catch (error) {
                        this.notification.add(errorMessage(error, _t("Save failed")), {
                            type: "danger",
                        });
                        return false;
                    }
                    await this.loadCustomBlocks();
                    this.notification.add(
                        _t("Block saved: you find it in the Blocks column"),
                        {
                            type: "success",
                        }
                    );
                    return true;
                },
            });
        }

        /*
         * Summary: Source of a table changed: load the fields of its lines
         * Parameters: block - Table block
         *             value - path of the source
         * Return: Promise
         */
        async onTableSource(block, value) {
            block.source = value;
            this.markDirty();
            await this.loadPath(value, this.contextModel(block._uid));
        }

        /*
         * Summary: Popup with backgrounds, borders and row heights of the table
         */
        openTableStyle() {
            const block = this.selected;
            if (block?.type !== "table") return;
            this.dialog.add(TableStyleDialog, {
                block,
                labels: this.labels,
                onApply: ({style, columns}) => {
                    block.style = style;
                    for (const values of columns) {
                        const column = block.columns.find(
                            (c) => c._uid === values._uid
                        );
                        if (column) {
                            column.background = values.background;
                            column.border_left = values.border_left;
                            column.border_right = values.border_right;
                        }
                    }
                    this.markDirty();
                },
            });
        }

        /*
         * Summary: New column in the selected table
         */
        onAddColumn() {
            const sel = this.selected;
            if (!sel || sel.type !== "table") return;
            addColumn(sel.columns, {_uid: nextUid(), path: "", label: "", align: ""});
            this.markDirty();
        }

        /*
         * Summary: Remove a column of the selected table
         * Parameters: ev - click event
         */
        onRemoveColumn(ev) {
            const sel = this.selected;
            if (!sel || sel.type !== "table") return;
            const uid = parseInt(ev.currentTarget.dataset.uid, 10);
            const column = sel.columns.find((c) => c._uid === uid);
            if (column) removeColumn(sel.columns, column);
            this.markDirty();
        }

        /*
         * Summary: Width in %: the other free columns are recomputed in proportion
         * Parameters: uid - _uid of the column
         *             ev  - change event of the input
         */
        onColumnWidth(uid, ev) {
            const sel = this.selected;
            const column = sel?.columns?.find((c) => c._uid === uid);
            if (!column) return;
            setWidth(sel.columns, column, ev.target.value);
            // Show the actual (limited) value
            ev.target.value = column.width;
            this.markDirty();
        }

        /*
         * Summary: Move a column left (-1) or right (+1): it keeps field, label,
         *          translations, width, alignment, background and borders
         * Parameters: uid       - _uid of the column
         *             direction - -1 or +1
         */
        moveColumn(uid, direction) {
            const columns = this.selected?.columns;
            const index = columns?.findIndex((c) => c._uid === uid) ?? -1;
            const target = index + direction;
            if (index < 0 || target < 0 || target >= columns.length) return;
            [columns[index], columns[target]] = [columns[target], columns[index]];
            this.markDirty();
        }

        /*
         * Summary: Lock the width of a column
         * Parameters: uid - _uid of the column
         *             ev  - change event of the input
         */
        onColumnLock(uid, ev) {
            const column = this.selected?.columns?.find((c) => c._uid === uid);
            if (!column) return;
            column.locked = ev.target.checked;
            this.markDirty();
        }
    };
