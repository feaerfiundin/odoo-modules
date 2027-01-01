# Changelog

All notable changes to `openmes_connector`. The guide is in [README.rst](README.rst).
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the
manifest (`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Changed

- Refactoring with no change in behaviour: the message of a sync log from its errors
  (`openmes.sync.log._errors_message`), the failed log of one error
  (`openmes.sync.log._failed`, used by lines, stock documents and stock) and the payload
  fields common to both work order sources (`_openmes_base_payload`) (6041dfe, 1001cdd,
  92685c9).
- Code comments: Summary / Parameters / Return docstrings on models, controller,
  migrations and test helpers (4acee60).
- README: structure of the module and how to run the tests.

### Security

- Reviewed with no change needed: the API key and the webhook secret are readable by
  system administrators only, webhook deliveries are checked with an HMAC signature
  (`compare_digest`), a timestamp tolerance, replay protection and a size limit, secrets
  never reach the logs, and the buttons that call OpenMES check the user's rights.

## [18.0.1.4.4]

Version in the manifest before this changelog was started; see the git history.
