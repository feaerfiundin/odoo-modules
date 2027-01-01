# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Blocks rendered on their own: page number, zones and document content of the
layouts, separator, spacer, page break, text, field and condition."""

from xml.sax.saxutils import escape

from . import blocks
from .common import (
    IMAGE_HEIGHT,
    LAYOUT_ZONES,
    MAX_LABEL,
    MAX_TEXT,
    OPERATORS,
    SEPARATOR_STYLES,
    SEPARATOR_THICKNESS,
    SPACER_RANGE,
    CompileError,
    _,
    _align_css,
    _attr,
    _by_lang,
    _check_path,
    _css_attr,
    _font_css,
    _literal,
    _number,
    _style_attr,
    _text_html,
    _translations,
)


def _render_page_number(block, model, var, depth, ctx, tree_path):
    """
    Summary: Page number block: label and current / total pages (placeholders in the
             editor)
    Parameters: same as _render_block
    Return: List of QWeb lines
    """
    label = block.get("label") or ""
    if not isinstance(label, str) or len(label) > MAX_LABEL:
        raise CompileError(_("Invalid page number label"))
    translations = _translations(block.get("translations"), MAX_LABEL, _("label"))
    numbers = (
        "<span>1</span> / <span>1</span>"
        if ctx.annotate
        else '<span class="page"/> / <span class="topage"/>'
    )
    return [
        '<div class="o_rs_page_number text-nowrap"{}>{} {}</div>'.format(
            _style_attr(_align_css(block.get("align")), _font_css(block.get("font"))),
            _by_lang(label, translations, escape),
            numbers,
        )
    ]


def _render_zone(block, model, var, depth, ctx, tree_path):
    """
    Summary: Zone of a document layout (header, footer...) with its blocks; raise
             CompileError outside a layout or for an unknown zone
    Parameters: same as _render_block
    Return: List of QWeb lines
    """
    if not ctx.layout or depth != 0:
        raise CompileError(_("Zones exist only in document layouts"))
    if block.get("zone") not in LAYOUT_ZONES:
        raise CompileError(_("Unknown zone: %r"), block.get("zone"))
    children = block.get("children", [])
    return blocks._empty_placeholder(
        children, ctx, _("Empty zone: add blocks from the left column")
    ) + blocks._render_children(children, model, var, depth + 1, ctx, tree_path)


def _render_doc_content(block, model, var, depth, ctx, tree_path):
    """
    Summary: Place of the document content in a document layout; raise CompileError
             outside a layout
    Parameters: same as _render_block
    Return: List of QWeb lines
    """
    if not ctx.layout or depth != 0:
        raise CompileError(_("The document content exists only in document layouts"))
    lines = [
        '<t t-call="web.address_layout"/>',
        '<h2 t-out="layout_document_title"/>',
        '<t t-out="0"/>',
    ]
    return lines


def _render_separator(block, model, var, depth, ctx, tree_path):
    """
    Summary: Horizontal line with its style and thickness
    Parameters: same as _render_block
    Return: List of QWeb lines
    """
    style = block.get("style", "solid")
    if style not in SEPARATOR_STYLES:
        raise CompileError(_("Separator style not allowed: %r"), style)
    thickness = _number(
        block.get("thickness", 1),
        *SEPARATOR_THICKNESS,
        what=_("Separator thickness (px)"),
    )
    return [
        f'<div style="border-top: {thickness:g}px {style} #333; margin: 2mm 0; '
        'height: 0"></div>'
    ]


def _render_spacer(block, model, var, depth, ctx, tree_path):
    """
    Summary: Empty vertical space of the given height
    Parameters: same as _render_block
    Return: List of QWeb lines
    """
    height = _number(
        block.get("height", 10), *SPACER_RANGE, what=_("Spacer height (mm)")
    )
    return [f'<div style="height: {height:g}mm"></div>']


def _render_page_break(block, model, var, depth, ctx, tree_path):
    """
    Summary: Page break, marked in the editor
    Parameters: same as _render_block
    Return: List of QWeb lines
    """
    lines = ['<div style="page-break-after: always; break-after: page"></div>']
    if ctx.annotate:
        lines.insert(
            0,
            '<div class="o_rs_cv_page_break">{}</div>'.format(
                escape(ctx.gettext(_("Page break")))
            ),
        )
    return lines


def _render_text(block, model, var, depth, ctx, tree_path):
    """
    Summary: Paragraph of text, translated, with line breaks kept
    Parameters: same as _render_block
    Return: List of QWeb lines
    """
    content = block.get("content", "")
    if not isinstance(content, str) or len(content) > MAX_TEXT:
        raise CompileError(_("'content' must be a string"))
    translations = _translations(block.get("translations"), MAX_TEXT, _("text"))
    # Every line break of the text becomes a <br/> in the document.
    return [
        "<p{}{}>{}</p>".format(
            _css_attr(block.get("class")),
            _style_attr(_align_css(block.get("align")), _font_css(block.get("font"))),
            _by_lang(content, translations, _text_html),
        )
    ]


def _render_field(block, model, var, depth, ctx, tree_path):
    """
    Summary: Value of a field of the record (image, address or formatted value), with
             its optional label and alignment
    Parameters: same as _render_block
    Return: List of QWeb lines
    """
    path = block.get("path")
    ftype, comodel = _check_path(path, model, ctx)
    if not isinstance(block.get("address", False), bool):
        raise CompileError(_("'address' must be true or false"))
    if not isinstance(block.get("date_only", False), bool):
        raise CompileError(_("'date_only' must be true or false"))
    if ftype == "binary":
        # Images (e.g. the company logo).
        height = _number(
            block.get("height") or 15, *IMAGE_HEIGHT, what=_("Image height (mm)")
        )
        value = (
            f'<img t-if="{var}.{path}" t-att-src="image_data_uri({var}.{path})" '
            f'style="max-height: {height:g}mm; max-width: 100%" alt=""/>'
        )
    elif block.get("address") and ftype == "many2one" and comodel == "res.partner":
        value = (
            "<span t-field=\"{}.{}\" t-options=\"{{'widget': 'contact', "
            "'fields': ['address', 'name'], 'no_marker': True}}\"{}/>".format(
                var, path, _style_attr(_font_css(block.get("font")))
            )
        )
    else:
        # Date and time printed without the time.
        options = (
            " t-options=\"{'date_only': True}\""
            if block.get("date_only") and ftype == "datetime"
            else ""
        )
        value = '<span t-field="{}.{}"{}{}/>'.format(
            var,
            path,
            options,
            _style_attr(_font_css(block.get("font"))),
        )
    label = block.get("label") or ""
    if not isinstance(label, str) or len(label) > MAX_LABEL:
        raise CompileError(_("Invalid field label"))
    if label.strip():
        # Label + non-breaking space + value, on the same line.
        translations = _translations(
            block.get("label_translations"), MAX_LABEL, _("label")
        )
        value = '<span><span class="o_rs_label"{}>{}</span>&#160;{}</span>'.format(
            _style_attr(_font_css(block.get("label_font"))),
            _by_lang(label, translations, escape),
            value,
        )
    # text-align does not apply to an inline element: with its own
    # alignment the field goes on a line of its own, aligned.
    align = _align_css(block.get("align"))
    if align:
        value = f'<div style="{align}">{value}</div>'
    if ctx.layout and var == "company":
        # The preview of Configure Document Layout renders the layout on
        # the wizard, which has only some of the company fields.
        value = "<t t-if=\"'{}' in company._fields\">{}</t>".format(
            path.split(".")[0],
            value,
        )
    return [value]


def _render_if(block, model, var, depth, ctx, tree_path):
    """
    Summary: Children shown only when the condition on a field is true; in the editor
             the block stays visible
    Parameters: same as _render_block
    Return: List of QWeb lines
    """
    path = block.get("path")
    op = block.get("op")
    value = block.get("value")
    _check_path(path, model, ctx)
    if op not in OPERATORS:
        raise CompileError(_("Operator not allowed: %r"), op)
    expression = f"{var}.{path} {op} {_literal(value)}"
    opening = f'<t t-if="{_attr(expression)}">'
    children = blocks._render_children(
        block.get("children", []), model, var, depth + 1, ctx, tree_path
    )
    if ctx.annotate:
        # In the editor the block stays selectable when the condition is false.
        label = ctx.gettext(_("If %(path)s %(op)s %(value)s")) % {
            "path": path,
            "op": op,
            "value": _literal(value),
        }
        hidden = ctx.gettext(_("Condition false for this record: content hidden"))
        return (
            [f'<div class="o_rs_cv_if_label">{escape(label)}</div>']
            + [opening]
            + children
            + [
                "</t>",
                '<t t-else=""><div class="o_rs_cv_if_false">'
                f"{escape(hidden)}</div></t>",
            ]
        )
    return [opening] + children + ["</t>"]
