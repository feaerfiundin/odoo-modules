# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Grid blocks (free tables of cells) and column blocks."""

from . import blocks
from .common import (
    BORDER_PRESETS,
    BORDER_STYLES,
    BORDER_WIDTH,
    COLUMNS_RANGE,
    GRID_MAX,
    MARGIN_SIDES,
    ROW_HEIGHT,
    VALIGNS,
    CompileError,
    _,
    _align_css,
    _check_keys,
    _color,
    _column_width,
    _margins_css,
    _number,
    _style_attr,
)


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


def _grid_sizes(columns, rows):
    """
    Summary: Validated widths of the columns and heights of the rows of a grid;
             raise CompileError otherwise
    Parameters: columns - list of column dicts ({"width", "locked"})
                rows    - list of row dicts ({"height"}, optional)
    Return: Tuple (widths: list of CSS width or "", heights: list of mm or None)
    """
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
    return widths, heights


def _grid_cells(cells, n_rows, n_cols):
    """
    Summary: Check that the cells are inside the grid, do not overlap and cover every
             position exactly once; raise CompileError otherwise
    Parameters: cells  - list of cell dicts (children of the grid)
                n_rows - number of rows of the grid
                n_cols - number of columns of the grid
    Return: Dict {(row, col): (index, cell, rowspan, colspan)} of the top left
            position of each cell
    """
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
    return starts


def _grid_cell(start, position, size, heights, preset, line, render):
    """
    Summary: QWeb of one grid cell: borders from its own sides or the scheme of the
             grid, vertical alignment, background, spans and its blocks; raise
             CompileError for invalid borders, alignment or color
    Parameters: start    - (index, cell, rowspan, colspan) from _grid_cells
                position - (row, col) of the cell
                size     - (n_rows, n_cols) of the grid
                heights  - heights of the rows (mm or None)
                preset   - border scheme of the grid
                line     - CSS of the border line
                render   - (model, var, depth, ctx, tree_path) of the grid
    Return: List of QWeb lines of the <td>
    """
    index, cell, rowspan, colspan = start
    r, c = position
    n_rows, n_cols = size
    model, var, depth, ctx, tree_path = render
    own = cell.get("borders")
    if own is None:
        sides = _grid_preset_sides(preset, r, c, rowspan, colspan, n_rows, n_cols)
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
    parts = blocks._render_children_parts(
        cell.get("children", []), model, var, depth + 2, ctx, cell_path
    )
    # Blocks with their own vertical position need the height of the
    # cell: the sum of its rows, when they all have one.
    spanned = heights[r : r + rowspan]
    slots = None
    if all(spanned):
        margin = blocks._margin_values(cell.get("margins"))
        slots = blocks._slots(parts, valign, sum(spanned) - margin[0] - margin[2])
    children = slots or [line for _vpos, lines in parts for line in lines]
    children = children or blocks._empty_placeholder(children, ctx, _("Empty cell"))
    spans = ""
    if rowspan > 1:
        spans += ' rowspan="%d"' % rowspan
    if colspan > 1:
        spans += ' colspan="%d"' % colspan
    return [f"<td{marks}{spans}{_style_attr(*css)}>"] + children + ["</td>"]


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
    widths, heights = _grid_sizes(columns, rows)
    preset, line = _grid_line(block.get("border"))
    cells = block.get("children")
    if not isinstance(cells, list):
        raise CompileError(_("'children' must be a list"))
    starts = _grid_cells(cells, n_rows, n_cols)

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
            lines.extend(
                _grid_cell(
                    starts[(r, c)],
                    (r, c),
                    (n_rows, n_cols),
                    heights,
                    preset,
                    line,
                    (model, var, depth, ctx, tree_path),
                )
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
        children = blocks._render_children(
            column.get("children", []), model, var, depth + 2, ctx, column_path
        )
        children = children or blocks._empty_placeholder(
            children, ctx, _("Empty column")
        )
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
