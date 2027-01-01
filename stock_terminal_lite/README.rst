===================
Stock Terminal Lite
===================

Lightweight pages for warehouse terminals (Android scanners, including old
browsers such as Chromium 64), available at ``/magazzino``.

The pages are server-side HTML with inline CSS and very little JavaScript: they
do not load Odoo's assets and weigh a few KB. The scanner works like a
keyboard and ends each read with Enter.

Features
========

Inventory
  Scan the location, then the products. Each read adds 1 unit, or the
  quantity typed first. Counts go to *Physical Inventory*: the office checks
  and applies them.

Picking and receipts
  List of deliveries and receipts to process. Lines are sorted by location.
  Each read increases the picked quantity. On validation, if units are
  missing, the operator chooses whether to keep the rest open.

Internal transfers
  Choose from where to where, for example from the warehouse to a van (with
  ``repair_van_stock`` vans appear as buttons). Scanning a location changes
  the shelf to take from or to put into. The move records the exact locations
  scanned.

Continuous stock check
  Before validating a picking or a transfer, for each product and source
  location the terminal shows how many units should remain. The operator
  confirms, or types how many they count. The check is written in the
  product's messages, with author and date. If there is a difference, the
  count also goes to *Physical Inventory*.

QR labels
  Print *QR labels (A4 70x37)* on products and locations, on 3 x 8 A4
  adhesive sheets. The product QR code contains the barcode, or the internal
  reference. The *Generate codes for QR labels* action gives locations without
  a code a short one (``LOC00123``).

Configuration
=============

* Users need the *Inventory / User* group.
* With ``workers = 0`` Odoo closes connections idle for more than 2 seconds.
  With terminals on weak Wi-Fi, start Odoo with
  ``ODOO_HTTP_SOCKET_TIMEOUT=30``.
* The *Inventory > Terminal* menu opens the pages from a computer.
* The URLs (``/magazzino``, ``/inventario``, ...) stay in Italian, so that
  terminal bookmarks and ``auth_session_guard`` keep working.

Security
========

* Every page except the login requires a logged-in user with the
  *Inventory / User* group; the others are sent to the login or get an
  "access denied" page.
* Forms are sent by POST with Odoo's CSRF token; documents, rows and quants
  are read with the user's access rights, and rows sent by a page are used
  only if they belong to the document of the URL.
* The lightweight login uses Odoo's authentication (failed-login throttling
  included); with two-factor authentication it hands over to
  ``/web/login/totp``.
* With ``auth_session_guard`` the pages carry the idle timer and logging out
  closes the session in its register.

Development
===========

* ``controllers/``: pages and forms (URLs under ``/magazzino``):
  ``common.py`` the shared base (login check, rendering), ``main.py`` login,
  menu, inventory and transfers, ``document.py`` the document page and its
  forms.
* ``models/stock_picking.py``: reads and validation on the document;
  ``models/stock_picking_check.py``: the stock check of the rows (mixin
  ``stl.stock.picking.check.mixin``); ``models/stl_common.py``: shared
  formatting; ``models/stock_terminal_line.py``: rows read and inventory
  counts.
* ``views/terminal_templates.xml``: layout and lightweight pages without the
  web client; ``views/terminal_document_templates.xml``: the document page.
* Tests: ``odoo-bin -u stock_terminal_lite --test-tags /stock_terminal_lite``
  (model tests and HTTP flows with real form submissions).

Translations
============

Italian, French, Spanish and German are included (``i18n/``); pages follow
the user's language. After updating the module, reload them with
``odoo-bin -u stock_terminal_lite --i18n-overwrite`` or from
*Settings > Translations > Languages*.

Limitations
===========

* Lots, serial numbers and packages are not supported.
* Quantities are in the product's unit of measure: documents whose moves use
  another unit (for example a delivery in dozens of a product managed in
  units) are not read correctly by the terminal and must be processed from a
  computer.
* If the reservation of a document is cancelled and redone from a computer
  after units were read on the terminal, validation is blocked: the reads are
  cleared and the units must be read again.
* If validation requires other Odoo confirmations (for example quality
  checks), the document must be closed from a computer.
