# Changelog

All notable changes to `hr_attendance_auto_checkout_shift_end`. Format:
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Fixed

- Overtime of days without shift on DST change days: the day now runs between the local
  midnights (23 or 25 hours). Before, the window started at the day start given by Odoo,
  which keeps the UTC offset of the badge, and lasted 24 hours: in March a Saturday
  evening attendance was counted on Sunday too (631681e).

### Changed

- Refactoring with no change in behaviour: tolerance anomaly, attendance state,
  tolerance snapping and the rounding of days without shift in helpers (0068321,
  40b25e9, 4cc6800).
- Code comments (Summary / Parameters / Return, paragraphs) (a850d53).
- README: DST rule, structure, known issue of Odoo on the October DST change.

## [18.0.1.3.0]

### Added

- Check-out at shift end, forgotten break check-out, double badge, check-out on a later
  day, check-out after the automatic check-out, anomalies to check with activities,
  overtime and lateness steps (ef54471).
