# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Rendering of a block and of its children: the dispatch to each block type."""

from xml.sax.saxutils import escape

from .common import (
    IMAGE_HEIGHT,
    LAYOUT_ZONES,
    MARGIN_SIDES,
    MAX_CHILDREN,
    MAX_DEPTH,
    MAX_LABEL,
    MAX_TEXT,
    OPERATORS,
    SEPARATOR_STYLES,
    SEPARATOR_THICKNESS,
    SPACER_RANGE,
    VALIGNS,
    CompileError,
    _,
    _align_css,
    _attr,
    _by_lang,
    _check_path,
    _css_attr,
    _font_css,
    _literal,
    _margins_css,
    _number,
    _style_attr,
    _text_html,
    _translations,
)
from .grids import (
    _render_columns,
    _render_grid,
)
from .sections import (
    _render_section,
)
from .shapes import (
    _render_shape,
    _render_template_ref,
)
from .tables import (
    _render_table,
)


def _render_children_parts(children, model, var, depth, ctx, tree_path=""):
    """
    Summary: Rendered children as [(vpos, lines)]: vpos is the own vertical position
             of the block in its container (top, middle, bottom, "" = the container's)
    Parameters: children  - list of block dicts
                model     - technical name of the model the block reads (None without
                            resolver)
                var       - QWeb variable of the current record (e.g. "o")
                depth     - nesting depth of the block
                ctx       - compile context (_Context)
                tree_path - path of the block in the definition, marked in the editor
    Return: List of tuples (vpos, list of QWeb lines)
    """
    if not isinstance(children, list):
        raise CompileError(_("'children' must be a list"))
    if len(children) > MAX_CHILDREN:
        raise CompileError(_("Too many blocks on the same level"))
    parts = []
    for index, child in enumerate(children):
        child_path = "%s.%d" % (tree_path, index) if tree_path else str(index)
        # Inside a section with a source, a block can still use the fields of
        # the document ("use_document"): then its paths start from the root.
        child_model, child_var = model, var
        vpos = ""
        if isinstance(child, dict):
            if child.get("use_document") is not None:
                if not isinstance(child["use_document"], bool):
                    raise CompileError(_("'use_document' must be true or false"))
                if child["use_document"]:
                    child_model, child_var = ctx.root_model, "o"
            vpos = child.get("vpos") or ""
            if vpos and vpos not in VALIGNS:
                raise CompileError(_("Vertical alignment not allowed: %r"), vpos)
        render = _render_annotated if ctx.annotate else _render_block
        parts.append(
            (vpos, render(child, child_model, child_var, depth, ctx, child_path))
        )
    return parts


def _render_children(children, model, var, depth, ctx, tree_path=""):
    """
    Summary: Rendered children one after the other
    Parameters: children  - list of block dicts
                model     - technical name of the model the block reads (None without
                            resolver)
                var       - QWeb variable of the current record (e.g. "o")
                depth     - nesting depth of the block
                ctx       - compile context (_Context)
                tree_path - path of the block in the definition, marked in the editor
    Return: List of QWeb lines
    """
    lines = []
    for _vpos, block_lines in _render_children_parts(
        children, model, var, depth, ctx, tree_path
    ):
        lines.extend(block_lines)
    return lines


def _slots(parts, default, height, padding=""):
    """
    Summary: Blocks placed at the top, middle or bottom of a container of known height.
             A box of that height (relative position): top blocks in the flow, bottom
             ones absolute at the bottom, middle ones centered by a CSS table as tall as
             the box (the same result in wkhtmltopdf and in the editor)
    Parameters: parts   - list of (vpos, lines) from _render_children_parts
                default - vertical position of the blocks without their own
                height  - height of the container in mm, None when unknown
                padding - CSS padding of the container
    Return: List of QWeb lines, or None when no block has its own position or the
            height is unknown
    """
    if not height or not any(vpos for vpos, _lines in parts):
        return None
    groups = {"top": [], "middle": [], "bottom": []}
    for vpos, lines in parts:
        groups[vpos or default].extend(lines)
    pad = _style_attr(padding)
    lines = [
        f'<div class="o_rs_slots" style="position: relative; height: {height:g}mm">'
    ]
    lines += [f"<div{pad}>"] + groups["top"] + ["</div>"] if groups["top"] else []
    if groups["middle"]:
        lines += (
            [
                '<div class="o_rs_slot_middle" style="position: absolute; top: 0; '
                "left: 0; "
                'width: 100%; height: 100%; display: table">',
                '<div style="display: table-cell; vertical-align: middle">',
                f"<div{pad}>",
            ]
            + groups["middle"]
            + ["</div>", "</div>", "</div>"]
        )
    if groups["bottom"]:
        lines += (
            [
                '<div class="o_rs_slot_bottom" style="position: absolute; bottom: 0; '
                'left: 0; right: 0">',
                f"<div{pad}>",
            ]
            + groups["bottom"]
            + ["</div>", "</div>"]
        )
    return lines + ["</div>"]


def _margin_values(margins):
    """
    Summary: Margins as numbers, zeros when missing
    Parameters: margins - dict with top, right, bottom, left in mm, or None
    Return: List [top, right, bottom, left] in mm
    """
    if not margins:
        return [0, 0, 0, 0]
    _margins_css(margins)  # validation
    return [float(margins.get(side) or 0) for side in MARGIN_SIDES]


def _empty_placeholder(children, ctx, text):
    """
    Summary: In the editor an empty container invites to add blocks
    Parameters: children - blocks of the container
                ctx      - compile context (_Context)
                text     - text of the invitation
    Return: List of HTML lines, empty when the container has blocks or outside the
            editor
    """
    if ctx.annotate and not children:
        return [f'<div class="o_rs_cv_empty">{escape(ctx.gettext(text))}</div>']
    return []


def _render_annotated(block, model, var, depth, ctx, tree_path):
    """
    Summary: Block for the visual view: wrapped and marked with its path, errors shown
             as placeholders instead of raised
    Parameters:
                block     - block dict of the definition
                model     - technical name of the model the block reads (None without
                            resolver)
                var       - QWeb variable of the current record (e.g. "o")
                depth     - nesting depth of the block
                ctx       - compile context (_Context)
                tree_path - path of the block in the definition, marked in the editor
    Return: List of QWeb lines
    """
    btype = block.get("type") if isinstance(block, dict) else None
    # A field is inline, unless it has its own alignment (then it is a block).
    tag = "span" if btype == "field" and not block.get("align") else "div"
    btype_attr = _attr(btype) if isinstance(btype, str) else "unknown"
    try:
        inner = _render_block(block, model, var, depth, ctx, tree_path)
        css = "o_rs_cv_block"
    except CompileError as exc:
        inner = [
            f'<span class="o_rs_cv_error">{escape(exc.translate(ctx.gettext))}</span>'
        ]
        css = "o_rs_cv_block o_rs_cv_invalid"
    return (
        [
            f'<{tag} class="{css} o_rs_cv_{btype_attr}" data-rs-path="{tree_path}" '
            f'data-rs-type="{btype_attr}">'
        ]
        + inner
        + [f"</{tag}>"]
    )


def _render_block(block, model, var, depth, ctx, tree_path=""):
    """
    Summary: QWeb of one block by its type (section, template, shape, text, field,
             image, table, grid, columns, condition, ...); raise CompileError for an
             unknown type, a block that is not an object or too deep a nesting
    Parameters:
                block     - block dict of the definition
                model     - technical name of the model the block reads (None without
                            resolver)
                var       - QWeb variable of the current record (e.g. "o")
                depth     - nesting depth of the block
                ctx       - compile context (_Context)
                tree_path - path of the block in the definition, marked in the editor
    Return: List of QWeb lines
    """
    if depth > MAX_DEPTH:
        raise CompileError(_("Maximum block depth exceeded"))
    if not isinstance(block, dict):
        raise CompileError(_("Every block must be an object"))
    btype = block.get("type")

    if btype == "section":
        return _render_section(block, model, var, depth, ctx, tree_path)

    if btype == "template":
        return _render_template_ref(block, model, var, depth, ctx)

    if btype == "shape":
        return _render_shape(block, ctx)

    if btype == "page_number":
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
                _style_attr(
                    _align_css(block.get("align")), _font_css(block.get("font"))
                ),
                _by_lang(label, translations, escape),
                numbers,
            )
        ]

    if btype == "zone":
        if not ctx.layout or depth != 0:
            raise CompileError(_("Zones exist only in document layouts"))
        if block.get("zone") not in LAYOUT_ZONES:
            raise CompileError(_("Unknown zone: %r"), block.get("zone"))
        children = block.get("children", [])
        return _empty_placeholder(
            children, ctx, _("Empty zone: add blocks from the left column")
        ) + _render_children(children, model, var, depth + 1, ctx, tree_path)

    if btype == "doc_content":
        if not ctx.layout or depth != 0:
            raise CompileError(
                _("The document content exists only in document layouts")
            )
        lines = [
            '<t t-call="web.address_layout"/>',
            '<h2 t-out="layout_document_title"/>',
            '<t t-out="0"/>',
        ]
        return lines

    if btype == "separator":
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

    if btype == "spacer":
        height = _number(
            block.get("height", 10), *SPACER_RANGE, what=_("Spacer height (mm)")
        )
        return [f'<div style="height: {height:g}mm"></div>']

    if btype == "page_break":
        lines = ['<div style="page-break-after: always; break-after: page"></div>']
        if ctx.annotate:
            lines.insert(
                0,
                '<div class="o_rs_cv_page_break">{}</div>'.format(
                    escape(ctx.gettext(_("Page break")))
                ),
            )
        return lines

    if btype == "columns":
        return _render_columns(block, model, var, depth, ctx, tree_path)

    if btype == "column":
        raise CompileError(_("A column can only be inside a Columns block"))

    if btype == "grid":
        return _render_grid(block, model, var, depth, ctx, tree_path)

    if btype == "cell":
        raise CompileError(_("A cell can only be inside a Grid block"))

    if btype == "text":
        content = block.get("content", "")
        if not isinstance(content, str) or len(content) > MAX_TEXT:
            raise CompileError(_("'content' must be a string"))
        translations = _translations(block.get("translations"), MAX_TEXT, _("text"))
        # Every line break of the text becomes a <br/> in the document.
        return [
            "<p{}{}>{}</p>".format(
                _css_attr(block.get("class")),
                _style_attr(
                    _align_css(block.get("align")), _font_css(block.get("font"))
                ),
                _by_lang(content, translations, _text_html),
            )
        ]

    if btype == "field":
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

    if btype == "table":
        return _render_table(block, model, var, ctx)

    if btype == "if":
        path = block.get("path")
        op = block.get("op")
        value = block.get("value")
        _check_path(path, model, ctx)
        if op not in OPERATORS:
            raise CompileError(_("Operator not allowed: %r"), op)
        expression = f"{var}.{path} {op} {_literal(value)}"
        opening = f'<t t-if="{_attr(expression)}">'
        children = _render_children(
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

    raise CompileError(_("Unknown block type: %r"), btype)
