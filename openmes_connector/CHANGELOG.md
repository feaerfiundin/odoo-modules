# Changelog

All notable changes to `openmes_connector`. The guide is in [README.rst](README.rst).
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the
manifest (`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

### Changed

- **Change of behaviour** (18.0.1.5.0): the module no longer commits the transaction
  (`cr.commit()`, which OCA does not allow). Booking and acknowledging the stock
  documents are two steps: the runs (cron, **Retry**, **Acknowledge Without Booking**,
  the settings button, the stock sync and the webhook) only book and trigger the new
  scheduled action _OpenMES: acknowledge stock documents_, which Odoo starts after the
  commit, so an acknowledgement is still never sent for a booking that could be rolled
  back. The buttons now say that OpenMES receives the acknowledgements in a moment,
  instead of reporting them; the outcome is on each document and in a sync log entry of
  its own. The stock sync and the webhook events no longer commit each company or each
  event: each one runs in a savepoint and the cron framework commits the batch.

- Refactoring with no change in behaviour: the message of a sync log from its errors
  (`openmes.sync.log._errors_message`), the failed log of one error
  (`openmes.sync.log._failed`, used by lines, stock documents and stock) and the payload
  fields common to both work order sources (`_openmes_base_payload`) (6041dfe, 1001cdd,
  92685c9).
- Code comments: Summary / Parameters / Return docstrings on models, controller,
  migrations and test helpers (4acee60).
- README: structure of the module and how to run the tests.
- Structure, with no change in behaviour: every model is declared once and its features
  are abstract mixins, one file per feature, listed in its `_inherit` in the order that
  keeps the overrides chained as before; no file is longer than 550 lines
  (openmes_cancellation.py, openmes_work_order.py, openmes_stock_document.py,
  openmes_sync.py, res_config_settings.py and mrp_production.py were split). Constants
  shared by several files are in `models/common.py` and the `*_common.py` files. Other
  modules that patch or extend methods by class should look them up in the new files.
- Tests no longer depend on the state of the crons of the database: the common setup
  switches the crons of the module on.

### Fixed

- OpenMES answers that do not follow the documented shape are errors for the user, no
  longer a Python error in the cron or the button: a 422 whose `errors` is a list or
  whose field errors are one string, import counters that are not numbers (read as 0),
  and an export that returns the same page cursor again (it would be read for ever).
- Sending: a row of the import report whose id is not a number fails only that work
  order (sent again later) instead of losing the results of the whole batch; a
  cancellation answer with such ids, or with an unknown result, changes nothing and
  counts an attempt, so the cron stops asking after the usual number of attempts instead
  of asking for ever (**Send** asks again).
- Status and change-request pull: a row with values of the wrong type (a quantity or an
  id that is not a number, an order number that is not text) is logged and skipped.
  Before, it rolled back the whole pull of the company at every run, and the statuses of
  that company stopped updating until the row left the feed.
- Stock documents: a line quantity `nan` or `inf` is kept as an invalid quantity (the
  document says it is not a number) instead of being stored and failing the booking with
  an unexpected error.
- Cancellation: a hold answered in a shape OpenMES does not document (a work order that
  is not an object, an id that is not a number) stops the cancellation and releases the
  orders held so far. Before, it raised a Python error and those orders stayed on hold
  in OpenMES.
- The override of the sending cron returns the result of `super()`.
- Translations: no f-strings inside `_()`, which made Odoo's `.pot` export skip the
  whole file.

### Upgrade

- 18.0.1.5.0: the update (`-u openmes_connector`) creates the scheduled action _OpenMES:
  acknowledge stock documents_; documents left _Booked_ by the previous version are
  acknowledged by its first run.
- 18.0.1.5.0: update `openmes_connector` itself (`-u openmes_connector`, or with the
  modules that depend on it): the new mixin models must be registered before a dependent
  module such as `openmes_costing` is updated, otherwise loading fails on
  `ir_model_inherit`.

### Security

- Reviewed with no change needed: the API key and the webhook secret are readable by
  system administrators only, webhook deliveries are checked with an HMAC signature
  (`compare_digest`), a timestamp tolerance, replay protection and a size limit, secrets
  never reach the logs, and the buttons that call OpenMES check the user's rights.

## [18.0.1.4.4]

Version in the manifest before this changelog was started; see the git history.
