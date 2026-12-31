- **Document backgrounds from images**: import a PNG (or JPEG) and convert
  it to SVG (vectorization: color reduction and contour tracing), to use it
  as the background of a document layout or in a Shape block. The colors
  of the traced image can be replaced by the primary / secondary color of
  the company, and the result is cleaned like the imported SVG images.
- **Test Print and Help** buttons of the editor, still shown as
  "coming soon".
- **Semantic blocks**: ready made company header, addresses (invoicing,
  delivery), totals with taxes, payment terms.
- **Invoice template per customer**: the standard reports (invoice,
  quotation...) are replaced per company by the module
  report_studio_override; a choice per customer (template set on the
  contact) may follow.
- **Drawing of shapes** in the editor (rectangles, circles, lines, waves
  with control points), besides the ready made shapes and the imported SVG.
- **Background image of Configure Document Layout** ("Custom" background)
  chosen and previewed from Report Studio.
- **Free QWeb versions saved before 18.0.0.7.0** by a Report Studio
  administrator who is not a system administrator stay active: after the
  upgrade, check the free QWeb reports (*Mode* = QWeb) and their author.
- **Preview of free QWeb reports**: users who are not system administrators
  see the Save and Preview buttons disabled, without an explanation.
- **Tests** use quotations: they need the module *sale* (e.g.
  `-i report_studio,sale_management`), which is not a dependency.
