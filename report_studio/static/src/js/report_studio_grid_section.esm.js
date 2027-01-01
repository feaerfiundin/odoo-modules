// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {FIXED_TYPES, newCell, nextUid} from "./report_studio_blocks.esm";
import {setSpan as setCellSpan, setSize as setGridSize} from "./grid_layout.esm";
import {_t} from "@web/core/l10n/translation";
import {findNode} from "./report_studio_clean.esm";

/*
 * Summary: Grids (size, spans, borders) and sections (label, borders, CSS classes, margins), moving and deleting blocks.
 * Parameters: Base - component class to extend
 * Return: The class extended with these methods
 */
export const GridSectionMixin = (Base) =>
    class extends Base {
        // ----- grid -----

        /*
         * Summary: The Grid block containing a cell
         * Parameters: cell - grid cell
         * Return: Block, or null
         */
        gridOf(cell) {
            const found = findNode(this.state.definition.children, cell._uid);
            if (!found) return null;
            const path = this.pathOfUid(cell._uid);
            const parentUid = this.uidAtPath(path.split(".").slice(0, -1).join("."));
            return findNode(this.state.definition.children, parentUid)?.node || null;
        }

        /*
         * Summary: Rows (1-50) or columns (1-12) of a grid
         * Parameters: grid - Grid block
         *             key  - rows or cols
         *             ev   - change event of the input
         */
        onGridSize(grid, key, ev) {
            const value = Math.min(
                Math.max(parseInt(ev.target.value, 10) || 1, 1),
                key === "rows" ? 50 : 12
            );
            ev.target.value = value;
            const rows = key === "rows" ? value : grid.rows.length;
            const cols = key === "cols" ? value : grid.columns.length;
            setGridSize(grid, rows, cols, newCell, () => ({_uid: nextUid()}));
            this.markDirty();
        }

        /*
         * Summary: Height of a grid row, null when empty, up to 100
         * Parameters: grid  - Grid block
         *             index - row index
         *             ev    - change event of the input
         */
        onGridRowHeight(grid, index, ev) {
            const value = Number(ev.target.value);
            grid.rows[index].height = value > 0 ? Math.min(value, 100) : null;
            ev.target.value = grid.rows[index].height || "";
            this.markDirty();
        }

        /*
         * Summary: Merge or split a cell; the reason is notified when not possible
         * Parameters: cell - grid cell
         *             key  - rowspan or colspan
         *             ev   - change event of the input
         */
        onCellSpan(cell, key, ev) {
            const grid = this.gridOf(cell);
            if (!grid) return;
            const value = parseInt(ev.target.value, 10) || 1;
            const rowspan = key === "rowspan" ? value : cell.rowspan;
            const colspan = key === "colspan" ? value : cell.colspan;
            const error = setCellSpan(grid, cell, rowspan, colspan, newCell);
            if (error) {
                ev.target.value = cell[key];
                this.notification.add(
                    error === "outside"
                        ? _t("The cell would go outside the grid.")
                        : _t("The cell would cut a merged cell: split that one first."),
                    {type: "warning"}
                );
                return;
            }
            this.markDirty();
        }

        /*
         * Summary: Own borders of a cell: on = its 4 sides instead of the grid scheme
         * Parameters: cell - grid cell
         *             ev   - change event of the input
         */
        onCellOwnBorders(cell, ev) {
            cell.borders = ev.target.checked
                ? {top: false, right: false, bottom: false, left: false}
                : null;
            this.markDirty();
        }

        /*
         * Summary: Switch a side of the own borders of a cell
         * Parameters: cell - grid cell
         *             side - top, right, bottom or left
         */
        toggleCellBorder(cell, side) {
            cell.borders[side] = !cell.borders[side];
            this.markDirty();
        }

        /*
         * Summary: Border of a grid: width, style or color
         * Parameters: grid - Grid block
         *             key  - option
         *             ev   - change event of the input
         */
        onGridBorder(grid, key, ev) {
            grid.border[key] =
                key === "width" ? Number(ev.target.value) : ev.target.value;
            this.markDirty();
        }

        /*
         * Summary: Border scheme of a grid
         * Parameters: grid   - Grid block
         *             preset - scheme
         */
        setGridPreset(grid, preset) {
            grid.border.preset = preset;
            this.markDirty();
        }

        /*
         * Summary: Border schemes of a grid with their labels
         * Return: Array of [key, label]
         */
        get gridPresets() {
            return ["all", "none", "outer", "horizontal", "vertical", "header"].map(
                (key) => [key, this.labels.border_presets[key]]
            );
        }

        // ----- section: label, borders, CSS classes -----

        /*
         * Summary: Color of the label (background / text); "" = none
         * Parameters: target - label settings
         *             key    - background or color
         *             value  - color
         */
        setColor(target, key, value) {
            target[key] = value || "";
            this.markDirty();
        }

        /*
         * Summary: Color of a section title typed
         * Parameters: title - title settings
         *             key   - background or color
         *             ev    - change event of the input
         */
        onTitleColor(title, key, ev) {
            title[key] = ev.target.value;
            this.markDirty();
        }

        /*
         * Summary: Remove a color of a section title
         * Parameters: title - title settings
         *             key   - background or color
         */
        clearTitleColor(title, key) {
            title[key] = "";
            this.markDirty();
        }

        /*
         * Summary: Borders like in a spreadsheet: all, none, or side by side
         * Parameters: border - border settings
         *             sides  - sides to draw
         */
        setBorderSides(border, sides) {
            border.sides = [...sides];
            this.markDirty();
        }

        /*
         * Summary: Switch a side of a border
         * Parameters: border - border settings
         *             side   - top, right, bottom or left
         */
        toggleBorderSide(border, side) {
            border.sides = border.sides.includes(side)
                ? border.sides.filter((s) => s !== side)
                : [...border.sides, side];
            this.markDirty();
        }

        /*
         * Summary: Border option: width, style or color
         * Parameters: border - border settings
         *             key    - option
         *             ev     - change event of the input
         */
        onBorder(border, key, ev) {
            border[key] = key === "width" ? Number(ev.target.value) : ev.target.value;
            this.markDirty();
        }

        /*
         * Summary: Classes written in the CSS Class field, as a list
         * Parameters: block - block of the definition
         * Return: Array of strings
         */
        sectionClasses(block) {
            return (block.class || "").split(/\s+/).filter(Boolean);
        }

        /*
         * Summary: Label of a CSS preset
         * Parameters: cls - CSS class
         * Return: String, the class when not a preset
         */
        cssPresetLabel(cls) {
            return this.cssPresets.find((p) => p[0] === cls)?.[1] || cls;
        }

        /*
         * Summary: Presets not used yet, for the "Add" menu
         * Parameters: block - block of the definition
         * Return: Array of [class, label]
         */
        availableCssPresets(block) {
            const used = this.sectionClasses(block);
            return this.cssPresets.filter((p) => !used.includes(p[0]));
        }

        /*
         * Summary: Add a CSS preset to a section
         * Parameters: block - block of the definition
         *             ev    - change event of the input
         */
        addCssClass(block, ev) {
            const cls = ev.target.value;
            ev.target.value = "";
            if (!cls) return;
            block.class = [...this.sectionClasses(block), cls].join(" ");
            this.markDirty();
        }

        /*
         * Summary: Remove a CSS class from a section
         * Parameters: block - block of the definition
         *             cls   - CSS class
         */
        removeCssClass(block, cls) {
            block.class = this.sectionClasses(block)
                .filter((c) => c !== cls)
                .join(" ");
            this.markDirty();
        }

        /*
         * Summary: Margin of a side, 0-100
         * Parameters: margins - margin settings
         *             side    - top, right, bottom or left
         *             ev      - change event of the input
         */
        onMargin(margins, side, ev) {
            const value = Math.min(Math.max(Number(ev.target.value) || 0, 0), 100);
            margins[side] = value;
            ev.target.value = value;
            this.markDirty();
        }

        /*
         * Summary: Move the selected block up (-1) or down (+1) among its siblings
         * Parameters: direction - -1 or +1
         */
        moveSelected(direction) {
            if (FIXED_TYPES.includes(this.selected?.type)) return;
            const found = findNode(
                this.state.definition.children,
                this.state.selectedUid
            );
            if (!found) return;
            const target = found.index + direction;
            if (target < 0 || target >= found.list.length) return;
            [found.list[found.index], found.list[target]] = [
                found.list[target],
                found.list[found.index],
            ];
            this.markDirty();
        }

        /*
         * Summary: Delete the selected block (not the fixed ones)
         */
        onDelete() {
            if (FIXED_TYPES.includes(this.selected?.type)) return;
            const found = findNode(
                this.state.definition.children,
                this.state.selectedUid
            );
            if (!found) return;
            found.list.splice(found.index, 1);
            this.state.selectedUid = null;
            this.markDirty();
        }

        /*
         * Summary: Another record chosen: redraw the page on it
         * Parameters: ev - change event of the input
         */
        onRecordChange(ev) {
            this.state.recordId = parseInt(ev.target.value, 10);
            this.refreshCanvas();
        }
    };
