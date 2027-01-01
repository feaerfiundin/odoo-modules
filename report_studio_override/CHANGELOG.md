# Changelog

All notable changes to `report_studio_override`. Format:
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Fixed

- A new substitution without a Report Studio report showed the warning "rs.report()"
  (5e57470).
- Printing records with and without a company together used the substitution of the one
  company found: the records' company is used only when every record has the same one
  (5e57470).

### Changed

- Refactoring with no change in behaviour: records' company, deletion of the
  substitutions, hidden "(Odoo)" entries and their values in helpers (a5a36ce, ac2c6c7,
  db30c06).
- Code comments (Summary / Parameters / Return, paragraphs) (9ad2068).
- Known issues: "(Odoo)" entry by current company, invoice flag not removed, "(Odoo)"
  entry deleted by hand.

## [18.0.0.1.0]

### Added

- Report Studio reports printed in place of the standard Odoo reports, per company, with
  the "Name (Odoo)" Print menu entry, email templates, Send & Print and portal
  (5fba346).
