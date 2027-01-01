# Changelog

All notable changes to `hr_leave_balance_adjustment`. Format:
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the manifest
(`18.0.x.y.z`). References in brackets are commits.

## [Unreleased]

First version, not yet released to production (manifest `18.0.1.0.0`).

### Added

- **Time Off Balances** tab on the employee form (full and public): balance table per
  time off type with allocation and overtime bank, list of entries (291ee50).
- **Update Balance** wizard with "Set balance to" and "Add or remove", date, reason and
  optional expiration; `hr.leave.balance.adjustment` history with balance before and
  after; _Time Off > Management > Balance Adjustments_ menu (291ee50).
- Access rights: employees see their own balances; the direct manager and the time off
  approver change those of the employees they manage; time off officers change all
  (291ee50).
- Quantity can be entered in days or hours, converted with the employee's working
  schedule; _Entered_ column in the history (6f8df31).
- **Deduction Factor** on time off types (e.g. time off 1.2, overtime recovery 0.87) and
  _Deduction_ line on the request (aeade5e).
- Per-employee **Bank Overtime Hours** option (paid overtime) (aeade5e).
- **Negative balances** through the separate "Negative balance" allocation, brought back
  to zero by later additions (fc3a5d9).
- **Transfer to another balance** operation with conversion factor and entered quantity,
  whole source balance or enough to clear the negative balance; linked entries and
  _Transfers_ filter (fc3a5d9).
- Translations: Italian, French, Spanish and German (`i18n/`).

### Changed

- Source texts (labels, messages, views, menus) are now in English, as Odoo expects; the
  Italian interface is unchanged through `i18n/it.po`. Documentation, comments and
  docstrings are in English.
- The stored balance name of an entry is written in the language of the employee's
  company, not in the language of the user who records it.
- Unit labels of the wizard are translatable (cb2cad5).
- Refactoring with no change in behaviour: conversions, allocation domains, precision
  constants, balance table in `models/balance_summary.py`, reduction and coverage of the
  negative balance, checks and preview split into functions, tests by scenario (283158b,
  1b94715, 0de79ec, 023a44c, 98e5fb9, 7ffa798, 17c1dfb, a5a8795, d2d66f2, e5e5cc7,
  5b74ce3, b624f05); `_qty_zero` and `_apply_to_allocations`.
- The allocation steps of an adjustment (find, reduce, cover the negative balance) are
  in the mixin `hr.leave.balance.allocation.mixin`
  (`models/hr_leave_balance_allocation.py`), so each file stays short; no change in
  behaviour (bc40fc6).
- Code comments (Summary / Parameters / Return, paragraphs).

### Fixed

- Entering hours on a balance in days rounded the quantity to 2 decimals (e.g. 1 hour =
  0.13 days instead of 0.125) (f44eda4).
- An allocation reduced to zero was detected with 4 decimals instead of 6 (7872d23).
- The Time Off Balances tab failed for employees with an expiring allocation: Odoo
  returns the expiration date already formatted (fd7bd9f).
- Reductions now leave pending time off requests covered and never take more than an
  allocation holds (future accrual included in the remaining) (fd7bd9f).
- Additions and negative bookings use only allocations already in effect at the entry
  date (fd7bd9f).
- Allocations managed by adjustments no longer consume the overtime bank on types marked
  overtime-deductible, so a transfer from the bank no longer takes the hours twice
  (fd7bd9f).

### Security

- The time off type must require an allocation and belong to the employee's company;
  time off officers change only the balances of the employees of their companies.
- Time off officers see only the entries of the employees of their companies (record
  rule); only time off administrators can change their own balances, as Odoo does for
  allocations (fd7bd9f).
