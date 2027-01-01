# Changelog

All notable changes to `stock_terminal_lite`. Format:
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Changed

- Structure, with no change in behaviour: the stock check of the rows in a mixin, the
  controller split into a shared base, the main pages and the document page, the
  document page template in its own file (d467047, c89e4f5).

### Fixed

- The "From" and "Location" labels of the document page were shown in English in every
  language after the templates were reformatted; their translations are back (cb7e9bb).

- Messages with two values use named placeholders
  (`%(product)s is not in %(document)s.`, `%(location)s is not inside %(parent)s.`), so
  a translation can put them in another order; the de, es, fr and it translations
  follow.
- "Fix" on a counted row answers 404 instead of a server error when the row id is
  missing or not a number.

### Added

- Translations: Italian, French, Spanish and German (`i18n/`). Pages, messages, document
  list labels and the `<html lang>` attribute follow the user's language.
- HTTP tests of the page flows with real form submissions: inventory, delivery with
  check and backorder, transfer with location change and difference, transfer
  cancellation (1897a99).

### Fixed

- Validation is blocked when the reservation was redone from a computer after units were
  read: the old reads are cleared and the operator reads the units again.
- A stock check now updates every read line of the same product and location, so a later
  difference is no longer hidden by an earlier "confirmed" result.
- A transfer line brought down to zero is removed without a red error.
- Scanned codes with `_` or `%` are matched literally (products, locations, documents).
- An empty scan on the new-transfer page, or an id that is not a number, no longer gives
  a server error.
- The "choose product" URL is encoded, so codes with `&`, `#` or `+` work.
- `nan` and `inf` are rejected as quantities.
- "Fix" on a counted inventory row writes on that row, also when it has a lot, package
  or owner.

### Changed

- Source texts are now in English, as Odoo expects; the Italian interface is unchanged
  through `i18n/it.po`. README, comments, docstrings and tests are in English. URLs stay
  in Italian.
- The page header is a separate template (`stock_terminal_lite.header`): Odoo does not
  translate templates starting with a doctype. The default page title comes from the
  controller.
- Refactoring with no change in behaviour: `_try`, `_scanned_product`, `_browse`,
  `_doc_url`, `_pending_domain`, `_clear_cursor`, `_doc_kind`, a single `_fmt`,
  `_stl_lines_for`, `_stl_check_open`, `_stl_check_message` (e2a4079, 0aceef8, 4545c5c,
  766887c, a600bef, eac22da, 3575363, 0a64efa, 405b1f7); `_fail` for an error message
  followed by a redirect.
- Code comments (Summary / Parameters / Return, paragraphs) (51ab53d).
- README: security and development sections.

## [18.0.1.0.0]

### Added

- Lightweight terminal pages: inventory, picking, receipts, internal transfers with
  continuous stock check, QR labels (6649c2c).
