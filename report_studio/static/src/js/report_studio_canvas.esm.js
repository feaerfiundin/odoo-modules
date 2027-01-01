// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {
    CANVAS_DELAY,
    CANVAS_STYLE,
    FIXED_TYPES,
    defaultBlock,
    ownsList,
} from "./report_studio_blocks.esm";
import {errorMessage, findNode} from "./report_studio_clean.esm";
import {_t} from "@web/core/l10n/translation";

// Main setting of each block type shown after its name: (block, editor) => text.
const CAPTION_DETAILS = {
    field: (block) => block.label || block.path,
    text: (block) => (block.content || "").split("\n")[0],
    section: (block) => block.title?.text,
    table: (block) => block.source,
    if: (block) => (block.path ? `${block.path} ${block.op} ${block.value ?? ""}` : ""),
    columns: (block) => String(block.children.length),
    grid: (block) => `${block.rows.length} × ${block.columns.length}`,
    template: (block, editor) => editor.templateName(block.template_id),
    zone: (block, editor) => editor.labels.zones[block.zone],
    shape: (block, editor) => editor.labels.shapes[block.shape],
    cell: (block) =>
        _t("row %(row)s, column %(col)s", {row: block.row + 1, col: block.col + 1}),
};

/*
 * Summary: Visual view: the canvas iframe, toolbar of the selected block, hover name and drag & drop.
 * Parameters: Base - component class to extend
 * Return: The class extended with these methods
 */
export const CanvasMixin = (Base) =>
    class extends Base {
        // ----- visual view -----

        /*
         * Summary: Redraw the page after a pause in the changes (typing does not call the
         *          server for every key)
         */
        scheduleCanvas() {
            clearTimeout(this.canvasTimer);
            this.canvasTimer = setTimeout(() => this.refreshCanvas(), CANVAS_DELAY);
        }

        /*
         * Summary: Ask the server for the HTML of the visual view on the chosen record, in
         *          the language being edited; not for free QWeb reports
         * Return: Promise
         */
        async refreshCanvas() {
            clearTimeout(this.canvasTimer);
            if (this.state.mode === "qweb" || !this.state.reportId) return;
            if (!this.state.recordId) {
                this.state.canvasError = _t(
                    "No %s record to show: create one to see the page.",
                    this.state.modelName
                );
                return;
            }
            this.state.canvasLoading = true;
            try {
                const html = await this.orm.call("rs.report", "render_canvas", [
                    [this.state.reportId],
                    this.currentDefinitionJson(),
                    this.state.recordId,
                    this.state.editLang,
                ]);
                this.state.canvasError = "";
                this.state.canvasHtml = html;
            } catch (error) {
                this.state.canvasError = errorMessage(
                    error,
                    _t("Unable to draw the page")
                );
            } finally {
                this.state.canvasLoading = false;
            }
        }

        /*
         * Summary: Set up the iframe after loading: style, selection by click, drag and
         *          drop and toolbar, then the scroll it had
         * Parameters: frame  - iframe of the visual view
         *             scroll - scroll position to restore
         */
        setupCanvas(frame, scroll) {
            const doc = frame.contentDocument;
            if (!doc) return;
            const style = doc.createElement("style");
            style.textContent = CANVAS_STYLE;
            doc.head.appendChild(style);
            doc.addEventListener("click", (ev) => {
                ev.preventDefault();
                if (ev.target.closest(".o_rs_cv_toolbar")) return;
                const el = ev.target.closest("[data-rs-path]");
                this.state.selectedUid = el ? this.uidAtPath(el.dataset.rsPath) : null;
            });
            this.setupCanvasTools(doc);
            frame.contentWindow.addEventListener("resize", () =>
                this.highlightSelection()
            );
            frame.contentWindow.scrollTo(0, scroll);
            this.highlightSelection();
        }

        /*
         * Summary: Highlight the selected block in the iframe and move the toolbar to it
         */
        highlightSelection() {
            const doc = this.canvasRef.el?.contentDocument;
            if (!doc) return;
            doc.querySelectorAll(".o_rs_cv_selected").forEach((el) =>
                el.classList.remove("o_rs_cv_selected")
            );
            const path = this.pathOfUid(this.state.selectedUid);
            const el =
                path === null ? null : doc.querySelector(`[data-rs-path="${path}"]`);
            el?.classList.add("o_rs_cv_selected");
            this.placeToolbar(doc, el);
        }

        // ----- canvas: toolbar of the selected block, hover name, drag & drop -----

        /*
         * Summary: "Field · Order no.": block name and its label or main setting
         * Parameters: block - block of the definition
         * Return: String
         */
        blockCaption(block) {
            const name = this.blockLabels?.[block.type] || block.type;
            const caption = Object.hasOwn(CAPTION_DETAILS, block.type)
                ? CAPTION_DETAILS[block.type]
                : null;
            let detail = caption ? caption(block, this) : "";
            detail = (detail || "").trim();
            if (detail.length > 40) detail = detail.slice(0, 40) + "…";
            return detail ? `${name} · ${detail}` : name;
        }

        /*
         * Summary: Toolbar, hover name and drop indicator live in the iframe document
         * Parameters: doc - iframe document
         */
        setupCanvasTools(doc) {
            const make = (tag, className, title, icon) => {
                const el = doc.createElement(tag);
                el.className = className;
                if (title) el.title = title;
                if (icon) {
                    const i = doc.createElement("i");
                    i.className = `fa ${icon}`;
                    el.appendChild(i);
                }
                return el;
            };
            const bar = make("div", "o_rs_cv_toolbar");
            bar.style.display = "none";
            const grip = make(
                "span",
                "o_rs_cv_grip",
                _t("Drag to move the block"),
                "fa-arrows"
            );
            grip.draggable = true;
            const caption = make("span", "o_rs_cv_caption");
            const up = make(
                "button",
                "o_rs_cv_up",
                _t("Move the block up"),
                "fa-arrow-up"
            );
            const down = make(
                "button",
                "o_rs_cv_down",
                _t("Move the block down"),
                "fa-arrow-down"
            );
            const parent = make(
                "button",
                "o_rs_cv_parent",
                _t("Select the container"),
                "fa-level-up"
            );
            const remove = make(
                "button",
                "o_rs_cv_delete",
                _t("Delete the block"),
                "fa-trash"
            );
            for (const button of [up, down, parent, remove]) button.type = "button";
            bar.append(grip, caption, up, down, parent, remove);
            parent.addEventListener("click", () => this.selectParent());
            up.addEventListener("click", () => this.moveSelected(-1));
            down.addEventListener("click", () => this.moveSelected(1));
            remove.addEventListener("click", () => this.onDelete());
            grip.addEventListener("dragstart", (ev) => {
                this.dragPayload = {kind: "move", uid: this.state.selectedUid};
                ev.dataTransfer.setData("text/plain", "report_studio");
                ev.dataTransfer.effectAllowed = "move";
            });
            const hover = make("div", "o_rs_cv_hover");
            hover.style.display = "none";
            const drop = make("div", "o_rs_cv_drop");
            drop.style.display = "none";
            doc.body.append(bar, hover, drop);
            this.canvasTools = {
                bar,
                caption,
                up,
                down,
                parent,
                remove,
                grip,
                hover,
                drop,
            };

            doc.addEventListener("mouseover", (ev) => {
                const el = ev.target.closest?.("[data-rs-path]");
                if (
                    !el ||
                    el.classList.contains("o_rs_cv_selected") ||
                    ev.target.closest(".o_rs_cv_toolbar")
                ) {
                    hover.style.display = "none";
                    return;
                }
                const found = findNode(
                    this.state.definition.children,
                    this.uidAtPath(el.dataset.rsPath)
                );
                if (!found) return;
                hover.textContent = this.blockCaption(found.node);
                this.placeAbove(doc, hover, el);
            });
            doc.addEventListener("mouseleave", () => (hover.style.display = "none"));
            doc.addEventListener("dragover", (ev) => this.onCanvasDragOver(ev, doc));
            doc.addEventListener("dragleave", (ev) => {
                if (!ev.relatedTarget) drop.style.display = "none";
            });
            doc.addEventListener("drop", (ev) => this.onCanvasDrop(ev));
            doc.addEventListener("dragend", () => this.endDrag());
        }

        /*
         * Summary: Absolute position just above an element (inside it when at the top of
         *          the page)
         * Parameters: doc - iframe document
         *             box - element to place
         *             el  - reference element
         */
        placeAbove(doc, box, el) {
            const rect = el.getBoundingClientRect();
            const win = doc.defaultView;
            box.style.display = "flex";
            const top = rect.top + win.scrollY - box.offsetHeight;
            box.style.top = `${Math.max(top, win.scrollY)}px`;
            box.style.left = `${Math.max(rect.left + win.scrollX, 0)}px`;
        }

        /*
         * Summary: Place the toolbar on the selected block, or hide it
         * Parameters: doc - iframe document
         *             el  - element of the selected block
         */
        placeToolbar(doc, el) {
            const tools = this.canvasTools;
            if (!tools || tools.bar.ownerDocument !== doc) return;
            const found =
                el && findNode(this.state.definition.children, this.state.selectedUid);
            if (!found) {
                tools.bar.style.display = "none";
                return;
            }
            const isColumn = FIXED_TYPES.includes(found.node.type);
            tools.caption.textContent = this.blockCaption(found.node);
            tools.grip.style.display =
                tools.up.style.display =
                tools.down.style.display =
                tools.remove.style.display =
                    isColumn ? "none" : "";
            tools.parent.disabled = !this.selectedParentUid;
            tools.up.disabled = found.index === 0;
            tools.down.disabled = found.index === found.list.length - 1;
            tools.hover.style.display = "none";
            this.placeAbove(doc, tools.bar, el);
        }

        /*
         * Summary: Where a dragged block would land: before/after a block, inside a
         *          container (Section, Column, Condition: middle of it), or at the end of
         *          the page
         * Parameters: ev - drag event
         * Return: Object {list, index, el, inside}, or null
         */
        dropTarget(ev) {
            const root = this.state.definition.children;
            const el = ev.target.closest?.("[data-rs-path]");
            if (!el) return {list: root, index: root.length, el: null, mode: "end"};
            const found = findNode(root, this.uidAtPath(el.dataset.rsPath));
            if (!found) return null;
            const node = found.node;
            // Document layout: blocks go only into its zones.
            if (node.type === "doc_content") return null;
            const rect = el.getBoundingClientRect();
            const ratio = rect.height ? (ev.clientY - rect.top) / rect.height : 0.5;
            const container =
                Array.isArray(node.children) &&
                !["columns", "grid"].includes(node.type);
            if (
                FIXED_TYPES.includes(node.type) ||
                (container && ratio > 0.25 && ratio < 0.75)
            ) {
                return {
                    list: node.children,
                    index: node.children.length,
                    el,
                    mode: "inside",
                };
            }
            const after = ratio >= 0.5;
            return {
                list: found.list,
                index: found.index + (after ? 1 : 0),
                el,
                mode: after ? "after" : "before",
            };
        }

        /*
         * Summary: Drag over the page: show the drop indicator where the block would land,
         *          unless the move is not allowed
         * Parameters: ev  - drag event
         *             doc - iframe document
         */
        onCanvasDragOver(ev, doc) {
            const payload = this.dragPayload;
            if (!payload) return;
            const target = this.dropTarget(ev);
            if (!this.dropAllowed(payload, target)) {
                this.dropInfo = null;
                this.canvasTools.drop.style.display = "none";
                return;
            }
            ev.preventDefault();
            ev.dataTransfer.dropEffect = payload.kind === "move" ? "move" : "copy";
            this.dropInfo = target;
            this.showDropIndicator(target, doc);
        }

        /*
         * Summary: Whether the dragged block can land on the target: a block cannot go
         *          inside itself, columns and cells stay in their container, a template
         *          stays on the page and a document layout takes blocks only in zones
         * Parameters: payload - dragged item: {kind: "new", type}, {kind: "custom", id}
         *                     or {kind: "move", uid}
         *             target  - drop target from dropTarget, or null
         * Return: Boolean
         */
        dropAllowed(payload, target) {
            const moving =
                payload.kind === "move" &&
                findNode(this.state.definition.children, payload.uid);
            const pageOnly =
                moving &&
                moving.node.type === "template" &&
                target?.list !== this.state.definition.children;
            const layoutRoot =
                this.state.reportKind === "layout" &&
                target?.list === this.state.definition.children;
            return !(
                !target ||
                pageOnly ||
                layoutRoot ||
                (moving &&
                    (FIXED_TYPES.includes(moving.node.type) ||
                        ownsList(moving.node, target.list)))
            );
        }

        /*
         * Summary: Drop indicator on the target: a box around a container, a line
         *          before or after a block
         * Parameters: target - drop target from dropTarget
         *             doc    - iframe document
         */
        showDropIndicator(target, doc) {
            const drop = this.canvasTools.drop;
            const win = doc.defaultView;
            const rect = target.el
                ? target.el.getBoundingClientRect()
                : doc.querySelector(".page")?.getBoundingClientRect();
            if (!rect) return;
            drop.style.display = "block";
            drop.className = `o_rs_cv_drop ${target.mode === "inside" ? "o_rs_box" : "o_rs_line"}`;
            drop.style.left = `${rect.left + win.scrollX}px`;
            drop.style.width = `${rect.width}px`;
            if (target.mode === "inside") {
                drop.style.top = `${rect.top + win.scrollY}px`;
                drop.style.height = `${rect.height}px`;
            } else {
                const y = target.mode === "before" ? rect.top : rect.bottom;
                drop.style.top = `${y + win.scrollY - 1}px`;
                drop.style.height = "";
            }
        }

        /*
         * Summary: Drop: a new block, a reusable block or the moved block goes where the
         *          indicator was
         * Parameters: ev - drop event
         * Return: Promise
         */
        async onCanvasDrop(ev) {
            ev.preventDefault();
            const payload = this.dragPayload;
            const target = this.dropInfo;
            this.endDrag();
            if (!payload || !target) return;
            let block = null;
            let index = target.index;
            if (payload.kind === "custom") {
                block = await this.customBlockCopy(payload.id);
                if (!block) return;
            } else if (payload.kind === "new") {
                block = defaultBlock(payload.type);
                if (payload.type === "text") block.content = this.labels.blocks.text;
                if (payload.type === "page_number")
                    block.label = this.labels.blocks.page_word;
            } else {
                const found = findNode(this.state.definition.children, payload.uid);
                if (!found || ownsList(found.node, target.list)) return;
                if (found.list === target.list && found.index < index) index -= 1;
                found.list.splice(found.index, 1);
                block = found.node;
            }
            target.list.splice(index, 0, block);
            this.state.selectedUid = block._uid;
            this.markDirty();
        }

        /*
         * Summary: End of a drag: clear its state and hide the indicator
         */
        endDrag() {
            this.dragPayload = null;
            this.dropInfo = null;
            if (this.canvasTools) this.canvasTools.drop.style.display = "none";
        }

        /*
         * Summary: Drag a new block (or a reusable one) from the toolbox into the page
         * Parameters: ev   - drag event
         *             item - toolbox entry
         */
        onToolDragStart(ev, item) {
            this.dragPayload =
                item.type === "custom"
                    ? {kind: "custom", id: item.customId}
                    : {kind: "new", type: item.type};
            ev.dataTransfer.setData("text/plain", "report_studio");
            ev.dataTransfer.effectAllowed = "copy";
        }

        /*
         * Summary: Position in the tree ("0.2.1") <-> _uid of the block in the editor
         * Parameters: path - position in the tree
         * Return: _uid, or null
         */
        uidAtPath(path) {
            let list = this.state.definition.children;
            let node = null;
            for (const index of path.split(".").map(Number)) {
                node = list?.[index];
                if (!node) return null;
                list = node.children;
            }
            return node._uid;
        }

        /*
         * Summary: Position in the tree of a block
         * Parameters: uid      - _uid of the block
         *             children - blocks to search
         *             prefix   - position of their parent
         * Return: String, or null
         */
        pathOfUid(uid, children = this.state.definition.children, prefix = "") {
            if (!uid) return null;
            for (let index = 0; index < children.length; index++) {
                const node = children[index];
                const path = prefix ? `${prefix}.${index}` : String(index);
                if (node._uid === uid) return path;
                if (node.children) {
                    const found = this.pathOfUid(uid, node.children, path);
                    if (found !== null) return found;
                }
            }
            return null;
        }
    };
