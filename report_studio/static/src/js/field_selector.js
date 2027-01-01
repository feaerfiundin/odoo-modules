/** @odoo-module **/
// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {Component, useState, onWillStart} from "@odoo/owl";
import {AutoComplete} from "@web/core/autocomplete/autocomplete";
import {Dialog} from "@web/core/dialog/dialog";
import {useService} from "@web/core/utils/hooks";
import {_t} from "@web/core/l10n/translation";

// Number of suggestions before "Search More...", as in Odoo many2one fields.
const SUGGESTIONS = 4;

/*
 * Summary: Fields matching a search term: name or label, those starting with it first
 * Parameters: fields - fields of a model
 *             term   - text typed
 * Return: Array of fields
 */
function matchFields(fields, term) {
    const needle = (term || "").toLowerCase();
    const scored = [];
    for (const field of fields) {
        const name = field.name.toLowerCase();
        const label = (field.string || "").toLowerCase();
        if (!needle) {
            scored.push([2, field]);
        } else if (name.startsWith(needle) || label.startsWith(needle)) {
            scored.push([0, field]);
        } else if (name.includes(needle) || label.includes(needle)) {
            scored.push([1, field]);
        }
    }
    scored.sort((a, b) => a[0] - b[0] || a[1].string.localeCompare(b[1].string));
    return scored.map(([, field]) => field);
}

/*
 * Summary: Model and prefix of a dotted path: "partner_id.na" -> res.partner,
 *          "partner_id.", "na"
 * Parameters: rootModel  - technical name of the report model
 *             text       - path typed
 *             loadFields - function loading the fields of a model
 * Return: Promise of {model, prefix, term}, null for an invalid path
 */
async function resolvePath(rootModel, text, loadFields) {
    const parts = (text || "").split(".");
    const term = parts.pop();
    let model = rootModel;
    for (const part of parts) {
        const field = (await loadFields(model)).find((f) => f.name === part);
        if (!field || !field.relation) {
            return null;
        }
        model = field.relation;
    }
    return {model, prefix: parts.length ? parts.join(".") + "." : "", term};
}

// Search dialog of "Search More...": list of fields with a search bar, the
// relational ones can be opened to choose one of their fields. Read only:
// fields are never created or changed here.
export class FieldSearchDialog extends Component {
    static template = "report_studio.FieldSearchDialog";
    static components = {Dialog};
    static props = {
        close: Function,
        model: String,
        loadFields: Function,
        onSelect: Function,
        filter: {type: Function, optional: true},
        prefix: {type: String, optional: true},
        search: {type: String, optional: true},
    };

    /*
     * Summary: State of the search dialog; opens the levels of the initial prefix,
     *          then the fields of the last one
     */
    setup() {
        this.state = useState({
            // Path walked so far: [{model, label, prefix}]
            stack: [{model: this.props.model, label: this.props.model, prefix: ""}],
            search: this.props.search || "",
            fields: [],
        });
        onWillStart(async () => {
            if (this.props.prefix) {
                await this.walkPrefix(this.props.prefix);
            }
            await this.loadLevel();
        });
    }

    /*
     * Summary: Level being browsed: the last one of the path
     * Return: Object {model, label, prefix}
     */
    get level() {
        return this.state.stack[this.state.stack.length - 1];
    }

    /*
     * Summary: Open the levels of an initial prefix ("partner_id.")
     * Parameters: prefix - dotted prefix
     * Return: Promise
     */
    async walkPrefix(prefix) {
        let model = this.props.model;
        let path = "";
        for (const part of prefix.split(".").filter(Boolean)) {
            const field = (await this.props.loadFields(model)).find(
                (f) => f.name === part
            );
            if (!field?.relation) {
                return;
            }
            path += part + ".";
            model = field.relation;
            this.state.stack.push({model, label: field.string, prefix: path});
        }
    }

    /*
     * Summary: Load the fields of the current level
     * Return: Promise
     */
    async loadLevel() {
        this.state.fields = await this.props.loadFields(this.level.model);
    }

    /*
     * Summary: Fields of the level matching the search
     * Return: Array of fields
     */
    get rows() {
        return matchFields(this.state.fields, this.state.search);
    }

    /*
     * Summary: Whether a field can be chosen (filter of the caller)
     * Parameters: field - field description
     * Return: Boolean
     */
    selectable(field) {
        return !this.props.filter || this.props.filter(field);
    }

    /*
     * Summary: Go down to the fields of a relational field
     * Parameters: field - relational field
     * Return: Promise
     */
    async openRelation(field) {
        this.state.stack.push({
            model: field.relation,
            label: field.string,
            prefix: this.level.prefix + field.name + ".",
        });
        this.state.search = "";
        await this.loadLevel();
    }

    /*
     * Summary: Go back to a level of the path
     * Parameters: index - position of the level
     * Return: Promise
     */
    async goTo(index) {
        this.state.stack.splice(index + 1);
        this.state.search = "";
        await this.loadLevel();
    }

    /*
     * Summary: Choose a field: its full path goes to the caller and the dialog closes
     * Parameters: field - field description
     */
    choose(field) {
        if (!this.selectable(field)) {
            return;
        }
        this.props.onSelect(this.level.prefix + field.name);
        this.props.close();
    }
}

// Field path input in Odoo style: a few suggestions while typing, then
// "Search More..." opening the search dialog. Dotted paths are allowed
// (partner_id.name); typed text is kept as it is when leaving the input.
export class FieldSelector extends Component {
    static template = "report_studio.FieldSelector";
    static components = {AutoComplete};
    static props = {
        value: {type: String, optional: true},
        model: {type: String, optional: true},
        loadFields: Function,
        onChange: Function,
        filter: {type: Function, optional: true},
        placeholder: {type: String, optional: true},
        class: {type: String, optional: true},
        // Fields shown first in a group of their own (e.g. Document Layout).
        featured: {type: Array, optional: true},
        featuredLabel: {type: String, optional: true},
    };

    /*
     * Summary: Dialog service
     */
    setup() {
        this.dialog = useService("dialog");
    }

    /*
     * Summary: Sources of the autocomplete: the fields of the path typed
     * Return: Array
     */
    get sources() {
        return [{options: (request) => this.loadOptions(request)}];
    }

    /*
     * Summary: Suggestions for the path typed: the fields of its level (the featured
     *          ones first when at the top level) and Search More...
     * Parameters: request - text typed
     * Return: Promise of an array of options
     */
    async loadOptions(request) {
        if (!this.props.model) {
            return [];
        }
        const ctx = await resolvePath(this.props.model, request, this.props.loadFields);
        if (!ctx) {
            return [];
        }
        let fields = matchFields(await this.props.loadFields(ctx.model), ctx.term);
        if (this.props.filter) {
            fields = fields.filter(this.props.filter);
        }
        const options = fields.slice(0, SUGGESTIONS).map((field) => ({
            label: `${field.string} (${field.name})`,
            path: ctx.prefix + field.name,
        }));
        if (this.props.featured?.length && !ctx.prefix) {
            let featured = matchFields(this.props.featured, ctx.term);
            if (this.props.filter) {
                featured = featured.filter(this.props.filter);
            }
            if (featured.length) {
                options.unshift(
                    {
                        label: this.props.featuredLabel || "",
                        header: true,
                        classList: "o_rs_fs_group",
                    },
                    ...featured.map((field) => ({
                        label: `${field.string} (${field.name})`,
                        path: field.name,
                        classList: "o_rs_fs_featured",
                    })),
                    {
                        label: _t("Other fields"),
                        header: true,
                        classList: "o_rs_fs_group",
                    }
                );
            }
        }
        if (fields.length > SUGGESTIONS || !fields.length) {
            options.push({
                label: _t("Search More..."),
                classList: "o_m2o_dropdown_option o_m2o_dropdown_option_search_more",
                searchMore: true,
                ctx,
            });
        }
        return options;
    }

    /*
     * Summary: Option chosen: a path, or the search dialog for Search More...
     * Parameters: option - chosen option
     */
    onSelect(option) {
        if (option.header) {
            return;
        }
        if (option.searchMore) {
            this.dialog.add(FieldSearchDialog, {
                model: this.props.model,
                loadFields: this.props.loadFields,
                filter: this.props.filter,
                prefix: option.ctx.prefix,
                search: option.ctx.term,
                onSelect: (path) => this.props.onChange(path),
            });
            return;
        }
        this.props.onChange(option.path);
    }

    /*
     * Summary: Text typed and confirmed: the path as it is
     * Parameters: event - {inputValue}
     */
    onChange({inputValue}) {
        this.props.onChange((inputValue || "").trim());
    }
}
