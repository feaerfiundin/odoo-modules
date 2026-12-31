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
