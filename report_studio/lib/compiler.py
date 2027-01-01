# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Compiler: JSON report definition -> QWeb templates.

Pure module, with no Odoo dependency. Field checks are delegated to a
``resolver(model_name, path)`` given by the caller, which returns
``(field_type, comodel_name)`` or ``None`` when the path is not valid.

Definition schema::

    {
      "layout": "basic" | "external",
      "children": [ <block>, ... ]
    }

Blocks::

    {"type": "section", "class": "...", "children": [...]}
    {"type": "text", "content": "static text", "class": "...", "font": <font>}
    {"type": "field", "path": "partner_id.name",
     "label": "Delivery no.:", "label_font": <font>, "font": <font>}
    {"type": "field", "path": "date_order", "date_only": true},
    {"type": "table", "source": "order_line",
     "head_font": <font>, "body_font": <font>, "columns": [{"path": "name", "label":
     "Description", "width": 50, "locked": false}]}
    {"type": "if", "path": "amount_total", "op": ">", "value": 0,
     "children": [...]}
    {"type": "separator", "style": "solid" | "dashed" | "dotted", "thickness": 1}
    {"type": "spacer", "height": 10}
    {"type": "page_break"}
    {"type": "columns", "divider": true, "margins": <margins>,
     "children": [{"type": "column", "margins": <margins>, "children": [...]}, ...]}
    {"type": "template", "template_id": 7, "link": "partner_id"}

A Template block is a reference to a Report Studio template (page level
only): it calls the stable QWeb template of the template's active version,
on the document or on the record of the many2one field ``link``. Its
content is not part of the report and cannot be changed from it. The caller
gives ``templates(id) -> {"key", "model", "name"} | None``.

Font (every key optional; missing or empty = the layout's)::

    {"size": 12, "bold": true, "italic": false, "underline": false}

``size`` is in points (6-72); the ``width`` of table columns is a
percentage (0-100].

A Section can also have a label bar on top and borders::

    "title": {"text": "Customer", "translations": {...}, "background": "#e9ecef",
              "color": "#000000", "font": <font>, "align": "left"}
    "border": {"sides": ["top", "right", "bottom", "left"],
               "style": "solid" | "double" | "dashed" | "dotted",
               "width": 1, "color": "#333333"}

A Grid is a free table whose cells are containers of blocks (merging,
per cell borders and background, column widths, row heights)::

    {"type": "grid", "columns": [{"width": 50}, {"width": 50}],
     "rows": [{"height": 8}, {}], "border": {"preset": "all"},
     "children": [{"type": "cell", "row": 0, "col": 0, "colspan": 2,
                   "children": [...]}, ...]}

When the lines of a Table have sections and notes (``display_type``, like the
order lines), these are printed on the whole width, without the other columns.

A Table can have a style (all keys optional) and per column background and
side borders::

    "style": {"head": {"background": "#..", "color": "#..", "height": 8},
              "rows": {"background": "#..", "alt_background": "#..",
                       "height": 6, "valign": "top" | "middle" | "bottom"},
              "borders": {"preset": "all" | "none" | "outer" | "horizontal"
                                    | "vertical" | "header",
                          "style": "solid", "width": 1, "color": "#333333"}}
    column: {"background": "#..", "border_left": true, "border_right": false}

The column background wins over the row backgrounds; the column borders use
the line of the table borders.

Section and Table also accept ``"margins": <margins>``. Margins (mm, all
optional)::

    {"top": 0, "right": 2, "bottom": 0, "left": 2}

Text alignment (optional, ``"align"``): ``left``, ``center``, ``right``,
``justify``. It applies to Text, Field, Section, Columns, single Column, Table
and single table column (header and rows). The document is left aligned; a
block without alignment inherits the one of its container and the innermost
wins (``text-align`` inheritance in CSS).

The Columns block has 2 to 4 columns, all of type ``column``; a column can
only live inside a Columns block. In the PDF the columns are a borderless
table: the Odoo PDF engine (wkhtmltopdf) does not handle flexbox well.

Languages. Text block contents, Field labels and table column headers can be
translated::

    {"type": "text", "content": "Hello", "translations": {"it_IT": "Ciao"}}
    {"type": "field", "label": "Order", "label_translations": {"it_IT": "Ordine"}}
    column: {"label": "Qty", "label_translations": {"it_IT": "Qtà"}}

The base text (``content`` / ``label``) is in the main language (the
definition's ``"base_lang"``, informative only) and is used for every
language without a translation. When printing, the text is chosen with the
QWeb variable ``rs_lang``: the print language (Odoo's ``lang``, i.e. the one
of the user printing). With ``"print_lang": {"enabled": true, "field":
"partner_id"}`` the language is the one of the given contact
(``o.partner_id.lang``): the page becomes a second template ``<key>_document``
called with ``t-lang``, so Odoo fields (product names, selections, dates) are
printed in that language too, as in the native documents.
``compile_templates`` returns all the templates.

Free Python expressions are never accepted: comparisons only use validated
field paths and scalar literals.

With ``annotate=True`` (visual view of the editor) every block is wrapped in
an element with ``data-rs-path`` (position in the tree, e.g. ``0.2.1``) and
``data-rs-type``; an invalid block becomes a placeholder with the error
message instead of stopping the compilation, and a conditional block stays
always visible (its content only when the condition is true).

Translations. Messages and placeholders are in English and marked with
``_()`` so that Odoo extracts them into the module's translation files. The
compiler never translates by itself: the caller passes a ``gettext`` function
(used for the editor placeholders) and translates errors with
``CompileError.translate(gettext)``.
"""

import json
import logging
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

_logger = logging.getLogger(__name__)

MAX_DEPTH = 10
MAX_CHILDREN = 200
MAX_COLUMNS = 30

FIELD_PATH_RE = re.compile(r"^[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)*$")
REPORT_KEY_RE = re.compile(r"^[a-z0-9_.]+$")
CSS_CLASS_RE = re.compile(r"^[A-Za-z0-9_\- ]{1,100}$")
OPERATORS = ("==", "!=", ">", "<", ">=", "<=")
LAYOUTS = {"basic": "web.basic_layout", "external": "web.external_layout"}
FONT_SIZE_RANGE = (6, 72)
FONT_FLAGS = (
    ("bold", "font-weight: bold"),
    ("italic", "font-style: italic"),
    ("underline", "text-decoration: underline"),
)
MAX_LABEL = 200
MARGIN_SIDES = ("top", "right", "bottom", "left")
MAX_MARGIN = 100  # mm
SPACER_RANGE = (1, 200)  # mm
SEPARATOR_STYLES = ("solid", "dashed", "dotted")
SEPARATOR_THICKNESS = (1, 5)  # px
COLUMNS_RANGE = (2, 4)
ALIGNS = ("left", "center", "right", "justify")
LANG_RE = re.compile(r"^[a-z]{2,3}(_[A-Za-z0-9]{2,8})?(@[a-z]+)?$")
MAX_TEXT = 10000
MAX_LANGS = 50
TABLE_TYPES = ("one2many", "many2many")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
BORDER_STYLES = ("solid", "double", "dashed", "dotted")
BORDER_WIDTH = (1, 6)  # px
BORDER_PRESETS = ("all", "none", "outer", "horizontal", "vertical", "header")
VALIGNS = ("top", "middle", "bottom")
ROW_HEIGHT = (1, 100)  # mm
SECTION_WIDTH_MODES = ("full", "percent", "mm")
SECTION_WIDTH_RANGE = {"percent": (1, 100), "mm": (1, 400)}
SECTION_HALIGNS = ("left", "center", "right")
SECTION_HEIGHT = (1, 400)  # mm
SECTION_POSITIONS = ("flow", "header", "footer")
GRID_MAX = (50, 12)  # rows, columns
# Colors of the company (Configure Document Layout): a token in the compiled
# attributes, turned into t-attf-* attributes reading rs_company at print time.
COMPANY_COLORS = {"primary": "__RS_PRIMARY__", "secondary": "__RS_SECONDARY__"}
COMPANY_COLOR_EXPR = {
    "__RS_PRIMARY__": "{{rs_company.primary_color or '#000000'}}",
    "__RS_SECONDARY__": "{{rs_company.secondary_color or '#000000'}}",
}
COMPANY_COLOR_ATTR_RE = re.compile(
    r'(?<=\s)([A-Za-z_:-]+)="([^"]*__RS_(?:PRIMARY|SECONDARY)__[^"]*)"'
)
# Shape block: simple parametric shapes or an imported SVG.
SHAPES = ("wave", "bubbles", "diagonal", "band", "svg")
SHAPE_HEIGHT = (1, 300)  # mm
SHAPE_WIDTH = (1, 100)  # %
SHAPE_OPACITY = (0.05, 1)
MAX_SVG = 300000  # characters
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
SVG_FORBIDDEN = {
    "script",
    "foreignobject",
    "iframe",
    "object",
    "embed",
    "audio",
    "video",
    "canvas",
    "animate",
    "animatemotion",
    "animatetransform",
    "set",
    "handler",
    "listener",
    "a",
    "style",
}
SVG_SAFE_HREF_RE = re.compile(r"^(#|data:image/(png|jpe?g|gif);base64,)", re.I)
SVG_COLOR_STYLE_RE = re.compile(r"(?<![-\w])(fill|stroke)\s*:\s*([^;]+)")
IMAGE_HEIGHT = (1, 200)  # mm, images (binary fields)
# Document layouts (Configure Document Layout of Odoo): fixed zones.
LAYOUT_ZONES = ("header", "before", "after", "footer")
LAYOUT_MODEL = "res.company"


class _Term(str):
    """A message marked for translation (see ``_``)."""


def _(message):
    """
    Summary: Mark a message for translation; it is translated by the caller
    Parameters: message - English text
    Return: _Term wrapping the text
    """
    return _Term(message)


MARGIN_LABELS = {
    "top": _("Top margin (mm)"),
    "right": _("Right margin (mm)"),
    "bottom": _("Bottom margin (mm)"),
    "left": _("Left margin (mm)"),
}


def _identity(text):
    """
    Summary: Default gettext: the text unchanged
    Parameters: text - text to translate
    Return: The same text
    """
    return text


class CompileError(ValueError):
    """The report definition is not valid.

    ``message`` is an English template marked with ``_()``; ``args`` are its
    values. ``str()`` gives the English text, ``translate()`` the translated one.
    """

    def __init__(self, message, *args):
        """
        Summary: Compile error with its message and the values to put in it
        Parameters: message - English message, possibly with %s / %(name)s
                    args    - values of the message (a dict for named values)
        """
        super().__init__(message, *args)
        self.message = message
        self.args_values = args

    def translate(self, gettext=_identity):
        """
        Summary: Message with its values, translated with gettext (the values that
                 are _Term are translated too)
        Parameters: gettext - translation function, default none
        Return: String
        """

        def value(arg):
            """
            Summary: A value of the message, translated if it is a _Term
            Parameters: arg - value
            Return: The value to put in the message
            """
            return gettext(arg) if isinstance(arg, _Term) else arg

        text = gettext(self.message)
        args = self.args_values
        if not args:
            return text
        if len(args) == 1 and isinstance(args[0], dict) and "%(" in self.message:
            return text % {key: value(val) for key, val in args[0].items()}
        return text % tuple(value(arg) for arg in args)

    def __str__(self):
        """
        Summary: English message with its values
        Return: String
        """
        return self.translate()


class _Context:
    def __init__(
        self,
        resolver,
        annotate=False,
        gettext=None,
        root_model=None,
        templates=None,
        layout=False,
    ):
        """
        Summary: State shared by the compile functions
        Parameters: resolver   - callable (model, path) -> (type, comodel) | None, or
                                 None
                    annotate   - mark the blocks for the visual view of the editor
                    gettext    - translates the messages, default none
                    root_model - technical name of the report model
                    templates  - callable for the template blocks, None inside a
                                 template
                    layout     - True when compiling a document layout
        """
        self.resolver = resolver
        self.templates = templates
        # Document layout: zones allowed, company fields guarded (the preview
        # of Configure Document Layout renders it on the wizard).
        self.layout = layout
        self.annotate = annotate
        self.gettext = gettext or _identity
        self.root_model = root_model
        self._counter = 0

    def new_var(self, prefix="line"):
        """
        Summary: New unique QWeb variable name (for the loops of tables)
        Parameters: prefix - start of the name
        Return: String, e.g. "line_3"
        """
        self._counter += 1
        return "%s_%d" % (prefix, self._counter)


def _attr(value):
    """
    Summary: Value escaped for a double-quoted XML attribute
    Parameters: value - text
    Return: Markup
    """
    return escape(value, {'"': "&quot;"})


def _css_attr(css_class):
    """
    Summary: class attribute of the user's CSS classes; raise CompileError for
             characters that are not allowed
    Parameters: css_class - classes separated by spaces, None or blank for none
    Return: String, ' class="..."' or ""
    """
    # No class: None or an empty/blank string (the editor default).
    if css_class is None or (isinstance(css_class, str) and not css_class.strip()):
        return ""
    if not isinstance(css_class, str) or not CSS_CLASS_RE.match(css_class):
        raise CompileError(_("Invalid CSS class: %r"), css_class)
    return f' class="{css_class}"'


def _font_css(font):
    """
    Summary: CSS declarations from a validated font object ("" when none)
    Parameters: font - dict with size, flags and color, or None
    Return: String of CSS declarations
    """
    if font is None:
        return ""
    if not isinstance(font, dict):
        raise CompileError(_("The font must be an object"))
    unknown = set(font) - {"size", "bold", "italic", "underline"}
    if unknown:
        raise CompileError(
            _("Font properties not allowed: %s"), ", ".join(sorted(unknown))
        )
    rules = []
    size = font.get("size")
    if size is not None:
        low, high = FONT_SIZE_RANGE
        if (
            isinstance(size, bool)
            or not isinstance(size, int | float)
            or not low <= size <= high
        ):
            raise CompileError(
                _("Invalid font size: %(size)r (%(low)d to %(high)d pt)"),
                {"size": size, "low": low, "high": high},
            )
        rules.append(f"font-size: {size:g}pt")
    for key, css in FONT_FLAGS:
        value = font.get(key, False)
        if not isinstance(value, bool):
            raise CompileError(
                _("Invalid value for %(key)s: %(value)r"), {"key": key, "value": value}
            )
        if value:
            rules.append(css)
    return "; ".join(rules)


def _style_attr(*declarations):
    """
    Summary: style attribute from CSS declarations, the empty ones skipped
    Parameters: declarations - CSS declarations, "" for none
    Return: String, ' style="..."' or "" when every declaration is empty
    """
    css = "; ".join(d for d in declarations if d)
    return f' style="{_attr(css)}"' if css else ""


def _number(value, low, high, what):
    """
    Summary: A number between low and high; raise CompileError otherwise (booleans are
             not numbers)
    Parameters: value - value of the definition
                low   - lowest value allowed
                high  - highest value allowed
                what  - name of the value, for the error
    Return: The number
    """
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not low <= value <= high
    ):
        raise CompileError(
            _("%(what)s is not valid: %(value)r (%(low)g to %(high)g)"),
            {"what": what, "value": value, "low": low, "high": high},
        )
    return value


def _align_css(align):
    """
    Summary: text-align from a validated alignment ("" when missing: inherited)
    Parameters: align - left, center, right, justify or None
    Return: String, CSS declaration or ""
    """
    if align in (None, ""):
        return ""
    if align not in ALIGNS:
        raise CompileError(_("Alignment not allowed: %r"), align)
    return f"text-align: {align}"


def _margins_css(margins):
    """
    Summary: Padding from the margins in mm ("" when missing or all zero)
    Parameters: margins - dict with top, right, bottom, left in mm, or None
    Return: String, CSS declaration or ""
    """
    if margins is None:
        return ""
    if not isinstance(margins, dict) or set(margins) - set(MARGIN_SIDES):
        raise CompileError(_("Invalid margins: %r"), margins)
    values = [
        _number(margins.get(side) or 0, 0, MAX_MARGIN, MARGIN_LABELS[side])
        for side in MARGIN_SIDES
    ]
    if not any(values):
        return ""
    return "padding: {}".format(" ".join(f"{v:g}mm" for v in values))


def _column_width(column):
    """
    Summary: CSS width of a column; raise CompileError for a width outside 0-100 %
             or a 'locked' that is not a boolean
    Parameters: column - column dict with optional width (percent) and locked
    Return: String, e.g. "width: 20%", or "" without width
    """
    width = column.get("width")
    if width is None:
        return ""
    if (
        isinstance(width, bool)
        or not isinstance(width, int | float)
        or not 0 < width <= 100
    ):
        raise CompileError(_("Invalid column width: %r (in %%, 0 to 100)"), width)
    if not isinstance(column.get("locked", False), bool):
        raise CompileError(_("The column 'locked' value must be true or false"))
    return f"width: {width:g}%"


def _check_path(path, model, ctx):
    """
    Summary: Validate a field path (syntax, then on the model with the resolver);
             raise CompileError when it is not valid
    Parameters: path  - dotted field path, e.g. "partner_id.name"
                model - technical name of the model, None to check the syntax only
                ctx   - compile context (_Context)
    Return: Tuple (type, comodel) of the last field, (None, None) without resolver
    """
    if not isinstance(path, str) or not FIELD_PATH_RE.match(path):
        raise CompileError(_("Invalid field path: %r"), path)
    if ctx.resolver is None or model is None:
        return None, None
    result = ctx.resolver(model, path)
    if result is None:
        raise CompileError(
            _("Field %(path)r does not exist on model %(model)s"),
            {"path": path, "model": model},
        )
    return result


def _translations(value, limit, what):
    """
    Summary: Validated translations {language code: text}, without the empty ones;
             raise CompileError for invalid codes or texts
    Parameters: value - dict of translations, or None
                limit - maximum length of a text
                what  - name of the value, for the error
    Return: Dict
    """
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > MAX_LANGS:
        raise CompileError(_("Invalid translations (%s)"), what)
    result = {}
    for code, text in value.items():
        if not isinstance(code, str) or not LANG_RE.match(code):
            raise CompileError(_("Invalid language code: %r"), code)
        if not isinstance(text, str) or len(text) > limit:
            raise CompileError(
                _("Invalid translation (%(what)s, %(code)s)"),
                {"what": what, "code": code},
            )
        if text.strip():
            result[code] = text
    return result


def _by_lang(base, translations, render):
    """
    Summary: QWeb choosing the text in the print language (rs_lang); base when missing
    Parameters: base         - text in the main language
                translations - dict {language code: text}
                render       - function turning a text into QWeb
    Return: String of QWeb
    """
    if not translations:
        return render(base)
    parts = []
    for index, code in enumerate(sorted(translations)):
        parts.append(
            "<t t-{}=\"rs_lang == '{}'\">{}</t>".format(
                "if" if index == 0 else "elif", code, render(translations[code])
            )
        )
    parts.append(f'<t t-else="">{render(base)}</t>')
    return "".join(parts)


def _text_html(text):
    """
    Summary: Static text: escaped, line breaks as <br/>
    Parameters: text - text typed by the user
    Return: String of HTML
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "<br/>".join(escape(line) for line in lines)


def _literal(value):
    """
    Summary: Python literal of a comparison value, for a QWeb expression; raise
             CompileError for other types
    Parameters: value - None, boolean, number or string
    Return: String, repr of the value
    """
    if value is None or isinstance(value, bool | int | float | str):
        return repr(value)
    raise CompileError(_("Comparison value not allowed: %r"), value)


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


def _svg_local(tag):
    """
    Summary: Local name of an SVG tag, without namespace, in lower case
    Parameters: tag - tag of an ElementTree element (comments have none)
    Return: String, "" for elements without a tag name
    """
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _clean_svg(text, recolor=None):
    """
    Summary: Imported SVG without scripts, events, external links and entities; raise
             CompileError when it is not a valid SVG
    Parameters: text    - SVG source
                recolor - color replacing fill / stroke colors, or None
    Return: String, the cleaned SVG
    """
    if not isinstance(text, str) or not text.strip():
        raise CompileError(_("The SVG image is empty"))
    if len(text) > MAX_SVG:
        raise CompileError(_("The SVG image is too large"))
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise CompileError(_("SVG images with DOCTYPE or entities are not allowed"))
    try:
        root = ET.fromstring(text.strip())
    except ET.ParseError as exc:
        raise CompileError(_("Invalid SVG image: %s"), str(exc)) from exc
    if _svg_local(root.tag) != "svg":
        raise CompileError(_("The file is not an SVG image"))
    parents = {child: parent for parent in root.iter() for child in parent}
    for element in list(root.iter()):
        if _svg_local(element.tag) in SVG_FORBIDDEN or not isinstance(element.tag, str):
            parent = parents.get(element)
            if parent is not None:
                parent.remove(element)
            continue
        for name in list(element.attrib):
            local = _svg_local(name)
            value = element.attrib[name]
            lowered = value.lower().replace(" ", "")
            if (
                local.startswith("on")
                or (local == "href" and not SVG_SAFE_HREF_RE.match(value.strip()))
                or "javascript:" in lowered
                or "expression(" in lowered
                or ("url(" in lowered and "url(#" not in lowered)
                or local.startswith("t-")
            ):
                del element.attrib[name]
        if recolor:
            for key in ("fill", "stroke"):
                value = element.get(key)
                if (
                    value
                    and value.strip().lower() not in ("none", "transparent")
                    and not value.strip().startswith("url(")
                ):
                    element.set(key, recolor)
            style = element.get("style")
            if style:
                element.set(
                    "style",
                    SVG_COLOR_STYLE_RE.sub(
                        lambda m: m.group(0)
                        if m.group(2).strip().lower() in ("none", "transparent")
                        or m.group(2).strip().startswith("url(")
                        else f"{m.group(1)}: {recolor}",
                        style,
                    ),
                )
    # The image fills the box of the block, keeping its proportions.
    width, height = root.get("width"), root.get("height")
    if not root.get("viewBox") and width and height:
        try:
            root.set(
                "viewBox",
                "0 0 {:g} {:g}".format(
                    float(width.rstrip("px")), float(height.rstrip("px"))
                ),
            )
        except ValueError:
            # Sizes that are not plain numbers (e.g. "10em"): no viewBox is derived
            _logger.debug("SVG size %r x %r is not in pixels", width, height)
    root.set("width", "100%")
    root.set("height", "100%")
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    if recolor and _svg_local(root.tag) == "svg" and not root.get("fill"):
        root.set("fill", recolor)
    arch = ET.tostring(root, encoding="unicode")
    if "<" + "t " in arch or " t-" in arch:
        raise CompileError(_("The SVG image contains QWeb directives"))
    return arch


def _shape_svg(shape, color, color2, opacity, flip, mirror):
    """
    Summary: Parametric shape on a 1000 x 100 box, stretched to the block
    Parameters: shape   - shape name (SHAPES)
                color   - main color #RRGGBB
                color2  - second color, for two-colored shapes
                opacity - opacity 0-1
                flip    - upside down
                mirror  - left to right
    Return: String, the SVG
    """
    fill = f'fill="{color}" fill-opacity="{opacity:g}"'
    fill2 = f'fill="{color2 or color}" fill-opacity="{opacity:g}"'
    body = {
        "wave": (
            '<path d="M0 0H1000V55C850 95 650 25 450 60C280 90 120 80 0 50Z" '
            f"{fill}/>"
        ),
        "bubbles": (
            f'<ellipse cx="930" cy="15" rx="110" ry="85" {fill2}/>'
            f'<ellipse cx="790" cy="0" rx="60" ry="45" {fill}/>'
            f'<ellipse cx="60" cy="100" rx="90" ry="60" {fill2}/>'
        ),
        "diagonal": f'<polygon points="0,0 1000,0 1000,30 0,100" {fill}/>',
        "band": f'<rect x="0" y="0" width="1000" height="100" {fill}/>',
    }[shape]
    transforms = []
    if mirror:
        transforms.append("translate(1000,0) scale(-1,1)")
    if flip:
        transforms.append("translate(0,100) scale(1,-1)")
    if transforms:
        body = '<g transform="{}">{}</g>'.format(" ".join(transforms), body)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 100" '
        f'preserveAspectRatio="none" width="100%" height="100%">{body}</svg>'
    )


def _render_shape(block, ctx):
    """
    Summary: Shape block: a decorative SVG band, optionally behind the content; raise
             CompileError for invalid options
    Parameters: block - block dict of the definition
                ctx   - compile context (_Context)
    Return: List of QWeb lines
    """
    shape = block.get("shape", "wave")
    if shape not in SHAPES:
        raise CompileError(_("Shape not allowed: %r"), shape)
    height = _number(
        block.get("height", 20), *SHAPE_HEIGHT, what=_("Shape height (mm)")
    )
    width = _number(block.get("width", 100), *SHAPE_WIDTH, what=_("Shape width (%)"))
    opacity = block.get("opacity", 1)
    if (
        isinstance(opacity, bool)
        or not isinstance(opacity, int | float)
        or not (SHAPE_OPACITY[0] <= opacity <= SHAPE_OPACITY[1])
    ):
        raise CompileError(_("Invalid shape opacity: %r"), opacity)
    for key in ("flip", "mirror", "behind", "recolor"):
        if not isinstance(block.get(key, False), bool):
            raise CompileError(_("'%s' must be true or false"), key)
    color = _color(block.get("color"), _("shape")) or "#000000"
    color2 = _color(block.get("color2"), _("shape"))
    if shape == "svg":
        svg = _clean_svg(
            block.get("svg"), recolor=color if block.get("recolor") else None
        )
    else:
        svg = _shape_svg(
            shape, color, color2, opacity, block.get("flip"), block.get("mirror")
        )
    halign = block.get("align") or "left"
    if halign not in SECTION_HALIGNS:
        raise CompileError(_("Alignment not allowed: %r"), halign)
    margin = {
        "left": "",
        "center": "margin-left: auto; margin-right: auto",
        "right": "margin-left: auto",
    }[halign]
    opacity_css = f"opacity: {opacity:g}" if shape == "svg" and opacity < 1 else ""
    box = _style_attr(
        f"height: {height:g}mm",
        f"width: {width:g}%",
        margin,
        opacity_css,
        "line-height: 0",
    )
    if block.get("behind"):
        # Behind the next content: no room taken in the flow.
        return [
            '<div class="o_rs_shape_behind" style="position: relative; height: 0">',
            '<div style="position: absolute; top: 0; left: 0; right: 0; z-index: -1">',
            f"<div{box}>{svg}</div>",
            "</div>",
            "</div>",
        ]
    return [f"<div{box}>{svg}</div>"]


def _render_template_ref(block, model, var, depth, ctx):
    """
    Summary: Call of a Report Studio template, on the record or on the record reached
             by a many2one field (see the module docstring); only on the page and not
             inside another template
    Parameters:
                block     - block dict of the definition
                model     - technical name of the model the block reads (None without
                            resolver)
                var       - QWeb variable of the current record (e.g. "o")
                depth     - nesting depth of the block
                ctx       - compile context (_Context)
    Return: List of QWeb lines
    """
    if depth != 0:
        raise CompileError(
            _("A template can only be on the page, not inside other blocks")
        )
    if ctx.templates is None:
        raise CompileError(_("A template cannot contain other templates"))
    template_id = block.get("template_id")
    if not isinstance(template_id, int) or isinstance(template_id, bool):
        raise CompileError(_("Invalid template: %r"), template_id)
    info = ctx.templates(template_id)
    if not info:
        raise CompileError(_("Template %s not found"), template_id)
    link = block.get("link") or ""
    if link:
        ftype, comodel = _check_path(link, model, ctx)
        if ftype is not None and (ftype != "many2one" or comodel != info["model"]):
            raise CompileError(
                _(
                    "The field %(link)r does not lead to %(model)s, the model of the "
                    "template"
                ),
                {"link": link, "model": info["model"]},
            )
        record = f"{var}.{link}"
    else:
        if model is not None and info["model"] != model:
            raise CompileError(
                _("The template is on %(model)s: choose the field that leads to it"),
                {"model": info["model"]},
            )
        record = var
    lines = [
        f'<t t-if="{_attr(record)}">',
        '<t t-call="{}"><t t-set="o" t-value="{}"/></t>'.format(
            _attr(info["key"]), _attr(record)
        ),
        "</t>",
    ]
    if ctx.annotate:
        label = ctx.gettext(_("Template: %s")) % info["name"]
        lines.insert(0, f'<div class="o_rs_cv_template_label">{escape(label)}</div>')
    return lines


def _color(value, what):
    """
    Summary: Validated #RRGGBB color, or "" when missing; raise CompileError otherwise
    Parameters: value - color of the definition
                what  - name of the value, for the error
    Return: String
    """
    if value in (None, ""):
        return ""
    if value in COMPANY_COLORS:
        return COMPANY_COLORS[value]
    if not isinstance(value, str) or not COLOR_RE.match(value):
        raise CompileError(
            _("Invalid color for %(what)s: %(value)r"), {"what": what, "value": value}
        )
    return value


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
    parts = _render_children_parts(
        block.get("children", []), inner_model, inner_var, depth + 1, ctx, tree_path
    )
    children = [line for _vpos, lines in parts for line in lines]
    children = children or _empty_placeholder(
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
        groups = {"top": [], "middle": [], "bottom": []}
        for vpos, lines in parts:
            groups[vpos or valign].extend(lines)
        pad = _style_attr(margins)
        result = (
            before
            + [f"<div{_section_classes(block, extra_classes)}{outer}{data}>"]
            + marker
            + title
        )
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
        return result + ["</div>"]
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


def _check_keys(value, allowed, what):
    """
    Summary: An optional object with only the allowed keys; raise CompileError otherwise
    Parameters: value   - dict of the definition, or None
                allowed - allowed keys
                what    - name of the value, for the error
    Return: The dict, {} when missing
    """
    if value is None:
        return {}
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise CompileError(
            _("Invalid %(what)s: %(value)r"), {"what": what, "value": value}
        )
    return value


def _table_style(block):
    """
    Summary: Validated table style: header, data rows and borders. Everything is
             optional: a table without style compiles as before
    Parameters: block - table block dict
    Return: Dict of ready CSS pieces
    """
    style = _check_keys(
        block.get("style"), ("head", "rows", "borders"), _("table style")
    )
    head = _check_keys(
        style.get("head"), ("background", "color", "height"), _("header style")
    )
    rows = _check_keys(
        style.get("rows"),
        ("background", "alt_background", "height", "valign"),
        _("row style"),
    )
    borders = _check_keys(
        style.get("borders"), ("preset", "style", "width", "color"), _("table borders")
    )
    result = {
        "head_background": _color(head.get("background"), _("header background")),
        "head_color": _color(head.get("color"), _("header text")),
        "head_height": head.get("height")
        and _number(head["height"], *ROW_HEIGHT, what=_("Header height (mm)")),
        "rows_background": _color(rows.get("background"), _("row background")),
        "rows_alt_background": _color(
            rows.get("alt_background"), _("alternate row background")
        ),
        "rows_height": rows.get("height")
        and _number(rows["height"], *ROW_HEIGHT, what=_("Row height (mm)")),
        "valign": rows.get("valign") or "",
        "preset": borders.get("preset") or "",
    }
    if result["valign"] not in ("",) + VALIGNS:
        raise CompileError(_("Vertical alignment not allowed: %r"), result["valign"])
    if result["preset"] not in ("",) + BORDER_PRESETS:
        raise CompileError(_("Border scheme not allowed: %r"), result["preset"])
    line_style = borders.get("style", "solid")
    if line_style not in BORDER_STYLES:
        raise CompileError(_("Border style not allowed: %r"), line_style)
    width = _number(borders.get("width", 1), *BORDER_WIDTH, what=_("Border width (px)"))
    color = _color(borders.get("color"), _("border")) or "#333333"
    result["line"] = f"{width:g}px {line_style} {color}"
    return result


def _cell_borders(style, header):
    """
    Summary: Border CSS of a cell for the chosen scheme ([] = Odoo default)
    Parameters: style  - table style from _table_style
                header - True for a header cell
    Return: List of CSS declarations
    """
    line = style["line"]
    preset = style["preset"]
    if preset == "all":
        return [f"border: {line}"]
    if preset == "horizontal":
        return ["border: 0", f"border-top: {line}", f"border-bottom: {line}"]
    if preset == "vertical":
        return ["border: 0", f"border-left: {line}", f"border-right: {line}"]
    if preset == "header":
        return ["border: 0"] + ([f"border-bottom: {line}"] if header else [])
    if preset in ("none", "outer"):
        return ["border: 0"]
    return []


def _column_extra(column, style):
    """
    Summary: Background and side borders of a single column
    Parameters: column - column dict
                style  - table style from _table_style
    Return: List of CSS declarations
    """
    background = _color(column.get("background"), _("column background"))
    sides = []
    for side in ("left", "right"):
        value = column.get(f"border_{side}", False)
        if not isinstance(value, bool):
            raise CompileError(_("The column border must be true or false"))
        if value:
            sides.append("border-{}: {}".format(side, style["line"]))
    return background, sides


def _has_text_rows(comodel, ctx):
    """
    Summary: Whether the lines have sections and notes (display_type), like the order
             lines
    Parameters: comodel - technical name of the line model
                ctx     - compile context (_Context)
    Return: Boolean
    """
    if ctx.resolver is None or comodel is None:
        return False
    return bool(ctx.resolver(comodel, "display_type") and ctx.resolver(comodel, "name"))


def _table_line_test(comodel, ctx):
    """
    Summary: t-else of the normal rows when the lines can be sections or notes
    Parameters: comodel - technical name of the line model
                ctx     - compile context (_Context)
    Return: String, ' t-else=""' or ""
    """
    return ' t-else=""' if _has_text_rows(comodel, ctx) else ""


def _table_text_rows(line, comodel, columns, body_css, style, ctx):
    """
    Summary: Sections (bold) and notes of the document on one cell as wide as the
             table, like the native documents: they have no quantities or prices
    Parameters: line     - QWeb variable of the line
                comodel  - technical name of the line model
                columns  - columns of the table
                body_css - CSS of the data rows
                style    - table style from _table_style
                ctx      - compile context (_Context)
    Return: List of QWeb lines, empty when the lines have no sections
    """
    if not _has_text_rows(comodel, ctx):
        return []
    rows = []
    for index, (kind, css) in enumerate(
        (("line_section", "font-weight: bold"), ("line_note", ""))
    ):
        rows.append(
            '<tr %s="%s.display_type == \'%s\'"><td colspan="%d"%s><span '
            't-field="%s.name"/></td></tr>'
            % (
                "t-elif" if index else "t-if",
                line,
                kind,
                len(columns),
                _style_attr(
                    "text-align: left", body_css, css, *_cell_borders(style, False)
                ),
                line,
            )
        )
    return rows


def _render_table(block, model, var, ctx):
    """
    Summary: Table block: one row per line of a one2many / many2many field, with its
             columns (field, label, width, alignment, total); raise CompileError for an
             invalid source or columns
    Parameters: block - table block dict
                model - technical name of the model the block reads
                var   - QWeb variable of the current record
                ctx   - compile context (_Context)
    Return: List of QWeb lines
    """
    source = block.get("source")
    ftype, comodel = _check_path(source, model, ctx)
    if ftype is not None and ftype not in TABLE_TYPES:
        raise CompileError(
            _("The table source %r must be a one2many or many2many field"), source
        )
    columns = block.get("columns")
    if not isinstance(columns, list) or not columns or len(columns) > MAX_COLUMNS:
        raise CompileError(_("'columns' must be a non empty list"))
    line = ctx.new_var()
    head_css = _font_css(block.get("head_font"))
    body_css = _font_css(block.get("body_font"))
    style = _table_style(block)
    head_extra = [
        "background-color: {}".format(style["head_background"])
        if style["head_background"]
        else "",
        "color: {}".format(style["head_color"]) if style["head_color"] else "",
        "height: {:g}mm".format(style["head_height"]) if style["head_height"] else "",
    ]
    rows_extra = [
        "height: {:g}mm".format(style["rows_height"]) if style["rows_height"] else "",
        "vertical-align: {}".format(style["valign"]) if style["valign"] else "",
    ]
    heads, cells, widths = [], [], []
    for column in columns:
        if not isinstance(column, dict):
            raise CompileError(_("Every column must be an object"))
        cpath = column.get("path")
        _check_path(cpath, comodel, ctx)
        label = column.get("label", cpath)
        width = _column_width(column)
        widths.append(width)
        # Cells get the explicit alignment (column, otherwise table): the CSS
        # of Odoo reports sets the one of the headers, which would not inherit
        # it from the table.
        align = _align_css(column.get("align") or block.get("align"))
        background, side_borders = _column_extra(column, style)
        translations = _translations(
            column.get("label_translations"), MAX_LABEL, _("header")
        )
        heads.append(
            "<th{}>{}</th>".format(
                _style_attr(
                    width,
                    align,
                    head_css,
                    *head_extra,
                    *_cell_borders(style, True),
                    *side_borders,
                ),
                _by_lang(str(label), translations, escape),
            )
        )
        cell_css = [
            align,
            body_css,
            *rows_extra,
            *_cell_borders(style, False),
            *side_borders,
        ]
        # Backgrounds: the column wins over the rows (base and alternate).
        if background:
            cell_css.append(f"background-color: {background}")
            style_attr = _style_attr(*cell_css)
        elif style["rows_alt_background"]:
            static = "; ".join(d for d in cell_css if d)
            dynamic = (
                "background-color: {{{{ '{}' if {}_index % 2 else '{}' }}}}".format(
                    style["rows_alt_background"],
                    line,
                    style["rows_background"] or "transparent",
                )
            )
            style_attr = ' t-attf-style="{}"'.format(
                _attr(f"{static}; {dynamic}" if static else dynamic)
            )
        else:
            if style["rows_background"]:
                cell_css.append("background-color: {}".format(style["rows_background"]))
            style_attr = _style_attr(*cell_css)
        cells.append(f'<td{style_attr}><span t-field="{line}.{cpath}"/></td>')
    # With widths set, the table keeps them (fixed layout).
    bordered = style["preset"] or any(
        c.get("border_left") or c.get("border_right") for c in columns
    )
    table_style = _style_attr(
        "table-layout: fixed; width: 100%" if any(widths) else "",
        _align_css(block.get("align")),
        "border-collapse: collapse" if bordered else "",
        "border: {}".format(style["line"]) if style["preset"] == "outer" else "",
    )
    table = [
        f'<table class="table table-sm"{table_style}>',
        "<thead><tr>{}</tr></thead>".format("".join(heads)),
        "<tbody>",
        f'<t t-foreach="{var}.{source}" t-as="{line}">',
        *_table_text_rows(line, comodel, columns, body_css, style, ctx),
        "<tr{}>{}</tr>".format(_table_line_test(comodel, ctx), "".join(cells)),
        "</t>",
        "</tbody>",
        "</table>",
    ]
    # Margins: the table is wrapped in a container with padding.
    padding = _margins_css(block.get("margins"))
    if padding:
        table = [f'<div style="{padding}">'] + table + ["</div>"]
    return table


def _grid_line(border):
    """
    Summary: Validated grid border: scheme and CSS of the line
    Parameters: border - dict with preset, style, width and color, or None
    Return: Tuple (preset, CSS border value)
    """
    border = _check_keys(
        border, ("preset", "style", "width", "color"), _("grid borders")
    )
    preset = border.get("preset") or "none"
    if preset not in BORDER_PRESETS:
        raise CompileError(_("Border scheme not allowed: %r"), preset)
    style = border.get("style", "solid")
    if style not in BORDER_STYLES:
        raise CompileError(_("Border style not allowed: %r"), style)
    width = _number(border.get("width", 1), *BORDER_WIDTH, what=_("Border width (px)"))
    color = _color(border.get("color"), _("border")) or "#333333"
    return preset, f"{width:g}px {style} {color}"


def _grid_preset_sides(preset, row, col, rowspan, colspan, rows, cols):
    """
    Summary: Sides of a cell drawn by the grid scheme
    Parameters: preset  - scheme (all, none, outer, horizontal, vertical, header)
                row     - first row of the cell
                col     - first column of the cell
                rowspan - rows covered
                colspan - columns covered
                rows    - rows of the grid
                cols    - columns of the grid
    Return: Set of sides (top, right, bottom, left)
    """
    if preset == "all":
        return set(MARGIN_SIDES)
    if preset == "outer":
        sides = set()
        if row == 0:
            sides.add("top")
        if row + rowspan == rows:
            sides.add("bottom")
        if col == 0:
            sides.add("left")
        if col + colspan == cols:
            sides.add("right")
        return sides
    if preset == "horizontal":
        return {"top", "bottom"}
    if preset == "vertical":
        return {"left", "right"}
    if preset == "header":
        return {"bottom"} if row == 0 else set()
    return set()


def _render_grid(block, model, var, depth, ctx, tree_path):
    """
    Summary: Grid block: a free table of cells (containers of blocks). columns:
             [{"width": 20, "locked": false}] (percent), rows: [{"height": 8}] (mm,
             optional), border: scheme for every cell (all, none, outer, horizontal,
             vertical, header) with style, width and color; the children are the cells
             {"type": "cell", "row", "col", "rowspan", "colspan", "borders": {"top":
             true, ...} (own sides instead of the scheme), "background", "valign",
             "align", "margins", "children"}. The cells must cover every position of the
             grid exactly once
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
    columns = block.get("columns")
    rows = block.get("rows")
    if not isinstance(columns, list) or not 1 <= len(columns) <= GRID_MAX[1]:
        raise CompileError(_("The grid must have 1 to %d columns"), GRID_MAX[1])
    if not isinstance(rows, list) or not 1 <= len(rows) <= GRID_MAX[0]:
        raise CompileError(_("The grid must have 1 to %d rows"), GRID_MAX[0])
    n_rows, n_cols = len(rows), len(columns)
    widths = []
    for column in columns:
        if not isinstance(column, dict):
            raise CompileError(_("Every column must be an object"))
        widths.append(_column_width(column))
    heights = []
    for row in rows:
        row = _check_keys(row, ("height",), _("grid row"))
        height = row.get("height")
        heights.append(
            _number(height, *ROW_HEIGHT, what=_("Row height (mm)")) if height else None
        )
    preset, line = _grid_line(block.get("border"))
    cells = block.get("children")
    if not isinstance(cells, list):
        raise CompileError(_("'children' must be a list"))
    covered = {}
    starts = {}
    for index, cell in enumerate(cells):
        if not isinstance(cell, dict) or cell.get("type") != "cell":
            raise CompileError(_("The Grid block can only contain cells"))
        try:
            row, col = int(cell.get("row")), int(cell.get("col"))
            rowspan, colspan = int(cell.get("rowspan", 1)), int(cell.get("colspan", 1))
        except (TypeError, ValueError) as exc:
            raise CompileError(_("Invalid cell position")) from exc
        if (
            row < 0
            or col < 0
            or rowspan < 1
            or colspan < 1
            or row + rowspan > n_rows
            or col + colspan > n_cols
        ):
            raise CompileError(
                _("Cell outside the grid: row %(row)d, column %(col)d"),
                {"row": row + 1, "col": col + 1},
            )
        for r in range(row, row + rowspan):
            for c in range(col, col + colspan):
                if (r, c) in covered:
                    raise CompileError(
                        _("Overlapping cells at row %(row)d, column %(col)d"),
                        {"row": r + 1, "col": c + 1},
                    )
                covered[(r, c)] = index
        starts[(row, col)] = (index, cell, rowspan, colspan)
    if len(covered) != n_rows * n_cols:
        raise CompileError(_("The cells do not cover the whole grid"))

    lines = [
        "<div{}>".format(
            _style_attr(
                _margins_css(block.get("margins")), _align_css(block.get("align"))
            )
        )
    ]
    lines.append(
        '<table class="o_rs_grid" style="width: 100%; table-layout: fixed; '
        'border-collapse: collapse; border: 0">'
    )
    if any(widths):
        lines.append(
            "<colgroup>{}</colgroup>".format(
                "".join(f"<col{_style_attr(w)}/>" for w in widths)
            )
        )
    # Borders only where set on the cells (see the Columns block).
    lines.append('<tbody style="border: 0">')
    for r in range(n_rows):
        lines.append(
            "<tr{}>".format(
                _style_attr(
                    "border: 0", f"height: {heights[r]:g}mm" if heights[r] else ""
                )
            )
        )
        for c in range(n_cols):
            if (r, c) not in starts:
                continue
            index, cell, rowspan, colspan = starts[(r, c)]
            own = cell.get("borders")
            if own is None:
                sides = _grid_preset_sides(
                    preset, r, c, rowspan, colspan, n_rows, n_cols
                )
            else:
                own = _check_keys(own, MARGIN_SIDES, _("cell borders"))
                if any(not isinstance(v, bool) for v in own.values()):
                    raise CompileError(_("The cell borders must be true or false"))
                sides = {side for side, value in own.items() if value}
            valign = cell.get("valign") or "top"
            if valign not in VALIGNS:
                raise CompileError(_("Vertical alignment not allowed: %r"), valign)
            background = _color(cell.get("background"), _("cell background"))
            css = [
                "border: 0",
                *(f"border-{side}: {line}" for side in MARGIN_SIDES if side in sides),
                f"vertical-align: {valign}",
                _margins_css(cell.get("margins")) or "padding: 0",
                _align_css(cell.get("align")),
                f"background-color: {background}" if background else "",
            ]
            cell_path = "%s.%d" % (tree_path, index) if tree_path else str(index)
            marks = ""
            if ctx.annotate:
                marks = (
                    f' class="o_rs_cv_block o_rs_cv_cell" data-rs-path="{cell_path}" '
                    'data-rs-type="cell"'
                )
            parts = _render_children_parts(
                cell.get("children", []), model, var, depth + 2, ctx, cell_path
            )
            # Blocks with their own vertical position need the height of the
            # cell: the sum of its rows, when they all have one.
            spanned = heights[r : r + rowspan]
            slots = None
            if all(spanned):
                margin = _margin_values(cell.get("margins"))
                slots = _slots(parts, valign, sum(spanned) - margin[0] - margin[2])
            children = slots or [line for _vpos, lines in parts for line in lines]
            children = children or _empty_placeholder(children, ctx, _("Empty cell"))
            spans = ""
            if rowspan > 1:
                spans += ' rowspan="%d"' % rowspan
            if colspan > 1:
                spans += ' colspan="%d"' % colspan
            lines.extend(
                [f"<td{marks}{spans}{_style_attr(*css)}>"] + children + ["</td>"]
            )
        lines.append("</tr>")
    lines += ["</tbody>", "</table>", "</div>"]
    return lines


def _column_valign(column):
    """
    Summary: Validated vertical alignment of a column
    Parameters: column - column dict
    Return: String, top by default
    """
    valign = column.get("valign") or "top"
    if valign not in VALIGNS:
        raise CompileError(_("Vertical alignment not allowed: %r"), valign)
    return valign


def _render_columns(block, model, var, depth, ctx, tree_path):
    """
    Summary: Columns block: borderless table, equal widths, optional vertical line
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
    columns = block.get("children")
    low, high = COLUMNS_RANGE
    if not isinstance(columns, list) or not low <= len(columns) <= high:
        raise CompileError(
            _("The Columns block must have %(low)d to %(high)d columns"),
            {"low": low, "high": high},
        )
    divider = block.get("divider", False)
    if not isinstance(divider, bool):
        raise CompileError(_("'divider' must be true or false"))
    width = 100.0 / len(columns)
    cells = []
    for index, column in enumerate(columns):
        if not isinstance(column, dict) or column.get("type") != "column":
            raise CompileError(_("The Columns block can only contain columns"))
        column_path = "%s.%d" % (tree_path, index) if tree_path else str(index)
        css = [
            # No border unless the divider (see the table below).
            "border: 0",
            f"width: {width:.4g}%",
            f"vertical-align: {_column_valign(column)}",
            _margins_css(column.get("margins")),
            _align_css(column.get("align")),
        ]
        if divider and index:
            css.append("border-left: 1px solid #333")
        marks = ""
        if ctx.annotate:
            # The column is selectable in the editor (container of blocks).
            marks = (
                f' class="o_rs_cv_block o_rs_cv_column" data-rs-path="{column_path}" '
                'data-rs-type="column"'
            )
        children = _render_children(
            column.get("children", []), model, var, depth + 2, ctx, column_path
        )
        children = children or _empty_placeholder(children, ctx, _("Empty column"))
        cells.extend([f"<td{marks}{_style_attr(*css)}>"] + children + ["</td>"])
    return (
        [
            "<div{}>".format(
                _style_attr(
                    _margins_css(block.get("margins")), _align_css(block.get("align"))
                )
            ),
            # Inline "border: 0" on table, tbody, row and cells: Bootstrap gives
            # them a solid 0 wide border that wkhtmltopdf draws as a grey line
            # in the PDF; inline, it also holds in an exported module.
            '<table class="o_rs_columns" style="width: 100%; table-layout: fixed; '
            'border-collapse: collapse; border: 0"><tbody style="border: 0">'
            '<tr style="border: 0">',
        ]
        + cells
        + ["</tr></tbody></table>", "</div>"]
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
