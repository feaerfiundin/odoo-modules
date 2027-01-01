# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Table blocks (one2many / many2many lines)."""

from xml.sax.saxutils import escape

from .common import (
    BORDER_PRESETS,
    BORDER_STYLES,
    BORDER_WIDTH,
    MAX_COLUMNS,
    MAX_LABEL,
    ROW_HEIGHT,
    TABLE_TYPES,
    VALIGNS,
    CompileError,
    _,
    _align_css,
    _attr,
    _by_lang,
    _check_keys,
    _check_path,
    _color,
    _column_width,
    _font_css,
    _margins_css,
    _number,
    _style_attr,
    _translations,
)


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
