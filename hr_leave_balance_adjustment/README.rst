============================
HR Leave Balance Adjustment
============================

A **Time Off Balances** tab on the employee form to view and correct time off,
leave permission and overtime bank balances without editing Odoo's individual
allocations. Every correction is kept in a history with reason, date, user and
balance before and after.

Odoo 18 Community. Depends on ``hr_holidays_attendance`` (Time Off +
Attendances). Technical documentation in ``docs/ARCHITECTURE.md``, changes in
``CHANGELOG.md``.

Installation
============

#. Make the ``hr_holidays``, ``hr_attendance`` and ``hr_holidays_attendance``
   sources available and put the module in the ``addons_path``.
#. Install **HR Leave Balance Adjustment** from *Apps* (or
   ``odoo-bin -i hr_leave_balance_adjustment``).

It creates no scheduled actions and no initial data.

Translations are included for Italian, French, Spanish and German
(``i18n/``). They are loaded with the language; after an update of the
module, use *Settings > Translations > Languages > Update* or
``odoo-bin -u hr_leave_balance_adjustment --i18n-overwrite``.

Configuration
=============

Time off types
--------------

In *Time Off > Configuration > Time Off Types*:

* **Unit** (standard): days for time off, hours for leave permissions and
  overtime recovery. The tab and the adjustments use the unit of the type.
* **Deduction Factor** (new, default 1): how much each *working* day or hour
  of time off deducts. Examples: 1.2 if the contract counts each day of time
  off as 1.2; 0.87 for an overtime recovery that deducts less than one hour
  from the overtime bank for each hour of absence. The time off request shows
  a *Deduction* line (e.g. "5 working days × 1.2").
* **Allow negative cap** (standard): only needed if the employee must be able
  to *request* time off beyond the balance. The module's adjustments can make
  a balance negative even without it.

Employees
---------

On the *Time Off Balances* tab (visible to the HR office):

* **Bank Overtime Hours** (enabled by default). When disabled, overtime stays
  in attendances, to be paid, but does not go into the overtime bank, which
  then contains only manual adjustments.

Usage
=====

Time Off Balances tab
---------------------

On the employee form, **Time Off Balances** tab:

* balance table: for each type with allocation, allocated, taken, requested,
  remaining (in red when negative) and next expiration; the **Overtime Bank**
  is at the bottom;
* list of **Entries** (the recorded adjustments);
* **Update Balance** button for users who can edit.

Update Balance
--------------

Three operations:

**Set balance to**
  The balance becomes the entered value; the difference is recorded. Used for
  initial balances (from the payslip) and to align a balance.

**Add or remove**
  Positive or negative change. An **expiration** date can be set for
  additions (e.g. amounts left from previous years): that amount is used
  first and cleared by Odoo when it expires.

**Transfer to another balance**
  Takes from one balance and adds to another in a single operation (e.g. from
  the overtime bank to compensatory time off), with a **conversion factor**
  (default 1) and three ways to set the quantity: the entered one, *whole
  source balance*, *enough to clear the destination's negative balance*. The
  two entries stay linked.

In all operations:

* the quantity is entered in **days** or **hours**; if it differs from the
  balance unit, it is converted with the daily hours of the employee's
  working schedule (e.g. 8);
* the dialog shows the current balance and the balance after (of the
  destination too) and warns when a balance becomes negative;
* date and **reason** are required.

Negative balances
-----------------

A reduction larger than the balance makes it negative: the shortfall goes
into a separate **"Negative balance"** allocation, which later additions bring
back to zero first. Amounts already used by time off taken or requested are
not touched. The overtime bank can go negative too.

History
-------

*Time Off > Management > Balance Adjustments* (time off officers): all
entries, grouped by employee or balance, with the *Transfers* filter. Each
entry shows the entered value (e.g. "1 day"), the change in the balance unit,
balance before and after, reason and user. Entries cannot be edited or
deleted: a mistake is corrected with a new entry.

Access rights
=============

* **The employee** sees their own balances and entries (also from the public
  employee form), cannot change them and does not see those of colleagues.
* **The direct manager and the time off approver** of the employee see and
  change the balances of the employees they manage, even without HR access
  rights.
* **Time off officers and administrators** see and change the balances of
  the employees of their companies.
* Like Odoo for allocations, only **time off administrators** can change their
  own balances; the others (also when they are their own approver) only see
  them.
* The time off type must require an allocation and belong to the employee's
  company.

The *Bank Overtime Hours* option can only be changed by the HR office.

Known limitations
=================

* The deduction factor applies to new requests and to those whose dates are
  changed: time off already recorded is not recomputed.
* Odoo shows balances with 2 decimals; quantities are stored with 6. "Set
  balance to" starts from the balance at 2 decimals, so on day balances with
  hours a difference of a few thousandths can remain.
* Reductions do not touch the regular allocations created by hand in Odoo:
  what they cannot take goes into the "Negative balance", which has no
  expiration.
* Re-enabling *Bank Overtime Hours* also brings past overtime back into the
  balance.
* Allocations created by the module appear as changed by the system user
  (OdooBot): the actual author is in the adjustment history.
* Numbers in the balance table, in the *Deduction* line and in the dialog
  notes always use a decimal comma (e.g. "2,5"), whatever the language.
* The balance name stored on each entry (used to group them) is written in
  the language of the employee's company.

Development
===========

* ``models/hr_leave_balance_adjustment.py``: the adjustment entry and its
  checks; ``models/hr_leave_balance_allocation.py``: the allocation steps
  (mixin ``hr.leave.balance.allocation.mixin``); ``models/balance_summary.py``:
  the balance table and the quantity precision.
* Tests: ``odoo-bin -u hr_leave_balance_adjustment --test-tags
  /hr_leave_balance_adjustment``.

License
=======

AGPL-3 (see ``LICENSE``).
