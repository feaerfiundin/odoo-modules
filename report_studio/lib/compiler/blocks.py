# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Rendering of a block and of its children: the dispatch to each block type."""

from xml.sax.saxutils import escape

from . import basic
from .common import (
    MARGIN_SIDES,
    MAX_CHILDREN,
    MAX_DEPTH,
    VALIGNS,
    CompileError,
    _,
    _attr,
    _margins_css,
    _style_attr,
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


# Renderer of each block type, all called with
# (block, model, var, depth, ctx, tree_path).
_RENDERERS = {
    "section": _render_section,
    "template": lambda block, model, var, depth, ctx, tree_path: (
        _render_template_ref(block, model, var, depth, ctx)
    ),
    "shape": lambda block, model, var, depth, ctx, tree_path: _render_shape(block, ctx),
    "page_number": basic._render_page_number,
    "zone": basic._render_zone,
    "doc_content": basic._render_doc_content,
    "separator": basic._render_separator,
    "spacer": basic._render_spacer,
    "page_break": basic._render_page_break,
    "columns": _render_columns,
    "grid": _render_grid,
    "text": basic._render_text,
    "field": basic._render_field,
    "table": lambda block, model, var, depth, ctx, tree_path: _render_table(
        block, model, var, ctx
    ),
    "if": basic._render_if,
}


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
    if btype == "column":
        raise CompileError(_("A column can only be inside a Columns block"))
    if btype == "cell":
        raise CompileError(_("A cell can only be inside a Grid block"))
    render = _RENDERERS.get(btype) if isinstance(btype, str) else None
    if render is None:
        raise CompileError(_("Unknown block type: %r"), btype)
    return render(block, model, var, depth, ctx, tree_path)
