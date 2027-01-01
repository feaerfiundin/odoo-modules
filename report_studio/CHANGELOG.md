# Changelog

All notable changes to `report_studio`. Format:
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Security

- **Breaking:** free QWeb runs code on the server, so only system administrators
  (`base.group_system`) can edit it, as for the QWeb views of Odoo. Before, the Report
  Studio Administrator role was enough, which gave superuser rights to that role
  (e72baf9). Upgrade note: free QWeb versions saved before by other users stay active,
  check them.
- The same rule now covers every way in: the starting report field, the catalog of
  starting documents, the editor (read only QWeb text, Save and Preview disabled) and
  the activation of an old free QWeb version (da7aec2, 9956cad).

### Fixed

- Starting document keys with non ASCII digits or ids beyond the database range are
  rejected with a clear error instead of a server error (da7aec2, 9956cad).

### Changed

- Structure, with no change in behaviour: `rs.report` built from mixins, one file per
  part (2082c77, 53390ee); the compiler is the package `lib/compiler/` (24b4c61); the
  editor script and its templates split into modules, class mixins and one template per
  block type (14ea90b, dad14e2); the report views split by page (cf33ae5); functions
  over the complexity limits split (7400e48, 95c4bbe). The compiler output and the saved
  JSON are the same as before (compared on the test definitions and on random blocks).
- OCA checks: JavaScript modules renamed `*.esm.js`, eslint findings fixed, strings
  formatted with f-strings or `format` (6eaa2ef, d7efdac).
- Browser tests: the editor opens, every block of the palette is added and each drawn
  block is selected (5b2a1fa, 31519b3).
- Refactoring with no change in behaviour: editable check, print action, starting
  document key and the condition opening of the compiler in helpers (5824ee0, df6086d,
  11bd565).
- Code comments (Summary / Parameters / Return) in Python and JavaScript (1d76110,
  e121780).
- Known issues: free QWeb versions saved before the upgrade, preview of free QWeb
  reports not explained, tests needing _sale_.

## [18.0.0.7.0] and before

See the git history of the module: block based editor with versions, translations,
templates, reusable blocks, document layouts, export and import (049f06b and before).
