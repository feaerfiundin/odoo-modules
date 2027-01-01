// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {defaultBlock, newColumn} from "./report_studio_blocks.esm";
import {_t} from "@web/core/l10n/translation";
import {findNode} from "./report_studio_clean.esm";

/*
 * Summary: Selected block and its properties: paths, insertion, document layouts, shapes, font and vertical alignment.
 * Parameters: Base - component class to extend
 * Return: The class extended with these methods
 */
export const PropertiesMixin = (Base) =>
    class extends Base {
        // ----- blocks and properties -----

        /*
         * Summary: Selected block
         * Return: Block, or null
         */
        get selected() {
            if (!this.state.selectedUid) return null;
            const found = findNode(
                this.state.definition.children,
                this.state.selectedUid
            );
            return found ? found.node : null;
        }

        /*
         * Summary: _uid of the block containing the selection
         * Return: _uid, or null at the page level
         */
        get selectedParentUid() {
            const path = this.pathOfUid(this.state.selectedUid);
            if (!path || !path.includes(".")) return null;
            return this.uidAtPath(path.split(".").slice(0, -1).join("."));
        }

        /*
         * Summary: Model reached by a dotted path from the report model, from the cached
         *          fields ("" when unknown or not loaded yet)
         * Parameters: path - dotted field path
         *             base - model the path starts from
         * Return: String
         */
        relationOf(path, base = this.state.modelName) {
            let model = base;
            for (const part of (path || "").split(".").filter(Boolean)) {
                const field = (this.state.fieldCache[model] || []).find(
                    (f) => f.name === part
                );
                if (!field?.relation) return "";
                model = field.relation;
            }
            return path ? model : "";
        }

        /*
         * Summary: Load the fields of every model along a path (for the column
         *          suggestions)
         * Parameters: path - dotted field path
         *             base - model the path starts from
         * Return: Promise
         */
        async loadPath(path, base = this.state.modelName) {
            let model = base;
            for (const part of (path || "").split(".").filter(Boolean)) {
                const field = (await this.fetchFields(model).catch(() => [])).find(
                    (f) => f.name === part
                );
                if (!field?.relation) return;
                model = field.relation;
                await this.fetchFields(model).catch(() => {
                    // A model that cannot be read stops the path here
                });
            }
        }

        /*
         * Summary: Path chosen in a field selector
         * Parameters: target - object to change
         *             key    - key of the path
         *             value  - chosen path
         */
        setPath(target, key, value) {
            target[key] = value;
            this.markDirty();
        }

        /*
         * Summary: Select the block containing the selection
         */
        selectParent() {
            this.state.selectedUid = this.selectedParentUid;
        }

        /*
         * Summary: Mark the report as changed and redraw the page
         */
        markDirty() {
            this.state.dirty = true;
            this.scheduleCanvas();
        }

        /*
         * Summary: Insert a block inside the selected Section/Condition/Column, or after
         *          the selected block, or at the end of the page
         * Parameters: block - new block
         */
        insertAtSelection(block) {
            let target = this.state.definition.children;
            let index = null;
            const sel = this.selected;
            if (sel && sel.children && !["columns", "grid"].includes(sel.type)) {
                // Inside Section, Condition, Column
                target = sel.children;
            } else if (sel) {
                // After the selected block (a Columns block only accepts columns)
                const found = findNode(this.state.definition.children, sel._uid);
                target = found.list;
                index = found.index + 1;
            }
            if (
                this.state.reportKind === "layout" &&
                target === this.state.definition.children
            ) {
                // Document layout: into the zone after the document content when it
                // is selected, otherwise into the header.
                const zone = sel?.type === "doc_content" ? "after" : "header";
                target = this.state.definition.children.find(
                    (c) => c.type === "zone" && c.zone === zone
                ).children;
                index = null;
            }
            if (index === null) target.push(block);
            else target.splice(index, 0, block);
            this.state.selectedUid = block._uid;
            this.markDirty();
        }

        // ----- document layouts, shapes -----

        /*
         * Summary: Whether the edited record is a document layout
         * Return: Boolean
         */
        get isLayout() {
            return this.state.reportKind === "layout";
        }

        /*
         * Summary: Fields of the "Document Layout" group of the field selector
         * Return: Array of fields
         */
        get featuredFields() {
            return this.isLayout ? this.state.layoutFields : [];
        }

        /*
         * Summary: Type of the field of a Field block (for the image and address options)
         * Parameters: block - Field block
         * Return: Field description, or undefined
         */
        fieldInfo(block) {
            const parts = (block.path || "").split(".");
            const name = parts.pop();
            const model = parts.length
                ? this.relationOf(parts.join("."), this.contextModel(block._uid))
                : this.contextModel(block._uid);
            return (
                (this.state.fieldCache[model] || []).find((f) => f.name === name) ||
                null
            );
        }

        /*
         * Summary: Set an option of a block, or remove it when empty
         * Parameters: block - block of the definition
         *             key   - option
         *             value - new value
         */
        setBlockValue(block, key, value) {
            if (value === "" || value === null || value === undefined)
                delete block[key];
            else block[key] = value;
            this.markDirty();
        }

        /*
         * Summary: SVG image chosen for a block: up to 300 KB, stored as text
         * Parameters: block - block of the definition
         *             ev    - change event of the input
         * Return: Promise
         */
        async onSvgFile(block, ev) {
            const file = ev.target.files[0];
            ev.target.value = "";
            if (!file) return;
            if (file.size > 300000) {
                this.notification.add(
                    _t("The SVG image is too large (300 KB at most)"),
                    {
                        type: "danger",
                    }
                );
                return;
            }
            block.svg = await file.text();
            block.svg_name = file.name;
            this.markDirty();
        }

        /*
         * Summary: Toolbox entry clicked: insert a new block, or a copy of a reusable one
         * Parameters: ev - click event
         * Return: Promise
         */
        async onAddBlock(ev) {
            const {type, customId} = ev.currentTarget.dataset;
            if (type === "custom") {
                const block = await this.customBlockCopy(parseInt(customId, 10));
                if (block) this.insertAtSelection(block);
                return;
            }
            const block = defaultBlock(type);
            if (type === "text") {
                block.content = this.labels.blocks.text;
            }
            if (type === "page_number") {
                block.label = this.labels.blocks.page_word;
            }
            this.insertAtSelection(block);
        }

        // ----- font controls -----

        /*
         * Summary: Font size, null when empty
         * Parameters: font - font settings
         *             ev   - change event of the input
         */
        onFontSize(font, ev) {
            font.size = ev.target.value ? Number(ev.target.value) : null;
            this.markDirty();
        }

        /*
         * Summary: Switch a font style on or off
         * Parameters: font - font settings
         *             key  - bold, italic or underline
         */
        toggleFont(font, key) {
            font[key] = !font[key];
            this.markDirty();
        }

        /*
         * Summary: Number of columns: the blocks of removed columns move to the last one
         *          left
         * Parameters: ev - change event of the input
         */
        onColumnsCount(ev) {
            const sel = this.selected;
            if (!sel || sel.type !== "columns") return;
            const count = parseInt(ev.target.value, 10);
            while (sel.children.length < count) sel.children.push(newColumn());
            if (sel.children.length > count) {
                const removed = sel.children.splice(count);
                sel.children[count - 1].children.push(
                    ...removed.flatMap((c) => c.children)
                );
            }
            this.markDirty();
        }

        /*
         * Summary: Second click on the active button: back to "as the container"
         * Parameters: target - block or column
         *             value  - alignment
         */
        setAlign(target, value) {
            target.align = target.align === value ? "" : value;
            this.markDirty();
        }

        // ----- vertical alignment -----

        /*
         * Summary: vpos (own position of a block): second click = as the container; valign
         *          (content of a container): top by default
         * Parameters: target - block
         *             key    - vpos or valign
         *             value  - position
         */
        setVAlign(target, key, value) {
            if (key === "vpos") {
                target.vpos = target.vpos === value ? "" : value;
            } else {
                target.valign = value;
            }
            this.markDirty();
        }

        /*
         * Summary: Titles of the vertical position controls
         * Return: Object
         */
        get vTitles() {
            return {
                position: _t("Vertical position in the container"),
                content: _t("Vertical alignment of the content"),
            };
        }

        /*
         * Summary: The container a block can take a vertical position in: a grid cell or a
         *          section
         * Parameters: uid - _uid of the block
         * Return: Block, or null
         */
        vposContainer(uid) {
            const path = this.pathOfUid(uid);
            if (!path || !path.includes(".")) return null;
            const parent = findNode(
                this.state.definition.children,
                this.uidAtPath(path.split(".").slice(0, -1).join("."))
            )?.node;
            return parent && ["cell", "section"].includes(parent.type) ? parent : null;
        }

        /*
         * Summary: The position needs the height of the container: tell when it is missing
         * Parameters: uid - _uid of the block
         * Return: String, "" when nothing is missing
         */
        vposHint(uid) {
            const parent = this.vposContainer(uid);
            if (!parent) return "";
            if (parent.type === "section") {
                return parent.height
                    ? ""
                    : _t("It takes effect when the section has a height.");
            }
            const grid = this.gridOf(parent);
            const rows = grid
                ? grid.rows.slice(parent.row, parent.row + (parent.rowspan || 1))
                : [];
            return rows.length && rows.every((row) => Number(row.height) > 0)
                ? ""
                : _t(
                      "It takes effect when the rows of the cell have a height (grid properties)."
                  );
        }
    };
