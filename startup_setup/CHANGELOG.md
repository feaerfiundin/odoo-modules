# Changelog

All notable changes to `startup_setup`. Format:
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Fixed

- Odoo modules are recognized also when the addons path goes through symbolic links, and
  in a source checkout (`<root>/addons`) (539cae4, 34623de).
- Searching steps by state with a single value or `False` (539cae4).
- Plan counters follow the order of the steps too (539cae4).
- A listed module keeps its own area when an earlier listed module depends on it
  (34623de).
- Only the steps installed by an operation get an install date, not the modules
  installed before (34623de).
- A guide whose XML ID names a record of the wrong kind gives a clear error instead of a
  traceback (34623de).
- `## Area:` headers are recognized in any case (34623de).

### Changed

- Refactoring with no change in behaviour: form action, plan counters, pending steps and
  configuration records in helpers (5ef0569, 4d0d352, 9d27413).
- Code comments (Summary / Parameters / Return) (1cf85cb).

### Added

- Tests: import of the file, dependency order, states, guides and error cases (92e4f32).
- README and CHANGELOG.

## [18.0.1.0.0]

### Added

- Guided install and configuration of the modules of a module list.
