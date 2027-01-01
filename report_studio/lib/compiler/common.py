# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Limits, errors, the compile context and the CSS / value helpers shared by the
block renderers."""

import re
from xml.sax.saxutils import escape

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
