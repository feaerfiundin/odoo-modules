// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
// Layout of the Grid block: cells covering every position exactly once, with
// row/column spans. Pure functions on {rows, columns, children: cells}: they
// change the given grid and do not depend on the editor, so they can be
// tested alone. makeCell(row, col) creates an empty cell.
import {addColumn, removeColumn} from "./column_widths.esm";

export const covers = (cell, row, col) =>
    row >= cell.row &&
    row < cell.row + (cell.rowspan || 1) &&
    col >= cell.col &&
    col < cell.col + (cell.colspan || 1);

/*
 * Summary: Cell covering a position of the grid
 * Parameters: grid - grid block
 *             row  - row index
 *             col  - column index
 * Return: The cell, or null
 */
export function cellAt(grid, row, col) {
    return grid.children.find((cell) => covers(cell, row, col)) || null;
}

/*
 * Summary: Cells in reading order (top to bottom, left to right)
 * Parameters: grid - grid block, changed in place
 */
export function sortCells(grid) {
    grid.children.sort((a, b) => a.row - b.row || a.col - b.col);
}

/*
 * Summary: Fill the positions not covered by any cell with empty cells
 * Parameters: grid     - grid block, changed in place
 *             makeCell - function (row, col) creating an empty cell
 */
function fill(grid, makeCell) {
    for (let row = 0; row < grid.rows.length; row++) {
        for (let col = 0; col < grid.columns.length; col++) {
            if (!cellAt(grid, row, col)) {
                grid.children.push(makeCell(row, col));
            }
        }
    }
    sortCells(grid);
}

// New size of the grid. Cells outside it are removed and their blocks move
// to the closest remaining cell; spans are clipped; new positions get empty
// cells; column widths are redistributed like the Table columns.
export function setSize(grid, rowCount, colCount, makeCell, makeColumn = () => ({})) {
    const rows = Math.max(1, Math.round(rowCount));
    const cols = Math.max(1, Math.round(colCount));
    while (grid.columns.length < cols) addColumn(grid.columns, makeColumn());
    while (grid.columns.length > cols)
        removeColumn(grid.columns, grid.columns[grid.columns.length - 1]);
    while (grid.rows.length < rows) grid.rows.push({height: null});
    grid.rows.splice(rows);
    const kept = [];
    const orphans = [];
    for (const cell of grid.children) {
        if (cell.row >= rows || cell.col >= cols) {
            orphans.push(cell);
        } else {
            cell.rowspan = Math.min(cell.rowspan || 1, rows - cell.row);
            cell.colspan = Math.min(cell.colspan || 1, cols - cell.col);
            kept.push(cell);
        }
    }
    grid.children.splice(0, grid.children.length, ...kept);
    fill(grid, makeCell);
    for (const cell of orphans) {
        const target = cellAt(
            grid,
            Math.min(cell.row, rows - 1),
            Math.min(cell.col, cols - 1)
        );
        target.children.push(...(cell.children || []));
    }
}

/*
 * Summary: Span of a cell (merge / split). The new area may only contain whole cells
 *          starting inside it: they are merged (their blocks move into the cell).
 *          Returns "" when done, otherwise the reason ("outside" | "overlap")
 * Parameters: grid     - grid block, changed in place
 *             cell     - cell to resize
 *             rowCount - new rows covered
 *             colCount - new columns covered
 *             makeCell - function (row, col) creating an empty cell
 * Return: String, "" or the reason
 */
export function setSpan(grid, cell, rowCount, colCount, makeCell) {
    const rowspan = Math.max(1, Math.round(rowCount));
    const colspan = Math.max(1, Math.round(colCount));
    if (
        cell.row + rowspan > grid.rows.length ||
        cell.col + colspan > grid.columns.length
    ) {
        return "outside";
    }
    const inside = (c) =>
        c.row >= cell.row &&
        c.col >= cell.col &&
        c.row + (c.rowspan || 1) <= cell.row + rowspan &&
        c.col + (c.colspan || 1) <= cell.col + colspan;
    const area = {row: cell.row, col: cell.col, rowspan, colspan};
    const touched = grid.children.filter(
        (c) =>
            c !== cell &&
            c.row < area.row + rowspan &&
            c.row + (c.rowspan || 1) > area.row &&
            c.col < area.col + colspan &&
            c.col + (c.colspan || 1) > area.col
    );
    if (touched.some((c) => !inside(c))) {
        return "overlap";
    }
    for (const other of touched) {
        cell.children.push(...(other.children || []));
        grid.children.splice(grid.children.indexOf(other), 1);
    }
    cell.rowspan = rowspan;
    cell.colspan = colspan;
    fill(grid, makeCell);
    return "";
}
