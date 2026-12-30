# Changelog

All notable changes to `auth_session_guard`.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Added
- Translations: Italian, French, Spanish and German (`i18n/`). The browser timer receives its
  texts from the server (`texts` in the client configuration), so the warning and the
  *Continue* button follow the user's language.
- Tests for the login (random token, IP, browser, terminal), for a session belonging to another
  user and for the stable token of sessions without a recorded login (011e012).

### Changed
- Source texts (labels, messages, views, menus, scheduled action) are now in English, as Odoo
  expects; the Italian interface is unchanged through `i18n/it.po`. README, comments and
  docstrings are in English.
- Refactoring with no change in behaviour: closing values (`_guard_end_vals`), idle timeout rule
  (`_guard_expired_vals`), separate cursor (`_guard_apart`), request data
  (`_guard_request_info`), settings defaults from `DEFAULTS`, `goToLogout` in the browser timer
  (bdab2f8, fafcf93, fc125e2, e8ed1ab, 5a3f38f, 5efba81).

## [18.0.1.0.0]

### Added
- Idle timeout in the open page and on the server, separate timeout for terminal pages, limit of
  sessions per user and IP address, exempt users, session list with manual closing, hourly
  cleanup (a238645).
