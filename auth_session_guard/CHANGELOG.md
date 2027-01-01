# Changelog

All notable changes to `auth_session_guard`. Format:
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Added

- Translations: Italian, French, Spanish and German (`i18n/`). The browser timer
  receives its texts from the server (`texts` in the client configuration), so the
  warning and the _Continue_ button follow the user's language.
- Tests for the login (random token, IP, browser, terminal), for a session belonging to
  another user and for the stable token of sessions without a recorded login (011e012).

### Fixed

- The server allowed only 60 seconds over the browser timer: _Continue_ could find the
  session already expired. The tolerance is now 150 seconds (2803594).
- XML-RPC / JSON-RPC authentications were recorded as sessions and could close the
  browser sessions of the same IP (2803594).
- A session opened from `/web/login` that reaches the terminal pages uses the terminal
  timeout on the server and in the backend timer (2803594, 33dac10).
- Exemptions are read from all the user's companies (2803594).

### Security

- Deleting a session from the list now closes it, instead of recording it again at the
  next request (2803594, 33dac10).
- With two-factor authentication the password step alone no longer records a session nor
  closes the others through the limit per IP (33dac10).

### Changed

- Source texts (labels, messages, views, menus, scheduled action) are now in English, as
  Odoo expects; the Italian interface is unchanged through `i18n/it.po`. README,
  comments and docstrings are in English.
- Refactoring with no change in behaviour: closing values (`_guard_end_vals`), idle
  timeout rule (`_guard_expired_vals`), separate cursor (`_guard_apart`), request data
  (`_guard_request_info`), settings defaults from `DEFAULTS`, `goToLogout` in the
  browser timer (bdab2f8, fafcf93, fc125e2, e8ed1ab, 5a3f38f, 5efba81); session lookup
  by token (`_guard_find`).
- Code comments (Summary / Parameters / Return, paragraphs).
- OCA checks: the web client service is `session_guard_service.esm.js`; `idle_guard.js`
  stays plain ES5 (used by the terminal pages too) and is marked as such; a browser test
  checks that the web client loads the idle timer (c30a678).

## [18.0.1.0.0]

### Added

- Idle timeout in the open page and on the server, separate timeout for terminal pages,
  limit of sessions per user and IP address, exempt users, session list with manual
  closing, hourly cleanup (a238645).
