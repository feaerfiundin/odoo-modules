# Changelog

All notable changes to `openmes_costing`. The guide is in
[tools/openmes_costing/README.md](../tools/openmes_costing/README.md). Format:
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Security

- _Recompute all costs_ (`action_recompute_all`) is allowed to system administrators and
  manufacturing managers only: before, any manufacturing user could call it by RPC,
  since they can read the settings (8b4a893).

### Fixed

- Replaced proposals lose their to-do; a refreshed proposal gets a to-do with the new
  figures, only when they change (8b4a893, 0e59fad).
- On approval the change in percent is computed again from the cost read at that moment
  (8b4a893).
- The main driver of an anomaly below the median is the component that fell most
  (8b4a893).
- Duplicate proposals replaced by a newer one say so in their reason (0e59fad).

### Changed

- Refactoring with no change in behaviour: creation of the updates, the anomaly
  condition of the analysis view and the current cost in helpers (6e8d0d6, 0988893,
  32a2f9d).
- Code comments (Summary / Parameters / Return, paragraphs) (2b49f87).
- README: security, tests without the Docker stack.

## [18.0.1.0.0]

### Added

- Median and mean cost per product from the OpenMES settlements, automatic updates and
  proposals, push to OpenMES, cost analysis and anomalies.
