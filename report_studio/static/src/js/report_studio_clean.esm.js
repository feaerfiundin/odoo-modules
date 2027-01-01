// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
// Cleaning of the edited definition before saving, translations, error messages.
import {FONT_KEYS, MARGIN_SIDES, MARGIN_TYPES} from "./report_studio_blocks.esm";
import {cleanTableStyle} from "./table_style_dialog.esm";

export function cleanFont(font) {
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
export function parseLiteral(text) {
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
export function cleanTranslations(translations) {
    const out = Object.fromEntries(
        Object.entries(translations || {}).filter(
            ([, text]) => typeof text === "string" && text.trim()
        )
    );
    return Object.keys(out).length ? out : undefined;
}

// Translation key of each translatable text: content -> translations,
// label -> label_translations.
export const TRANSLATION_KEY = {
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
export function translatedLangs(blocks, found = new Set()) {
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
 * Summary: Column of a table without the _uid and the empty options
 * Parameters: column - column of the editor
 * Return: Column ready for the server
 */
function cleanColumn(column) {
    const col = {...column};
    delete col._uid;
    if (!col.align) delete col.align;
    if (!col.background) delete col.background;
    if (!col.border_left) delete col.border_left;
    if (!col.border_right) delete col.border_right;
    col.label_translations = cleanTranslations(col.label_translations);
    if (!col.label_translations) delete col.label_translations;
    return col;
}

/*
 * Summary: Label bar of a section: kept only with a text, without empty options;
 *          changes out in place
 * Parameters: out   - block being cleaned
 *             block - block of the editor
 */
function cleanSectionTitle(out, block) {
    const title = {...(block.title || {})};
    title.translations = cleanTranslations(title.translations);
    title.font = cleanFont(title.font);
    for (const key of ["translations", "font", "background", "color", "align"]) {
        if (!title[key]) delete title[key];
    }
    if (title.text?.trim()) out.title = title;
    else delete out.title;
}

/*
 * Summary: Width and height of a section, with their alignment only when they are
 *          set and not the default; changes out in place
 * Parameters: out   - block being cleaned
 *             block - block of the editor
 */
function cleanSectionSize(out, block) {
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
}

/*
 * Summary: Section options: label, source, size, position in the page and border
 *          (sides in a fixed order, with defaults); changes out in place
 * Parameters: out   - block being cleaned
 *             block - block of the editor
 */
function cleanSection(out, block) {
    cleanSectionTitle(out, block);
    if (!block.source) delete out.source;
    cleanSectionSize(out, block);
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

// Options of each block type, normalized in place: (out, block) => undefined.
const TYPE_CLEANERS = {
    table(out, block) {
        const columnBorders = (block.columns || []).some(
            (c) => c.border_left || c.border_right
        );
        out.style = cleanTableStyle(block.style, columnBorders);
        if (!out.style) delete out.style;
    },
    column(out) {
        if (!out.valign || out.valign === "top") delete out.valign;
    },
    grid(out, block) {
        out.rows = block.rows.map((row) =>
            Number(row.height) > 0 ? {height: Number(row.height)} : {}
        );
        out.border = {...block.border};
    },
    cell(out) {
        for (const key of ["rowspan", "colspan"]) {
            if ((out[key] || 1) === 1) delete out[key];
        }
        if (!out.background) delete out.background;
        if (!out.valign || out.valign === "top") delete out.valign;
        if (!out.borders) delete out.borders;
    },
    if(out, block) {
        out.value = parseLiteral(block.value);
    },
    field(out, block) {
        if (!block.label?.trim()) delete out.label;
    },
    section: cleanSection,
};

/*
 * Summary: Remove the _uid and normalize the values before sending to the server:
 *          children, table columns, translations, empty options, the options of
 *          the block type, fonts and margins. The keys keep the order they had, so
 *          the saved JSON does not change when nothing changed
 * Parameters: block - block of the editor
 * Return: Block ready for the server
 */
export function cleanBlock(block) {
    const out = {...block};
    delete out._uid;
    if (Array.isArray(block.children)) out.children = block.children.map(cleanBlock);
    if (Array.isArray(block.columns)) out.columns = block.columns.map(cleanColumn);
    for (const key of ["translations", "label_translations"]) {
        if (key in out) {
            out[key] = cleanTranslations(out[key]);
            if (!out[key]) delete out[key];
        }
    }
    for (const key of ["align", "use_document", "vpos"]) {
        if (!out[key]) delete out[key];
    }
    if (Object.hasOwn(TYPE_CLEANERS, block.type)) TYPE_CLEANERS[block.type](out, block);
    for (const key of FONT_KEYS[block.type] || []) {
        const font = cleanFont(block[key]);
        if (font) out[key] = font;
        else delete out[key];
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
export function cleanDefinition(definition) {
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
export function errorMessage(error, fallback) {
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
export function findNode(children, target) {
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
