// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
// Constants of the editor and factories of new blocks, uids, path helpers.
import {ensureWidths} from "./column_widths.esm";
import {setSize as setGridSize} from "./grid_layout.esm";

// Fields that can be the source of a Table.
export const isX2many = (field) => ["one2many", "many2many"].includes(field.type);

// Proposed font sizes (pt); empty = the layout one.
export const FONT_SIZES = [8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36];
// Font properties per block type.
export const FONT_KEYS = {
    text: ["font"],
    page_number: ["font"],
    field: ["label_font", "font"],
    table: ["head_font", "body_font"],
};

// Toolbox (left column), by group. Labels come from the server
// (rs.report.get_editor_labels): see there why.
export const BLOCK_GROUPS = [
    {
        key: "content",
        items: [
            {type: "text", icon: "fa-font"},
            {type: "field", icon: "fa-database"},
            {type: "table", icon: "fa-table"},
            {type: "grid", icon: "fa-th"},
            {type: "shape", icon: "fa-star-o"},
        ],
    },
    {
        key: "layout",
        items: [
            {type: "section", icon: "fa-square-o"},
            {type: "columns", icon: "fa-columns"},
            {type: "if", icon: "fa-code-fork"},
            {type: "separator", icon: "fa-minus"},
            {type: "spacer", icon: "fa-arrows-v"},
            {type: "page_break", icon: "fa-file-o"},
            {type: "page_number", icon: "fa-hashtag"},
        ],
    },
];
// Blocks with the 4 inner margins (mm).
export const MARGIN_TYPES = ["section", "columns", "column", "table", "grid", "cell"];
export const MARGIN_SIDES = ["top", "right", "bottom", "left"];
export const COLUMN_COUNTS = [2, 3, 4];
// Text alignment: empty = as the container (the document is left aligned).
export const ALIGN_TYPES = [
    "text",
    "field",
    "section",
    "columns",
    "column",
    "table",
    "grid",
    "cell",
];
// Blocks that only exist inside another one (no move, drag or delete).
// Blocks that cannot be moved or deleted: columns, cells and the zones and
// document content of a document layout.
export const FIXED_TYPES = ["column", "cell", "zone", "doc_content"];

export let uidCounter = 0;
export const nextUid = () => ++uidCounter;

// Empty cell of a Grid block.
export const newCell = (row, col) => ({
    _uid: nextUid(),
    type: "cell",
    row,
    col,
    rowspan: 1,
    colspan: 1,
    background: "",
    valign: "top",
    align: "",
    borders: null,
    margins: {top: 1, right: 1, bottom: 1, left: 1},
    children: [],
});
export const newGridBorder = () => ({
    preset: "all",
    style: "solid",
    width: 1,
    color: "#333333",
});
export const ALIGNMENTS = [
    ["left", "fa-align-left"],
    ["center", "fa-align-center"],
    ["right", "fa-align-right"],
    ["justify", "fa-align-justify"],
];

/*
 * Summary: Optional properties always present in the editor (panel reactivity)
 * Parameters: block - block of the definition, changed in place
 * Return: The block
 */
export function ensureEditorKeys(block) {
    if (ALIGN_TYPES.includes(block.type) && block.align === undefined) block.align = "";
    if (block.vpos === undefined && !["column", "cell"].includes(block.type))
        block.vpos = "";
    if (block.type === "column" && !block.valign) block.valign = "top";
    for (const column of block.type === "table" ? block.columns || [] : []) {
        if (column.align === undefined) column.align = "";
    }
    return block;
}
export const SEPARATOR_STYLES = ["solid", "dashed", "dotted"];
export const zeroMargins = () => ({top: 0, right: 0, bottom: 0, left: 0});
// Section label (bar on top) and borders: defaults of the editor.
export const newSectionTitle = () => ({
    text: "",
    translations: {},
    background: "#e9ecef",
    color: "",
    font: {},
    align: "",
});
export const newBorder = () => ({
    sides: [],
    style: "solid",
    width: 1,
    color: "#333333",
});
export const BORDER_STYLES = ["solid", "double", "dashed", "dotted"];
export const BORDER_WIDTHS = [1, 2, 3, 4, 5, 6];
// New column: some side margin, so the text does not touch the vertical line.
export const newColumn = () => ({
    _uid: nextUid(),
    type: "column",
    align: "",
    margins: {top: 0, right: 2, bottom: 0, left: 2},
    children: [],
});

// Style injected into the visual view (iframe): outlines, selection, placeholders.
export const CANVAS_STYLE = `
[data-rs-path] { cursor: pointer; outline: 1px dashed rgba(113, 75, 103, .25); outline-offset: 2px; }
[data-rs-path]:hover { outline: 1px dashed rgba(113, 75, 103, .8); }
.o_rs_cv_selected, .o_rs_cv_selected:hover { outline: 2px solid #714B67 !important; background: rgba(113, 75, 103, .06); }
span.o_rs_cv_block { display: inline-block; min-width: 1em; }
.o_rs_cv_empty { color: #999; font-style: italic; font-size: 12px; padding: 4px 0; }
.o_rs_cv_invalid { background: #fff3cd; color: #856404; padding: 2px 6px; font-size: 12px; }
.o_rs_cv_if_label { font-size: 11px; color: #714B67; }
.o_rs_cv_template { background: repeating-linear-gradient(135deg, rgba(1, 126, 132, .04) 0 8px, transparent 8px 16px); }
.o_rs_cv_template_label { font-size: 11px; color: #017e84; }
.o_rs_cv_template_label::before { content: "\\f023  "; font-family: FontAwesome; }
.o_rs_cv_if_false { font-size: 11px; color: #999; font-style: italic; }
td.o_rs_cv_column, td.o_rs_cv_cell { outline-offset: -2px; }
.o_rs_cv_page_break { border-top: 2px dashed #714B67; color: #714B67; font-size: 11px; text-align: center; }
.o_rs_cv_spacer { background: repeating-linear-gradient(45deg, transparent, transparent 4px, rgba(113, 75, 103, .06) 4px, rgba(113, 75, 103, .06) 8px); }
.o_rs_cv_toolbar, .o_rs_cv_hover { position: absolute; z-index: 1000; display: flex; align-items: center; gap: 2px;
    font: 11px/18px -apple-system, "Segoe UI", Roboto, sans-serif; color: #fff; white-space: nowrap;
    border-radius: 3px 3px 0 0; padding: 0 3px; }
.o_rs_cv_toolbar { background: #714B67; box-shadow: 0 1px 3px rgba(0, 0, 0, .25); }
.o_rs_cv_hover { background: rgba(113, 75, 103, .8); pointer-events: none; z-index: 999; }
.o_rs_cv_toolbar button, .o_rs_cv_grip { background: transparent; border: 0; color: #fff; padding: 0 4px;
    font-size: 12px; line-height: 18px; cursor: pointer; }
.o_rs_cv_toolbar button:hover:not(:disabled), .o_rs_cv_grip:hover { background: rgba(255, 255, 255, .2); border-radius: 2px; }
.o_rs_cv_toolbar button:disabled { opacity: .4; cursor: default; }
.o_rs_cv_grip { cursor: grab; }
.o_rs_cv_caption { padding: 0 4px; max-width: 360px; overflow: hidden; text-overflow: ellipsis; }
.o_rs_cv_drop { position: absolute; z-index: 998; pointer-events: none; }
.o_rs_slot_middle { pointer-events: none; }
.o_rs_slot_middle [data-rs-path] { pointer-events: auto; }
.o_rs_cv_repeat { font: 10px/1.6 sans-serif; color: #017e84; border-bottom: 1px dotted #017e84; margin-bottom: 1px; }
.o_rs_cv_drop.o_rs_line { height: 3px; background: #017e84; border-radius: 2px; }
.o_rs_cv_drop.o_rs_box { border: 2px dashed #017e84; background: rgba(1, 126, 132, .08); }
`;

/*
 * Summary: Field paths of a block relative to the document model: field and condition
 *          paths, table sources (table columns are relative to the source lines).
 *          Blocks inside a section with a source use its fields, unless they set
 *          use_document: only the paths relative to the document are visited
 * Parameters: block    - block to visit
 *             fn       - function (object, key) called on every root path
 *             inSource - true inside a section with a source
 */
export function walkRootPaths(block, fn, inSource = false) {
    const root = !inSource || block.use_document;
    if (root) {
        if ((block.type === "field" || block.type === "if") && block.path)
            fn(block, "path");
        if ((block.type === "table" || block.type === "section") && block.source)
            fn(block, "source");
    }
    const childrenInSource =
        block.type === "section" && block.source ? true : root ? false : inSource;
    for (const child of block.children || [])
        walkRootPaths(child, fn, childrenInSource);
}

// Section: size, position in the page and source (editor defaults).
export const sectionLayout = (block) => ({
    source: block.source || "",
    width: {mode: "full", value: null, ...(block.width || {})},
    halign: block.halign || "left",
    height: block.height || null,
    valign: block.valign || "top",
    position: block.position || "flow",
});

/*
 * Summary: Copy of a block with every root path prefixed ("name" -> "partner_id.name")
 *          or unprefixed (the opposite), for reusable blocks
 * Parameters: block  - block to copy
 *             prefix - path of the linking field, without the final dot
 *             remove - true to take the prefix away
 * Return: The copy
 */
export function withPathPrefix(block, prefix, remove = false) {
    const copy = JSON.parse(JSON.stringify(block));
    if (prefix) {
        walkRootPaths(copy, (b, key) => {
            if (remove) {
                // A section whose source is the link itself loses its source.
                b[key] =
                    b[key] === prefix.slice(0, -1) ? "" : b[key].slice(prefix.length);
            } else {
                b[key] = prefix + b[key];
            }
        });
    }
    return copy;
}

/*
 * Summary: Does the block (or one of its descendants) own this list of children?
 * Parameters: block - block to search
 *             list  - array of children
 * Return: Boolean
 */
export function ownsList(block, list) {
    if (block.children === list) return true;
    return (block.children || []).some((child) => ownsList(child, list));
}

export const CANVAS_DELAY = 400;

/*
 * Summary: New block of a type with its default values and a new _uid
 * Parameters: type - block type
 * Return: Block
 */
export function baseBlock(type) {
    const base = {_uid: nextUid(), type};
    switch (type) {
        case "section":
            return {
                ...base,
                class: "",
                margins: zeroMargins(),
                title: newSectionTitle(),
                border: newBorder(),
                ...sectionLayout({}),
                children: [],
            };
        case "columns":
            return {
                ...base,
                divider: false,
                margins: zeroMargins(),
                children: [newColumn(), newColumn()],
            };
        case "separator":
            return {...base, style: "solid", thickness: 1};
        case "spacer":
            return {...base, height: 10};
        case "page_break":
            return base;
        case "page_number":
            return {...base, label: "Page", align: "right", font: {}};
        case "shape":
            return {
                ...base,
                shape: "wave",
                height: 20,
                width: 100,
                color: "primary",
                opacity: 0.3,
                align: "left",
            };
        case "text":
            return {...base, content: "", class: "", font: {}};
        case "field":
            return {...base, path: "", label: "", label_font: {}, font: {}};
        case "table":
            return {
                ...base,
                source: "",
                head_font: {},
                body_font: {},
                margins: zeroMargins(),
                columns: [
                    {_uid: nextUid(), path: "", label: "", width: 100, locked: false},
                ],
            };
        case "if":
            return {...base, path: "", op: "==", value: "", children: []};
        case "grid": {
            const grid = {
                ...base,
                columns: [],
                rows: [],
                border: newGridBorder(),
                margins: zeroMargins(),
                children: [],
            };
            setGridSize(grid, 2, 3, newCell, () => ({_uid: nextUid()}));
            return grid;
        }
    }
    return base;
}

/*
 * Summary: New block of a type, complete with the keys the editor panels need
 * Parameters: type - block type
 * Return: Block
 */
export function defaultBlock(type) {
    return ensureEditorKeys(baseBlock(type));
}

// Keys of each block type completed for the editor, in place: (copy, block).
const TYPE_EDITOR_KEYS = {
    field(copy) {
        if (copy.label === undefined) copy.label = "";
    },
    grid(copy, block) {
        copy.rows = (block.rows || []).map((row) => ({height: row.height || null}));
        copy.border = {...newGridBorder(), preset: "none", ...(block.border || {})};
    },
    cell(copy, block) {
        copy.rowspan = block.rowspan || 1;
        copy.colspan = block.colspan || 1;
        copy.background = block.background || "";
        copy.valign = block.valign || "top";
        copy.borders = block.borders
            ? {top: false, right: false, bottom: false, left: false, ...block.borders}
            : null;
    },
    section(copy, block) {
        const title = {...newSectionTitle(), ...(block.title || {})};
        title.translations = {...(title.translations || {})};
        title.font = {...(title.font || {})};
        copy.title = title;
        copy.border = {...newBorder(), ...(block.border || {})};
        copy.border.sides = [...(copy.border.sides || [])];
        Object.assign(copy, sectionLayout(block));
    },
};

/*
 * Summary: Add _uid to blocks and columns, for the editor only, and complete the
 *          blocks saved before the font controls and the column widths existed
 * Parameters: block - saved block, changed in place
 * Return: The block
 */
export function withUids(block) {
    const copy = {...block, _uid: nextUid()};
    if (Array.isArray(block.children)) copy.children = block.children.map(withUids);
    if (Array.isArray(block.columns)) {
        copy.columns = block.columns.map((c) => ({...c, _uid: nextUid()}));
        ensureWidths(copy.columns);
    }
    for (const key of FONT_KEYS[block.type] || []) {
        copy[key] = {...(block[key] || {})};
    }
    if (MARGIN_TYPES.includes(block.type))
        copy.margins = {...zeroMargins(), ...(block.margins || {})};
    if (Object.hasOwn(TYPE_EDITOR_KEYS, block.type))
        TYPE_EDITOR_KEYS[block.type](copy, block);
    return ensureEditorKeys(copy);
}

/*
 * Summary: Only the font properties that are set; undefined when none
 * Parameters: font - font settings of a block
 * Return: Object, or undefined
 */
