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

# blocks first: it imports the block renderers by name, and they call it back
# through the module (from . import blocks), so the cycle resolves at call time.
from . import blocks  # noqa: F401
from .common import CompileError
from .entry import (
    compile_definition,
    compile_fragment,
    compile_layout,
    compile_layout_templates,
    compile_templates,
)

__all__ = [
    "CompileError",
    "compile_definition",
    "compile_fragment",
    "compile_layout",
    "compile_layout_templates",
    "compile_templates",
]
