// Copyright 2026 feaerfiundin
// License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import {TRANSLATION_KEY, translatedLangs} from "./report_studio_clean.esm";
import {_t} from "@web/core/l10n/translation";

/*
 * Summary: Languages of the labels, print language, alignment and the placeholders and titles shown in the properties.
 * Parameters: Base - component class to extend
 * Return: The class extended with these methods
 */
export const LanguagesMixin = (Base) =>
    class extends Base {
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
            return (this.alignments.find((a) => a[0] === value) ||
                this.alignments[0])[2];
        }

        /*
         * Summary: Label of an alignment
         * Parameters: value - alignment
         * Return: String
         */
        alignLabel(value) {
            return (this.alignments.find((a) => a[0] === value) ||
                this.alignments[0])[1];
        }

        /*
         * Summary: Title of the alignment button of a table column
         * Parameters: column - table column
         * Return: String
         */
        columnAlignTitle(column) {
            if (column.align) return this.alignLabel(column.align);
            return _t(
                "As the table (%s)",
                this.alignLabel(this.tableAlign).toLowerCase()
            );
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
    };
