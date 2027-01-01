# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Section blocks (boxes with a title, borders, repeated parts) and company
colors."""

from xml.sax.saxutils import escape

from . import blocks
from .common import (
    BORDER_STYLES,
    BORDER_WIDTH,
    COMPANY_COLOR_ATTR_RE,
    COMPANY_COLOR_EXPR,
    CSS_CLASS_RE,
    MARGIN_SIDES,
    MAX_LABEL,
    SECTION_HALIGNS,
    SECTION_HEIGHT,
    SECTION_POSITIONS,
    SECTION_WIDTH_MODES,
    SECTION_WIDTH_RANGE,
    VALIGNS,
    CompileError,
    _,
    _align_css,
    _by_lang,
    _check_keys,
    _check_path,
    _color,
    _font_css,
    _margins_css,
    _number,
    _style_attr,
    _text_html,
    _translations,
)


def _company_colors(arch):
    """
    Summary: Attributes using the company colors become t-attf-* attributes, read from
             rs_company at print time
    Parameters: arch - QWeb or SVG text
    Return: String
    """

    def replace(match):
        """
        Summary: One attribute with the company colors as a t-attf-* attribute
        Parameters: match - match of COMPANY_COLOR_ATTR_RE
        Return: String, the new attribute
        """
        name, value = match.groups()
        for token, expr in COMPANY_COLOR_EXPR.items():
            value = value.replace(token, expr)
        if not name.startswith("t-attf-"):
            name = "t-attf-" + name
        return f'{name}="{value}"'

    return COMPANY_COLOR_ATTR_RE.sub(replace, arch)


def _border_css(border):
    """
    Summary: CSS of the section borders: chosen sides, one style, width and color
    Parameters: border - dict with sides, style, width and color, or None
    Return: List of CSS declarations
    """
    if border is None:
        return []
    if not isinstance(border, dict):
        raise CompileError(_("The border must be an object"))
    sides = border.get("sides") or []
    if not isinstance(sides, list) or set(sides) - set(MARGIN_SIDES):
        raise CompileError(_("Invalid border sides: %r"), sides)
    if not sides:
        return []
    style = border.get("style", "solid")
    if style not in BORDER_STYLES:
        raise CompileError(_("Border style not allowed: %r"), style)
    width = _number(border.get("width", 1), *BORDER_WIDTH, what=_("Border width (px)"))
    color = _color(border.get("color"), _("border")) or "#333333"
    return [
        f"border-{side}: {width:g}px {style} {color}"
        for side in MARGIN_SIDES
        if side in sides
    ]


def _section_title(title):
    """
    Summary: Label of the section: a full width bar on top, translatable
    Parameters: title - dict with text, translations and colors, or None
    Return: List of QWeb lines
    """
    if title is None:
        return []
    if not isinstance(title, dict):
        raise CompileError(_("The section label must be an object"))
    text = title.get("text") or ""
    if not isinstance(text, str) or len(text) > MAX_LABEL:
        raise CompileError(_("Invalid section label"))
    if not text.strip():
        return []
    translations = _translations(title.get("translations"), MAX_LABEL, _("label"))
    background = _color(title.get("background"), _("label background"))
    color = _color(title.get("color"), _("label text"))
    style = _style_attr(
        f"background-color: {background}" if background else "",
        f"color: {color}" if color else "",
        "padding: 1mm 2mm",
        _align_css(title.get("align")),
        _font_css(title.get("font")),
    )
    title = _by_lang(text, translations, _text_html)
    return [f'<div class="o_rs_section_title"{style}>{title}</div>']


def _section_classes(block, extra):
    """
    Summary: class attribute: the classes of the user plus the module ones
    Parameters: block - section block dict
                extra - classes added by the module
    Return: String, ' class="..."' or ""
    """
    classes = []
    css_class = block.get("class")
    if css_class is not None and not (
        isinstance(css_class, str) and not css_class.strip()
    ):
        if not isinstance(css_class, str) or not CSS_CLASS_RE.match(css_class):
            raise CompileError(_("Invalid CSS class: %r"), css_class)
        classes.append(css_class.strip())
    classes.extend(extra)
    return ' class="{}"'.format(" ".join(classes)) if classes else ""


def _section_box(block):
    """
    Summary: Width (percent or mm) and horizontal position of the section
    Parameters: block - section block dict
    Return: List of CSS declarations
    """
    width = _check_keys(block.get("width"), ("mode", "value"), _("section width"))
    mode = width.get("mode") or "full"
    if mode not in SECTION_WIDTH_MODES:
        raise CompileError(_("Width mode not allowed: %r"), mode)
    if mode == "full":
        return []
    low, high = SECTION_WIDTH_RANGE[mode]
    value = _number(width.get("value"), low, high, what=_("Section width"))
    unit = "%" if mode == "percent" else "mm"
    halign = block.get("halign") or "left"
    if halign not in SECTION_HALIGNS:
        raise CompileError(_("Section position not allowed: %r"), halign)
    margins = {
        "left": "margin-right: auto",
        "center": "margin-left: auto; margin-right: auto",
        "right": "margin-left: auto",
    }[halign]
    return [f"width: {value:g}{unit}", "box-sizing: border-box", margins]


def _section_slots(parts, valign, margins):
    """
    Summary: Blocks of a fixed height section grouped by vertical position: top in the
             flow, middle and bottom in boxes placed over the section
    Parameters: parts   - list of (vpos, lines) of the children; vpos None follows
                          the alignment of the section
                valign  - vertical alignment of the section (top, middle, bottom)
                margins - CSS padding of the section
    Return: List of QWeb lines
    """
    groups = {"top": [], "middle": [], "bottom": []}
    for vpos, lines in parts:
        groups[vpos or valign].extend(lines)
    pad = _style_attr(margins)
    result = []
    if groups["top"]:
        result += [f"<div{pad}>"] + groups["top"] + ["</div>"]
    if groups["middle"]:
        result += (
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
        result += (
            [
                '<div class="o_rs_slot_bottom" style="position: absolute; bottom: '
                "0; "
                'left: 0; right: 0">',
                f"<div{pad}>",
            ]
            + groups["bottom"]
            + ["</div>", "</div>"]
        )
    return result


def _render_section(block, model, var, depth, ctx, tree_path):
    """
    Summary: Section: container with optional source, label bar, borders, size and
             margins:
             - source: a many2one field; the blocks inside use its fields (unless they
               set use_document);
             - width ({"mode": "full" | "percent" | "mm", "value": n}) and halign (left,
               center, right): narrower section and its position;
             - height (mm) and valign (top, middle, bottom): fixed height and vertical
               position of the content inside it;
             - position: "flow" (default), "header" or "footer": repeated at the top /
               bottom of every page of the PDF (needs a height, which the page margins
               reserve; see models/ir_actions_report.py);
             - skip_first: a repeated section is not printed on the first page of the
               document (its height is reserved there too).
             Without any of them the output is a single div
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
    before = []
    inner_model, inner_var = model, var
    source = block.get("source")
    if source not in (None, ""):
        ftype, comodel = _check_path(source, model, ctx)
        if ftype is not None and ftype != "many2one":
            raise CompileError(
                _("The section source %r must be a many2one field"), source
            )
        inner_model, inner_var = comodel, ctx.new_var("section")
        before.append(f'<t t-set="{inner_var}" t-value="{var}.{source}"/>')
    parts = blocks._render_children_parts(
        block.get("children", []), inner_model, inner_var, depth + 1, ctx, tree_path
    )
    children = [line for _vpos, lines in parts for line in lines]
    children = children or blocks._empty_placeholder(
        children, ctx, _("Empty section: select it and add blocks")
    )
    title = _section_title(block.get("title"))
    borders = _border_css(block.get("border"))
    margins = _margins_css(block.get("margins"))
    align = _align_css(block.get("align"))
    box = _section_box(block)
    height = block.get("height")
    if height not in (None, "", 0):
        height = _number(height, *SECTION_HEIGHT, what=_("Section height (mm)"))
    else:
        height = None
    valign = block.get("valign") or "top"
    if valign not in VALIGNS:
        raise CompileError(_("Vertical alignment not allowed: %r"), valign)
    position = block.get("position") or "flow"
    if position not in SECTION_POSITIONS:
        raise CompileError(_("Section position in the page not allowed: %r"), position)
    if position != "flow" and not height:
        raise CompileError(_("A section repeated on every page needs a height in mm"))
    skip_first = block.get("skip_first", False)
    if not isinstance(skip_first, bool):
        raise CompileError(_("'skip_first' must be true or false"))
    extra_classes = [] if position == "flow" else [f"o_rs_page_{position}"]
    if skip_first and extra_classes:
        # Hidden on the first page by the script of views/report_templates.xml.
        extra_classes.append("o_rs_skip_first")
    if not (title or borders or box or height or extra_classes):
        return (
            before
            + [f"<div{_section_classes(block, [])}{_style_attr(margins, align)}>"]
            + children
            + ["</div>"]
        )
    marker = []
    if ctx.annotate and position != "flow":
        text = (
            _("Repeated at the top of every page (%s mm)")
            if position == "header"
            else _("Repeated at the bottom of every page (%s mm)")
        )
        marker = [
            '<div class="o_rs_cv_repeat">{}</div>'.format(
                escape(ctx.gettext(text) % (f"{height:g}"))
            )
        ]
    data = f' data-rs-height="{height:g}"' if extra_classes else ""
    if not height:
        return (
            before
            + [
                f"<div{_section_classes(block, extra_classes)}"
                f"{_style_attr(*borders, align, *box)}{data}>"
            ]
            + marker
            + title
            + [f"<div{_style_attr(margins)}>"]
            + children
            + ["</div>", "</div>"]
        )
    # Fixed height and blocks with their own vertical position: a box of the
    # section height; the label stays on top, the blocks go to their slot.
    if any(vpos for vpos, _lines in parts):
        outer = _style_attr(
            "position: relative",
            f"height: {height:g}mm",
            "box-sizing: border-box",
            *borders,
            align,
            *box,
        )
        return (
            before
            + [f"<div{_section_classes(block, extra_classes)}{outer}{data}>"]
            + marker
            + title
            + _section_slots(parts, valign, margins)
            + ["</div>"]
        )
    # Fixed height: a CSS table, so the content can be aligned vertically
    # (wkhtmltopdf does not handle flexbox well).
    outer = _style_attr(
        "display: table",
        "width: 100%" if not box else "",
        f"height: {height:g}mm",
        "border-collapse: collapse",
        *borders,
        align,
        *box,
    )
    rows = []
    if title:
        rows += (
            [
                '<div style="display: table-row; height: 1px"><div style="display: '
                'table-cell">'
            ]
            + title
            + ["</div></div>"]
        )
    rows += (
        [
            '<div style="display: table-row"><div{}>'.format(
                _style_attr("display: table-cell", f"vertical-align: {valign}", margins)
            )
        ]
        + children
        + ["</div></div>"]
    )
    return (
        before
        + [f"<div{_section_classes(block, extra_classes)}{outer}{data}>"]
        + marker
        + rows
        + ["</div>"]
    )
