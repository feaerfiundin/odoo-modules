# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Shape, SVG and template reference blocks."""

import logging
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from .common import (
    MAX_SVG,
    SECTION_HALIGNS,
    SHAPE_HEIGHT,
    SHAPE_OPACITY,
    SHAPE_WIDTH,
    SHAPES,
    SVG_COLOR_STYLE_RE,
    SVG_FORBIDDEN,
    SVG_NS,
    SVG_SAFE_HREF_RE,
    XLINK_NS,
    CompileError,
    _,
    _attr,
    _check_path,
    _color,
    _number,
    _style_attr,
)

_logger = logging.getLogger(__name__)


def _svg_local(tag):
    """
    Summary: Local name of an SVG tag, without namespace, in lower case
    Parameters: tag - tag of an ElementTree element (comments have none)
    Return: String, "" for elements without a tag name
    """
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _svg_strip_attributes(element):
    """
    Summary: Remove from an SVG element the event handlers, unsafe links, scripts in
             values, external url() references and QWeb attributes; changes the
             element in place
    Parameters: element - ElementTree element of the SVG
    """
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


def _svg_recolor(element, recolor):
    """
    Summary: Replace the fill and stroke colors of an SVG element, attributes and
             inline style, except none, transparent and url() references; changes the
             element in place
    Parameters: element - ElementTree element of the SVG
                recolor - the new color
    """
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
        _svg_strip_attributes(element)
        if recolor:
            _svg_recolor(element, recolor)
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
