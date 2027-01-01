# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Entry points: compile a definition, a fragment, a document layout or all the
templates of a report."""

import json
import re
from xml.sax.saxutils import escape

from .blocks import (
    _render_annotated,
    _render_block,
    _render_children,
)
from .common import (
    LANG_RE,
    LAYOUT_MODEL,
    LAYOUT_ZONES,
    LAYOUTS,
    REPORT_KEY_RE,
    CompileError,
    _,
    _check_path,
    _Context,
    _identity,
)
from .sections import (
    _company_colors,
)


def _compile_qweb(definition, report_key):
    """
    Summary: Free QWeb mode: the template is used as it is, with its name changed. The
             template must already contain its own layout (e.g. web.external_layout),
             like the native documents copied into Report Studio
    Parameters: definition - dict with mode "qweb" and arch
                report_key - key of the template
    Return: String, the template
    """
    arch = definition.get("arch")
    if not isinstance(arch, str) or not arch.strip():
        raise CompileError(_("The QWeb template is empty"))
    arch, count = re.subn(r't-name="[^"]*"', f't-name="{report_key}"', arch, count=1)
    if count == 0:
        arch = f'<t t-name="{report_key}">{arch}</t>'
    return arch


def _print_lang(definition, model, ctx):
    """
    Summary: Contact field the print language is read from, or None; raise
             CompileError for a field that is not a contact
    Parameters: definition - definition dict
                model      - technical name of the report model
                ctx        - compile context (_Context)
    Return: String, field path, or None when not printing in the customer language
    """
    options = definition.get("print_lang")
    if options is None:
        return None
    if not isinstance(options, dict) or not isinstance(
        options.get("enabled", False), bool
    ):
        raise CompileError(_("Invalid 'print in the customer language' option"))
    if not options.get("enabled"):
        return None
    path = options.get("field") or "partner_id"
    ftype, comodel = _check_path(path, model, ctx)
    if ftype is not None and (ftype != "many2one" or comodel != "res.partner"):
        raise CompileError(
            _("The field %r is not a contact (many2one to res.partner)"), path
        )
    return path


def _parse(definition, report_key):
    """
    Summary: Definition as a dict, checking the report key, the JSON and the main
             language; raise CompileError otherwise
    Parameters: definition - dict or JSON string
                report_key - key of the main template
    Return: Dict
    """
    if not isinstance(report_key, str) or not REPORT_KEY_RE.match(report_key):
        raise CompileError(_("Invalid report key: %r"), report_key)
    if isinstance(definition, str):
        try:
            definition = json.loads(definition)
        except ValueError as exc:
            raise CompileError(_("Invalid JSON: %s"), str(exc)) from exc
    if not isinstance(definition, dict):
        raise CompileError(_("The definition must be a JSON object"))
    base_lang = definition.get("base_lang")
    if base_lang is not None and not (
        isinstance(base_lang, str) and LANG_RE.match(base_lang)
    ):
        raise CompileError(_("Invalid main language: %r"), base_lang)
    return definition


def compile_fragment(definition, model, key, resolver=None, gettext=None):
    """
    Summary: Stable QWeb template of a Report Studio template: only the blocks of the
             page, with o = the record (no layout: the report calling it has one)
    Parameters: definition - dict or JSON string
                model      - technical name of the model
                key        - key of the template
                resolver   - callable (model, path) -> (type, comodel) | None
                gettext    - translates the messages, default none
    Return: String, the template
    """
    definition = _parse(definition, key)
    if definition.get("mode") == "qweb":
        raise CompileError(_("A template cannot be free QWeb"))
    ctx = _Context(resolver, gettext=gettext, root_model=model)
    body = _render_children(definition.get("children", []), model, "o", 0, ctx)
    return _company_colors("\n".join([f'<t t-name="{key}">'] + body + ["</t>"]))


# Company of the printed document, for the company colors.
RS_COMPANY = (
    '<t t-set="rs_company" t-value="(o.company_id.sudo() if \'company_id\' in o '
    'and o.company_id else res_company)"/>'
)


def _layout_parts(definition, ctx):
    """
    Summary: Rendered zones of a document layout {zone: lines} and the document content
    Parameters: definition - layout definition dict
                ctx        - compile context (_Context)
    Return: Tuple (dict of zones, content lines)
    """
    children = definition.get("children", [])
    if not isinstance(children, list):
        raise CompileError(_("'children' must be a list"))
    kinds = [
        c.get("zone") if c.get("type") == "zone" else c.get("type")
        for c in children
        if isinstance(c, dict)
    ]
    if len(kinds) != len(children) or any(
        k not in LAYOUT_ZONES + ("doc_content",) for k in kinds
    ):
        raise CompileError(
            _("A document layout contains only its zones and the document content")
        )
    if len(set(kinds)) != len(kinds) or "doc_content" not in kinds:
        raise CompileError(_("Each zone and the document content must appear once"))
    parts = dict.fromkeys(LAYOUT_ZONES + ("doc_content",), [])
    render = _render_annotated if ctx.annotate else _render_block
    for index, (kind, child) in enumerate(zip(kinds, children, strict=False)):
        parts[kind] = render(child, LAYOUT_MODEL, "company", 0, ctx, str(index))
    return parts


def compile_layout(definition, key, resolver=None, annotate=False, gettext=None):
    """
    Summary: Document layout for Configure Document Layout: like
             web.external_layout_standard (header, article with the address, title and
             document, footer) with the zones of the definition. The company is company
             (in the preview of the wizard: the wizard itself)
    Parameters: definition - dict or JSON string
                key        - key of the layout template
                resolver   - callable (model, path) -> (type, comodel) | None
                annotate   - mark the blocks for the editor
                gettext    - translates the messages, default none
    Return: String, the template
    """
    definition = _parse(definition, key)
    if definition.get("mode") == "qweb":
        raise CompileError(_("A document layout cannot be free QWeb"))
    ctx = _Context(
        resolver,
        annotate=annotate,
        gettext=gettext,
        root_model=LAYOUT_MODEL,
        layout=True,
    )
    parts = _layout_parts(definition, ctx)
    lines = (
        [
            f'<t t-name="{key}">',
            '<t t-set="rs_company" t-value="company"/>',
            '<div t-attf-class="header o_company_#{company.id}_layout">',
        ]
        + parts["header"]
        + [
            "</div>",
            '<t t-set="layout_background_url" t-value="\'data:image/png;base64,%s\' % '
            "company.layout_background_image.decode('utf-8') if "
            "company.layout_background_image "
            "and company.layout_background == 'Custom' else "
            "'/base/static/img/demo_logo_report.png' "
            "if company.layout_background == 'Demo logo' else ''\"/>",
            '<div t-attf-class="article o_report_layout_standard o_table_standard '
            "o_company_#{company.id}_layout o_snail_mail "
            "{{'o_report_layout_background' "
            "if company.layout_background != 'Blank' else ''}}\" "
            "t-attf-style=\"{{ 'background-image: url(%s);' % layout_background_url "
            "if layout_background_url else '' }}\" "
            't-att-data-oe-model="o and o._name" t-att-data-oe-id="o and o.id" '
            "t-att-data-oe-lang=\"o and o.env.context.get('lang')\">",
        ]
        + parts["before"]
        + parts["doc_content"]
        + parts["after"]
        + [
            "</div>",
            '<div t-attf-class="footer o_company_#{company.id}_layout '
            "{{report_type != 'pdf' and 'mt-auto'}}\">",
        ]
        + parts["footer"]
        + ["</div>", "</t>"]
    )
    return _company_colors("\n".join(lines))


def compile_layout_templates(
    definition, report_key, resolver=None, annotate=False, gettext=None
):
    """
    Summary: Templates of a version of a document layout: the layout and a page showing
             it on a company (editor view, QWeb tab), with a sample content in place of
             the document
    Parameters: definition - dict or JSON string
                report_key - key of the page template
                resolver   - callable (model, path) -> (type, comodel) | None
                annotate   - mark the blocks for the editor
                gettext    - translates the messages, default none
    Return: List of (key, xml), the page first
    """
    layout_key = f"{report_key}_layout"
    layout = compile_layout(
        definition, layout_key, resolver=resolver, annotate=annotate, gettext=gettext
    )
    sample = escape(
        (gettext or _identity)(
            _("Content of the document (e.g. the lines of an invoice)")
        )
    )
    main = "\n".join(
        [
            f'<t t-name="{report_key}">',
            '<t t-call="web.html_container">',
            '<t t-foreach="docs" t-as="company">',
            '<t t-set="o" t-value="company"/>',
            f'<t t-call="{layout_key}">',
            f'<div class="page"><div class="o_rs_layout_sample">{sample}</div></div>',
            "</t>",
            "</t>",
            "</t>",
            "</t>",
        ]
    )
    return [(report_key, main), (layout_key, layout)]


def compile_templates(
    definition,
    model,
    report_key,
    resolver=None,
    annotate=False,
    gettext=None,
    templates=None,
):
    """
    Summary: Compile a definition into the QWeb templates of the report
    Parameters: definition - dict or JSON string with the definition
                model      - technical name of the Odoo model (e.g. sale.order)
                report_key - key of the main template (t-name), e.g.
                             report_studio.rs_report_1_v1; it is the one of the print
                             action
                resolver   - callable (model, path) -> (type, comodel) | None
                annotate   - mark the blocks for the visual view of the editor (never in
                             saved PDFs). The visual view always uses a single template:
                             the language is the one of the context (being edited)
                gettext    - translates the editor placeholders (default: English)
                templates  - callable template id -> {key, model, name} | None, for the
                             template blocks
    Return: List of (key, xml); the first is the main template, the second (only when
            printing in the customer language) the page
    """
    definition = _parse(definition, report_key)
    if definition.get("mode") == "qweb":
        return [(report_key, _compile_qweb(definition, report_key))]

    layout = definition.get("layout", "external")
    if layout not in LAYOUTS:
        raise CompileError(_("Layout not allowed: %r"), layout)

    ctx = _Context(
        resolver,
        annotate=annotate,
        gettext=gettext,
        root_model=model,
        templates=templates,
    )
    lang_field = _print_lang(definition, model, ctx)
    body = _render_children(definition.get("children", []), model, "o", 0, ctx)
    page = (
        [
            f'<t t-call="{LAYOUTS[layout]}">',
            # Base alignment of the document: left.
            '<div class="page" style="text-align: left">',
        ]
        + body
        + ["</div>", "</t>"]
    )

    if lang_field is None or annotate:
        lines = (
            [
                f'<t t-name="{report_key}">',
                '<t t-call="web.html_container">',
                '<t t-foreach="docs" t-as="o">',
                # Language of the translated texts: the print language.
                '<t t-set="rs_lang" t-value="lang"/>',
                RS_COMPANY,
            ]
            + page
            + ["</t>", "</t>", "</t>"]
        )
        return [(report_key, _company_colors("\n".join(lines)))]

    # Customer language: the page is a separate template called with t-lang
    # (the content of a t-call would be rendered in the caller's language).
    document_key = f"{report_key}_document"
    main = "\n".join(
        [
            f'<t t-name="{report_key}">',
            '<t t-call="web.html_container">',
            '<t t-foreach="docs" t-as="o">',
            f'<t t-set="rs_lang" t-value="o.{lang_field}.lang or lang"/>',
            RS_COMPANY,
            f'<t t-call="{document_key}" t-lang="rs_lang"/>',
            "</t>",
            "</t>",
            "</t>",
        ]
    )
    document = _company_colors(
        "\n".join([f'<t t-name="{document_key}">'] + page + ["</t>"])
    )
    return [(report_key, main), (document_key, document)]


def compile_definition(
    definition,
    model,
    report_key,
    resolver=None,
    annotate=False,
    gettext=None,
    templates=None,
):
    """
    Summary: All the templates of compile_templates joined, main one first. With
             printing in the customer language there are two templates: here they are
             returned one after the other (for tests and inspection), while Odoo gets
             one per view from compile_templates
    Parameters: definition - dict or JSON string
                model      - technical name of the model
                report_key - key of the main template
                resolver   - callable (model, path) -> (type, comodel) | None
                annotate   - mark the blocks for the editor
                gettext    - translates the messages, default none
                templates  - callable for the template blocks
    Return: String with the templates
    """
    return "\n".join(
        arch
        for _key, arch in compile_templates(
            definition,
            model,
            report_key,
            resolver=resolver,
            annotate=annotate,
            gettext=gettext,
            templates=templates,
        )
    )
