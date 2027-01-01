// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {Many2OneField, many2OneField} from "@web/views/fields/many2one/many2one_field";
import {registry} from "@web/core/registry";

// Model of a new report: a few suggestions (the most used business models
// first, see ir.model name_search) and "Search More..." for the full list.
export class RsModelMany2One extends Many2OneField {
    /*
     * Summary: Autocomplete with a few suggestions only
     * Return: Object, the props of the autocomplete
     */
    get Many2XAutocompleteProps() {
        // Odoo shows limit + 1 suggestions
        return {...super.Many2XAutocompleteProps, searchLimit: 3};
    }
}

registry.category("fields").add("rs_model_many2one", {
    ...many2OneField,
    component: RsModelMany2One,
});
