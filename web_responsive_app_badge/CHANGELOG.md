# Changelog

All notable changes to `web_responsive_app_badge`. Format:
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Added

- Translations: Italian, French, Spanish and German (`i18n/`), including the counter
  tooltip.
- Test for `post_init_hook` (0fc7fd9).

### Fixed

- New users whose home action comes from the context defaults or from _ir.default_, or
  with an explicit _Redirect to Home_ default, are no longer forced to the apps screen
  (9cb21ff, ebd3692).

### Changed

- Code comments: Summary / Parameters / Return headers and commented paragraphs.
- The counter tooltip ("N to read") is translatable; source texts, comments, tests and
  README are in English. The Italian interface is unchanged through `i18n/it.po`.
- Refactoring with no change in behaviour: counter split into `mailCounter` and
  `channelsCounter`, matching the two Odoo files it mirrors (3266df3); test imports
  (dcade2a).

## [18.0.1.0.0]

### Added

- Unread counter on the Discuss app icon and app icons screen after login (e00f3d6).
