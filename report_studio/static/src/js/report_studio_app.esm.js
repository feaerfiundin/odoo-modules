// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {
    Component,
    onWillStart,
    onWillUnmount,
    useEffect,
    useRef,
    useState,
} from "@odoo/owl";
import {
    LinkDialog,
    SaveBlockDialog,
    SaveDialog,
    SaveTemplateDialog,
    TemplatePickDialog,
    VersionsDialog,
} from "./editor_dialogs.esm";
import {TableStyleDialog, cleanTableStyle} from "./table_style_dialog.esm";
import {
    addColumn,
    ensureWidths,
    removeColumn,
    setWidth,
    totalWidth,
} from "./column_widths.esm";
import {setSpan as setCellSpan, setSize as setGridSize} from "./grid_layout.esm";
import {CompanyColorInput} from "./company_color.esm";
import {ConfirmationDialog} from "@web/core/confirmation_dialog/confirmation_dialog";
import {Dialog} from "@web/core/dialog/dialog";
import {Dropdown} from "@web/core/dropdown/dropdown";
import {DropdownItem} from "@web/core/dropdown/dropdown_item";
import {FieldSelector} from "./field_selector.esm";
import {_t} from "@web/core/l10n/translation";
import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";
import {user} from "@web/core/user";

// Fields that can be the source of a Table.
const isX2many = (field) => ["one2many", "many2many"].includes(field.type);

// Proposed font sizes (pt); empty = the layout one.
const FONT_SIZES = [8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36];
// Font properties per block type.
const FONT_KEYS = {
    text: ["font"],
    page_number: ["font"],
    field: ["label_font", "font"],
    table: ["head_font", "body_font"],
};

// Toolbox (left column), by group. Labels come from the server
// (rs.report.get_editor_labels): see there why.
const BLOCK_GROUPS = [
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
const MARGIN_TYPES = ["section", "columns", "column", "table", "grid", "cell"];
const MARGIN_SIDES = ["top", "right", "bottom", "left"];
const COLUMN_COUNTS = [2, 3, 4];
// Text alignment: empty = as the container (the document is left aligned).
const ALIGN_TYPES = [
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
const FIXED_TYPES = ["column", "cell", "zone", "doc_content"];

let uidCounter = 0;
const nextUid = () => ++uidCounter;

// Empty cell of a Grid block.
const newCell = (row, col) => ({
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
const newGridBorder = () => ({
    preset: "all",
    style: "solid",
    width: 1,
    color: "#333333",
});
const ALIGNMENTS = [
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
function ensureEditorKeys(block) {
    if (ALIGN_TYPES.includes(block.type) && block.align === undefined) block.align = "";
    if (block.vpos === undefined && !["column", "cell"].includes(block.type))
        block.vpos = "";
    if (block.type === "column" && !block.valign) block.valign = "top";
    for (const column of block.type === "table" ? block.columns || [] : []) {
        if (column.align === undefined) column.align = "";
    }
    return block;
}
const SEPARATOR_STYLES = ["solid", "dashed", "dotted"];
const zeroMargins = () => ({top: 0, right: 0, bottom: 0, left: 0});
// Section label (bar on top) and borders: defaults of the editor.
const newSectionTitle = () => ({
    text: "",
    translations: {},
    background: "#e9ecef",
    color: "",
    font: {},
    align: "",
});
const newBorder = () => ({sides: [], style: "solid", width: 1, color: "#333333"});
const BORDER_STYLES = ["solid", "double", "dashed", "dotted"];
const BORDER_WIDTHS = [1, 2, 3, 4, 5, 6];
// New column: some side margin, so the text does not touch the vertical line.
const newColumn = () => ({
    _uid: nextUid(),
    type: "column",
    align: "",
    margins: {top: 0, right: 2, bottom: 0, left: 2},
    children: [],
});

// Style injected into the visual view (iframe): outlines, selection, placeholders.
const CANVAS_STYLE = `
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
function walkRootPaths(block, fn, inSource = false) {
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
const sectionLayout = (block) => ({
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
function withPathPrefix(block, prefix, remove = false) {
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
function ownsList(block, list) {
    if (block.children === list) return true;
    return (block.children || []).some((child) => ownsList(child, list));
}

const CANVAS_DELAY = 400;

/*
 * Summary: New block of a type with its default values and a new _uid
 * Parameters: type - block type
 * Return: Block
 */
function baseBlock(type) {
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
function defaultBlock(type) {
    return ensureEditorKeys(baseBlock(type));
}

/*
 * Summary: Add _uid to blocks and columns, for the editor only, and complete the
 *          blocks saved before the font controls and the column widths existed
 * Parameters: block - saved block, changed in place
 * Return: The block
 */
function withUids(block) {
    const copy = {...block, _uid: nextUid()};
    if (Array.isArray(block.children)) copy.children = block.children.map(withUids);
    if (Array.isArray(block.columns)) {
        copy.columns = block.columns.map((c) => ({...c, _uid: nextUid()}));
        ensureWidths(copy.columns);
    }
    for (const key of FONT_KEYS[block.type] || []) {
        copy[key] = {...(block[key] || {})};
    }
    if (block.type === "field" && copy.label === undefined) copy.label = "";
    if (MARGIN_TYPES.includes(block.type))
        copy.margins = {...zeroMargins(), ...(block.margins || {})};
    if (block.type === "grid") {
        copy.rows = (block.rows || []).map((row) => ({height: row.height || null}));
        copy.border = {...newGridBorder(), preset: "none", ...(block.border || {})};
    }
    if (block.type === "cell") {
        copy.rowspan = block.rowspan || 1;
        copy.colspan = block.colspan || 1;
        copy.background = block.background || "";
        copy.valign = block.valign || "top";
        copy.borders = block.borders
            ? {top: false, right: false, bottom: false, left: false, ...block.borders}
            : null;
    }
    if (block.type === "section") {
        const title = {...newSectionTitle(), ...(block.title || {})};
        title.translations = {...(title.translations || {})};
        title.font = {...(title.font || {})};
        copy.title = title;
        copy.border = {...newBorder(), ...(block.border || {})};
        copy.border.sides = [...(copy.border.sides || [])];
        Object.assign(copy, sectionLayout(block));
    }
    return ensureEditorKeys(copy);
}

/*
 * Summary: Only the font properties that are set; undefined when none
 * Parameters: font - font settings of a block
 * Return: Object, or undefined
 */
function cleanFont(font) {
    const out = {};
    if (font?.size) out.size = Number(font.size);
    for (const key of ["bold", "italic", "underline"]) {
        if (font?.[key]) out[key] = true;
    }
    return Object.keys(out).length ? out : undefined;
}

/*
 * Summary: Value typed in a condition: true, false, null, a number or the text
 * Parameters: text - text typed
 * Return: Boolean, null, number or string
 */
function parseLiteral(text) {
    if (text === "" || text === null || text === undefined) return null;
    if (text === "true") return true;
    if (text === "false") return false;
    if (text === "null") return null;
    if (!isNaN(Number(text))) return Number(text);
    return String(text);
}

/*
 * Summary: Translations {language: text} without the empty ones; undefined when none
 * Parameters: translations - object {language: text}
 * Return: Object, or undefined
 */
function cleanTranslations(translations) {
    const out = Object.fromEntries(
        Object.entries(translations || {}).filter(
            ([, text]) => typeof text === "string" && text.trim()
        )
    );
    return Object.keys(out).length ? out : undefined;
}

// Translation key of each translatable text: content -> translations,
// label -> label_translations.
const TRANSLATION_KEY = {
    content: "translations",
    label: "label_translations",
    text: "translations",
};

/*
 * Summary: Languages in which the report has at least one translated text
 * Parameters: blocks - blocks to visit
 *             found  - languages found so far
 * Return: Set of language codes
 */
function translatedLangs(blocks, found = new Set()) {
    for (const block of blocks) {
        for (const tr of [
            block.translations,
            block.label_translations,
            block.title?.translations,
            ...(block.columns || []).map((c) => c.label_translations),
        ]) {
            Object.keys(cleanTranslations(tr) || {}).forEach((code) => found.add(code));
        }
        if (block.children) translatedLangs(block.children, found);
    }
    return found;
}

/*
 * Summary: Remove the _uid and normalize the values before sending to the server
 * Parameters: block - block of the editor
 * Return: Block ready for the server
 */
function cleanBlock(block) {
    const out = {...block};
    delete out._uid;
    if (Array.isArray(block.children)) out.children = block.children.map(cleanBlock);
    if (Array.isArray(block.columns)) {
        out.columns = block.columns.map((column) => {
            const col = {...column};
            delete col._uid;
            if (!col.align) delete col.align;
            if (!col.background) delete col.background;
            if (!col.border_left) delete col.border_left;
            if (!col.border_right) delete col.border_right;
            col.label_translations = cleanTranslations(col.label_translations);
            if (!col.label_translations) delete col.label_translations;
            return col;
        });
    }
    if (block.type === "table") {
        const columnBorders = (block.columns || []).some(
            (c) => c.border_left || c.border_right
        );
        out.style = cleanTableStyle(block.style, columnBorders);
        if (!out.style) delete out.style;
    }
    for (const key of ["translations", "label_translations"]) {
        if (key in out) {
            out[key] = cleanTranslations(out[key]);
            if (!out[key]) delete out[key];
        }
    }
    if (!out.align) delete out.align;
    if (!out.use_document) delete out.use_document;
    if (!out.vpos) delete out.vpos;
    if (block.type === "column" && (!out.valign || out.valign === "top"))
        delete out.valign;
    if (block.type === "grid") {
        out.rows = block.rows.map((row) =>
            Number(row.height) > 0 ? {height: Number(row.height)} : {}
        );
        out.border = {...block.border};
    }
    if (block.type === "cell") {
        for (const key of ["rowspan", "colspan"]) {
            if ((out[key] || 1) === 1) delete out[key];
        }
        if (!out.background) delete out.background;
        if (!out.valign || out.valign === "top") delete out.valign;
        if (!out.borders) delete out.borders;
    }
    if (block.type === "if") out.value = parseLiteral(block.value);
    for (const key of FONT_KEYS[block.type] || []) {
        const font = cleanFont(block[key]);
        if (font) out[key] = font;
        else delete out[key];
    }
    if (block.type === "field" && !block.label?.trim()) delete out.label;
    if (block.type === "section") {
        const title = {...(block.title || {})};
        title.translations = cleanTranslations(title.translations);
        title.font = cleanFont(title.font);
        for (const key of ["translations", "font", "background", "color", "align"]) {
            if (!title[key]) delete title[key];
        }
        if (title.text?.trim()) out.title = title;
        else delete out.title;
        if (!block.source) delete out.source;
        const width = block.width || {};
        if (width.mode && width.mode !== "full" && Number(width.value) > 0) {
            out.width = {mode: width.mode, value: Number(width.value)};
            if (block.halign && block.halign !== "left") out.halign = block.halign;
            else delete out.halign;
        } else {
            delete out.width;
            delete out.halign;
        }
        if (Number(block.height) > 0) {
            out.height = Number(block.height);
            if (block.valign && block.valign !== "top") out.valign = block.valign;
            else delete out.valign;
        } else {
            delete out.height;
            delete out.valign;
        }
        if (block.position && block.position !== "flow") out.position = block.position;
        else delete out.position;
        if (block.border?.sides?.length) {
            out.border = {
                sides: MARGIN_SIDES.filter((side) => block.border.sides.includes(side)),
                style: block.border.style || "solid",
                width: Number(block.border.width) || 1,
                color: block.border.color || "#333333",
            };
        } else {
            delete out.border;
        }
    }
    if (MARGIN_TYPES.includes(block.type)) {
        const margins = Object.fromEntries(
            MARGIN_SIDES.map((side) => [side, Number(block.margins?.[side]) || 0])
        );
        if (Object.values(margins).some((v) => v)) out.margins = margins;
        else delete out.margins;
    }
    return out;
}

/*
 * Summary: Definition ready for the server: clean blocks, layout and language options
 * Parameters: definition - definition of the editor
 * Return: Object
 */
function cleanDefinition(definition) {
    const out = {
        layout: definition.layout || "external",
        children: definition.children.map(cleanBlock),
    };
    if (definition.base_lang) out.base_lang = definition.base_lang;
    if (definition.print_lang?.enabled) {
        out.print_lang = {
            enabled: true,
            field: definition.print_lang.field || "partner_id",
        };
    }
    return out;
}

/*
 * Summary: Readable message from an Odoo RPC error (UserError, ValidationError...)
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

/*
 * Summary: Find a block by _uid in the tree
 * Parameters: children - blocks to search
 *             target   - _uid of the block
 * Return: Object {node, list, index}, or null
 */
function findNode(children, target) {
    for (let index = 0; index < children.length; index++) {
        const node = children[index];
        if (node._uid === target) return {node, list: children, index};
        if (node.children) {
            const found = findNode(node.children, target);
            if (found) return found;
        }
    }
    return null;
}

// PDF preview in a popup, with the choice of the record.
class PreviewDialog extends Component {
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

export class ReportStudioApp extends Component {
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
        this.state.editLang = this.state.definition.base_lang || this.state.mainLang;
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
            this.state.canvasError = errorMessage(error, _t("Unable to draw the page"));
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
        frame.contentWindow.addEventListener("resize", () => this.highlightSelection());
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
        const el = path === null ? null : doc.querySelector(`[data-rs-path="${path}"]`);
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
        let detail = "";
        if (block.type === "field") detail = block.label || block.path;
        else if (block.type === "text") detail = (block.content || "").split("\n")[0];
        else if (block.type === "section") detail = block.title?.text;
        else if (block.type === "table") detail = block.source;
        else if (block.type === "if" && block.path)
            detail = `${block.path} ${block.op} ${block.value ?? ""}`;
        else if (block.type === "columns") detail = String(block.children.length);
        else if (block.type === "grid")
            detail = `${block.rows.length} × ${block.columns.length}`;
        else if (block.type === "template")
            detail = this.templateName(block.template_id);
        else if (block.type === "zone") detail = this.labels.zones[block.zone];
        else if (block.type === "shape") detail = this.labels.shapes[block.shape];
        else if (block.type === "cell")
            detail = _t("row %(row)s, column %(col)s", {
                row: block.row + 1,
                col: block.col + 1,
            });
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
        const up = make("button", "o_rs_cv_up", _t("Move the block up"), "fa-arrow-up");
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
        this.canvasTools = {bar, caption, up, down, parent, remove, grip, hover, drop};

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
            Array.isArray(node.children) && !["columns", "grid"].includes(node.type);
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
        const moving =
            payload.kind === "move" &&
            findNode(this.state.definition.children, payload.uid);
        // A block cannot go inside itself; columns live only in Columns blocks;
        // a template stays on the page.
        const pageOnly =
            moving &&
            moving.node.type === "template" &&
            target?.list !== this.state.definition.children;
        const layoutRoot =
            this.state.reportKind === "layout" &&
            target?.list === this.state.definition.children;
        if (
            !target ||
            pageOnly ||
            layoutRoot ||
            (moving &&
                (FIXED_TYPES.includes(moving.node.type) ||
                    ownsList(moving.node, target.list)))
        ) {
            this.dropInfo = null;
            this.canvasTools.drop.style.display = "none";
            return;
        }
        ev.preventDefault();
        ev.dataTransfer.dropEffect = payload.kind === "move" ? "move" : "copy";
        this.dropInfo = target;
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

    // ----- blocks and properties -----

    /*
     * Summary: Selected block
     * Return: Block, or null
     */
    get selected() {
        if (!this.state.selectedUid) return null;
        const found = findNode(this.state.definition.children, this.state.selectedUid);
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
            (this.state.fieldCache[model] || []).find((f) => f.name === name) || null
        );
    }

    /*
     * Summary: Set an option of a block, or remove it when empty
     * Parameters: block - block of the definition
     *             key   - option
     *             value - new value
     */
    setBlockValue(block, key, value) {
        if (value === "" || value === null || value === undefined) delete block[key];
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
            this.notification.add(_t("The SVG image is too large (300 KB at most)"), {
                type: "danger",
            });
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
                    await this.orm.call("rs.report", "create_template_from_editor", [
                        name,
                        this.state.modelName,
                        cleanDefinition(this.state.definition).children,
                    ]);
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
        const asSource = prefix && definition.type === "section" && !definition.source;
        const block = withUids(
            asSource
                ? {...definition, source: prefix.slice(0, -1)}
                : withPathPrefix(definition, prefix)
        );
        const sources = [];
        walkRootPaths(block, (b, key) => key === "source" && sources.push(b.source));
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
                    const column = block.columns.find((c) => c._uid === values._uid);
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

    // ----- languages -----

    /*
     * Summary: Language of the base texts
     * Return: String, language code
     */
    get baseLang() {
        return this.state.definition.base_lang || this.state.mainLang;
    }

    /*
     * Summary: Whether a language other than the base one is being edited
     * Return: Boolean
     */
    get isTranslating() {
        return this.state.editLang && this.state.editLang !== this.baseLang;
    }

    /*
     * Summary: Name of a language
     * Parameters: code - language code
     * Return: String
     */
    langName(code) {
        return this.state.langs.find((l) => l.code === code)?.name || code;
    }

    /*
     * Summary: Short name of a language ("IT")
     * Parameters: code - language code
     * Return: String
     */
    langShort(code) {
        return (code || "").split("_")[0].toUpperCase();
    }

    /*
     * Summary: Language menu entries: active Odoo languages, main and translated
     *          marked
     * Return: Array of options
     */
    get langOptions() {
        const translated = translatedLangs(this.state.definition.children);
        return this.state.langs.map((l) => ({
            code: l.code,
            label:
                `${this.langShort(l.code)} - ${l.name}` +
                (l.code === this.baseLang
                    ? " " + _t("(main)")
                    : translated.has(l.code)
                      ? " ✓"
                      : ""),
        }));
    }

    /*
     * Summary: Language to edit chosen: redraw the page in it
     * Parameters: ev - change event of the input
     */
    onEditLang(ev) {
        this.state.editLang = ev.target.value;
        this.refreshCanvas();
    }

    /*
     * Summary: Translatable text (content / label) in the language being edited
     * Parameters: obj - block or column
     *             key - content or label
     * Return: String
     */
    trValue(obj, key) {
        if (!this.isTranslating) return obj[key] || "";
        return obj[TRANSLATION_KEY[key]]?.[this.state.editLang] || "";
    }

    /*
     * Summary: Placeholder of a translatable input: the base text while translating
     * Parameters: obj      - block or column
     *             key      - content or label
     *             fallback - placeholder otherwise
     * Return: String
     */
    trPlaceholder(obj, key, fallback = "") {
        return this.isTranslating ? obj[key] || fallback : fallback;
    }

    /*
     * Summary: Translatable text typed: the base text, or its translation in the
     *          language being edited
     * Parameters: obj - block or column
     *             key - content or label
     *             ev  - change event of the input
     */
    setTr(obj, key, ev) {
        if (this.isTranslating) {
            const trKey = TRANSLATION_KEY[key];
            obj[trKey] = {
                ...(obj[trKey] || {}),
                [this.state.editLang]: ev.target.value,
            };
        } else {
            obj[key] = ev.target.value;
        }
        this.markDirty();
    }

    /*
     * Summary: Contact fields (many2one to res.partner) for the customer language
     * Return: Array of fields
     */
    get partnerFields() {
        return this.state.fields.filter(
            (f) => f.type === "many2one" && f.relation === "res.partner"
        );
    }

    /*
     * Summary: Print in the customer language on or off
     * Parameters: ev - change event of the input
     */
    onPrintLang(ev) {
        this.state.definition.print_lang.enabled = ev.target.checked;
        this.markDirty();
    }

    /*
     * Summary: Contact field giving the customer language
     * Parameters: ev - change event of the input
     */
    onPrintLangField(ev) {
        this.state.definition.print_lang.field = ev.target.value;
        this.markDirty();
    }

    /*
     * Summary: Alignment of a table column
     * Parameters: uid   - _uid of the column
     *             value - alignment
     */
    setColumnAlign(uid, value) {
        const column = this.selected?.columns?.find((c) => c._uid === uid);
        if (!column) return;
        column.align = value;
        this.markDirty();
    }

    /*
     * Summary: Actual alignment inherited by a block: the one of the closest container
     *          having one, otherwise the document (left)
     * Parameters: uid - _uid of the block
     * Return: String
     */
    inheritedAlign(uid) {
        const path = this.pathOfUid(uid);
        if (!path) return "left";
        const indexes = path.split(".").map(Number);
        let list = this.state.definition.children;
        let align = "left";
        for (const index of indexes.slice(0, -1)) {
            const node = list[index];
            if (node.align) align = node.align;
            list = node.children;
        }
        return align;
    }

    /*
     * Summary: Actual alignment of the selected table (for the "as the table" columns)
     * Return: String
     */
    get tableAlign() {
        const sel = this.selected;
        return sel ? sel.align || this.inheritedAlign(sel._uid) : "left";
    }

    /*
     * Summary: Icon of an alignment
     * Parameters: value - alignment
     * Return: String
     */
    alignIcon(value) {
        return (this.alignments.find((a) => a[0] === value) || this.alignments[0])[2];
    }

    /*
     * Summary: Label of an alignment
     * Parameters: value - alignment
     * Return: String
     */
    alignLabel(value) {
        return (this.alignments.find((a) => a[0] === value) || this.alignments[0])[1];
    }

    /*
     * Summary: Title of the alignment button of a table column
     * Parameters: column - table column
     * Return: String
     */
    columnAlignTitle(column) {
        if (column.align) return this.alignLabel(column.align);
        return _t("As the table (%s)", this.alignLabel(this.tableAlign).toLowerCase());
    }

    /*
     * Summary: Notice shown while translating
     * Return: String
     */
    get translatingNotice() {
        return _t(
            "Translation in %(lang)s: texts, labels and headers are written in this language. When left empty, the text in %(base)s is printed (in grey).",
            {
                lang: this.langName(this.state.editLang),
                base: this.langName(this.baseLang),
            }
        );
    }

    /*
     * Summary: Placeholders of the translatable inputs
     * Return: String
     */
    get labelPlaceholder() {
        return _t("e.g. Delivery no.:");
    }

    /*
     * Summary: Placeholder of the section label
     * Return: String
     */
    get sectionLabelPlaceholder() {
        return _t("e.g. Customer data");
    }

    /*
     * Summary: Title of the Active switch
     * Return: String
     */
    get activeToggleTitle() {
        return _t("Off = inactive report: not printable, still listed");
    }

    /*
     * Summary: Title of the Active switch of an archived report
     * Return: String
     */
    get archivedToggleTitle() {
        return _t(
            "Archived report: restore it from the list (Actions > Unarchive) to activate it"
        );
    }

    /*
     * Summary: Placeholder of the fields that need a source first
     * Return: String
     */
    get sourceFirstPlaceholder() {
        return _t("choose the source first");
    }

    /*
     * Summary: Hint of the "Fields of the document" option
     * Parameters: block - block of the definition
     * Return: String
     */
    useDocumentHint(block) {
        const model = this.contextModel(block._uid);
        return _t("Off: the fields of the source of the section (%s).", model);
    }

    /*
     * Summary: Hint of the section source: the model the blocks inside use
     * Parameters: block - block of the definition
     * Return: String
     */
    sectionSourceHint(block) {
        const model =
            this.relationOf(block.source, this.contextModel(block._uid)) ||
            block.source;
        return _t("The blocks inside use the fields of %s.", model);
    }

    /*
     * Summary: Placeholder of the section source
     * Return: String
     */
    get sectionSourcePlaceholder() {
        return _t("none: fields of the document");
    }

    /*
     * Summary: Placeholder of the field of a table column
     * Return: String
     */
    get columnFieldPlaceholder() {
        return _t("field");
    }

    /*
     * Summary: Placeholder of the label of a table column
     * Return: String
     */
    get columnLabelPlaceholder() {
        return _t("label");
    }

    /*
     * Summary: Titles of the font control groups
     * Return: Object {key: title}
     */
    get fontTitles() {
        return {
            font: _t("Font"),
            label: _t("Label Font"),
            value: _t("Value Font"),
            head: _t("Header Font"),
            body: _t("Row Font"),
            sectionLabel: _t("Label Font"),
        };
    }

    /*
     * Summary: Toolbar buttons not available yet
     * Return: Object
     */
    get soonButtons() {
        return this.labels.soon;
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
        grid.border[key] = key === "width" ? Number(ev.target.value) : ev.target.value;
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
        const found = findNode(this.state.definition.children, this.state.selectedUid);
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
        const found = findNode(this.state.definition.children, this.state.selectedUid);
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
