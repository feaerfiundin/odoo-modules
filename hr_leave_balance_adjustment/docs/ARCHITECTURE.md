# Architecture of `hr_leave_balance_adjustment`

For maintainers of the module. Usage is described in `../README.rst`, changes in
`../CHANGELOG.md`.

## 1. Overview

The module keeps no balances of its own: **balances remain Odoo's**. Time off and leave
permissions are the sum of allocations (`hr.leave.allocation`) minus time off taken; the
overtime bank is `hr.employee.total_overtime` (Attendances). Each adjustment:

1. reads the balance with the standard APIs (`hr.leave.type.get_allocation_data`,
   `total_overtime`);
2. changes or creates **allocations flagged `balance_managed`**, or creates an extra
   hours adjustment (`hr.attendance.overtime`, `adjustment=True`);
3. records an `hr.leave.balance.adjustment` entry with balance before and after.

This way the rest of Odoo (time off requests, reports, expirations, accruals) sees
consistent balances without knowing about the module.

```
Employee form (Time Off Balances tab)
  └─ Update Balance ─► hr.leave.balance.adjust.wizard (preview, conversions)
                           └─ action_confirm
                                ├─ _apply_adjustment ──┬─ time off ─────► balance_managed allocations
                                │                      └─ overtime bank ─► hr.attendance.overtime (adjustment)
                                └─ _apply_transfer ─── 2 × _apply_adjustment, linked entries
                           ▼
                 hr.leave.balance.adjustment (history)
```

## 2. Dependencies

- `hr_holidays_attendance` (brings `hr_holidays`, `hr_attendance`, `hr`, `resource`).
- No external libraries, no scheduled actions, no controllers.

## 3. Structure

| Path                                    | Content                                                                                                                                                     |
| --------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `models/hr_leave_balance_adjustment.py` | Entry model and logic: access rights, balance reading, conversions, recording, allocations, transfers                                                       |
| `models/balance_summary.py`             | Abstract mixin `hr.leave.balance.summary.mixin`: HTML balance table, `_unit_label`, `_fmt`, `PREC`                                                          |
| `models/hr_employee.py`                 | Mixin `hr.leave.balance.mixin` (computed fields of the tab) on `hr.employee` and `hr.employee.public`; `overtime_bank` option and overtime bank computation |
| `models/hr_leave_allocation.py`         | `balance_managed` field and extended `duration_check` constraint                                                                                            |
| `models/hr_leave_type.py`               | `deduction_factor` field                                                                                                                                    |
| `models/hr_leave.py`                    | Factor applied to the duration of time off; _Deduction_ note                                                                                                |
| `wizards/`                              | _Update Balance_ wizard                                                                                                                                     |
| `views/hr_employee_views.xml`           | Tab on both employee forms, entry list and menu, fields on type and request                                                                                 |
| `security/`                             | Model access rights and entry visibility rules                                                                                                              |
| `i18n/`                                 | Translation template (`.pot`) and `it`, `fr`, `es`, `de` translations                                                                                       |
| `tests/test_balance_adjustment.py`      | 11 tests (see §7)                                                                                                                                           |

## 4. Models and fields

### `hr.leave.balance.adjustment` (new)

Read-only entry for users: it is only created from code (`sudo`) after the checks.

| Field                                        | Meaning                                                          |
| -------------------------------------------- | ---------------------------------------------------------------- |
| `employee_id`, `date`, `reason`, `user_id`   | Who, when, why, recorded by                                      |
| `kind`                                       | `leave` (time off) or `overtime` (overtime bank)                 |
| `leave_type_id`, `unit`                      | Time off type and balance unit (`day`/`hour`)                    |
| `quantity`                                   | Change in the balance unit (4 decimals shown, 6 computed)        |
| `entered`                                    | Value entered by the user with its unit (e.g. "1 day")           |
| `balance_before`, `balance_after`, `date_to` | Balance before and after, expiration of the added amount         |
| `allocation_ids`, `overtime_id`              | Odoo records touched                                             |
| `balance_name`                               | Balance name, stored for grouping, in the company language (D10) |
| `transfer_id`                                | The other entry of the same transfer                             |

### Extensions

- `hr.leave.allocation.balance_managed`: allocation managed by the module. Names used
  (translated): "Balance and adjustments", "Balance expiring on dd/mm/yyyy", "Negative
  balance".
- `hr.leave.type.deduction_factor` (default 1, > 0).
- `hr.employee.overtime_bank` (default true, tracked, group `hr.group_hr_user`).
- `hr.employee` / `hr.employee.public`: `leave_balance_visible`,
  `leave_balance_can_edit`, `leave_balance_html`, `leave_balance_adjustment_ids` (not
  stored, depend on `uid`).

## 5. Flows

### Adjustment (`_apply_adjustment`)

1. `_check_request`: access rights (`_can_manage`), reason, type.
2. Current balance with `_current_balance`; change = quantity (`add`) or quantity −
   balance (`set`), rounded to `QTY_PREC` (6).
3. `_check_delta`: non-zero change at 2 decimals, expiration only for additions and not
   before the date.
4. Overtime bank: creates `hr.attendance.overtime` with `adjustment=True` and `duration`
   = change.
5. Time off: `_add_to_allocations` or `_take_from_allocations` (below).
6. Creates the entry and reads the balance again for `balance_after`.

### Addition (`_add_to_allocations`)

1. Without expiration: `_cover_negative` brings the "Negative balance" allocations
   already in effect at the date back towards zero; an allocation that reaches zero is
   refused.
2. The rest goes to the positive managed allocation with the same expiration already in
   effect at the date (or to a new one, `_create_managed_allocation`, approved
   immediately).
3. Managed allocations skip `hr_holidays_attendance`'s overtime deduction on types
   marked overtime-deductible: the overtime side of a transfer has its own entry.

### Reduction (`_take_from_allocations`)

1. Order (`_reduction_order`): managed allocations with expiration (those expiring first
   come first), managed allocations without expiration, most recent accrual allocations.
   Regular allocations created by hand in Odoo are not touched.
2. From each one at most the **remaining amount not taken nor requested** is taken
   (Odoo's `_get_consumed_leaves`, `virtual_remaining_leaves`), and never more than the
   allocation holds (the remaining may include future accrual); a regular allocation
   that reaches zero is refused.
3. Any shortfall goes into the "Negative balance" already in effect at the date
   (`_book_negative`).

### Transfer (`_apply_transfer`)

Two `_apply_adjustment` calls in `add` mode (−source, +destination) in the same
transaction; quantities arrive already converted by the wizard (unit of each balance and
conversion factor). The entries point to each other through `transfer_id`.

### Deduction factor (`hr.leave._get_durations`)

After the standard computation (days rounded up for types in days), the days and hours
of each time off are multiplied by `deduction_factor`. Since `number_of_days` and
`number_of_hours` are the basis of allocations, balances and the overtime bank deduction
(`hr_holidays_attendance` uses `number_of_hours`), the factor applies everywhere with no
other changes.

### Paid overtime (`hr.employee._compute_total_overtime`)

For employees with `overtime_bank` disabled the balance is the sum of adjustments only
(`adjustment=True`), which include the module's adjustments and recovery deductions.

## 6. Decisions

| #   | Decision                                                                                        | Reason                                                                                                                                                                                          | Rejected alternative                                                                            |
| --- | ----------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| D1  | Adjustments as standard allocations and extra hours adjustments                                 | The rest of Odoo sees consistent balances with no changes                                                                                                                                       | A parallel balance in the module: to be synchronised with every request                         |
| D2  | Negative balance in a separate allocation with a negative value                                 | Positive allocations stay ≥ taken, so Odoo's check "You cannot reduce the duration below the duration of leaves already taken" is not triggered                                                 | Reducing allocations below what was taken: Odoo forbids it if the type does not allow negatives |
| D3  | SQL constraint `duration_check` redefined with `OR balance_managed`                             | Odoo forbids `regular` allocations ≤ 0                                                                                                                                                          | `accrual` allocations (not limited by the constraint): would need a dummy accrual plan          |
| D4  | Allocation writes as the system user (`_allocation_model`)                                      | `hr_holidays_attendance` forbids, even with `sudo`, changing the duration of an approved allocation to anyone who is not a time off officer; access rights are already checked by `_can_manage` | Giving direct managers the time off officer group: too many rights                              |
| D5  | Wizard linked to `hr.employee.public`                                                           | Managers without HR access rights cannot read `hr.employee`                                                                                                                                     | Hidden field on `hr.employee`: the client still reads its name                                  |
| D6  | Tab fields with `depends_context("uid")`                                                        | Without it, the value computed for one user stayed in cache for another                                                                                                                         | —                                                                                               |
| D7  | Factor applied in `_get_durations`, not retroactive                                             | One change covers balances, allocations and overtime bank; recomputing the past would change balances already communicated                                                                      | Factor applied when reading balances                                                            |
| D8  | Precision: 6 decimals in computations (`QTY_PREC`), 2 to display and compare (`PREC`)           | 1 hour on a balance in days = 0.125; Odoo rounds balances to 2                                                                                                                                  | —                                                                                               |
| D9  | Entries cannot be edited or deleted                                                             | The history must stay reliable; corrections are made with a new entry                                                                                                                           | —                                                                                               |
| D10 | Source texts in English, translations in `i18n/`; stored `balance_name` in the company language | Odoo requires English source texts to translate them; a stored value can only have one language, and the company language is the same for every user                                            | `balance_name` not stored: grouping by balance would no longer be possible                      |

## 7. Verification

Tests in `tests/test_balance_adjustment.py` (`post_install`), 11 out of 11 passing:

| Test                                 | Covers                                                                                                           |
| ------------------------------------ | ---------------------------------------------------------------------------------------------------------------- |
| `test_set_add_and_history`           | Set/add, days and hours, history, zero change, negative and coverage                                             |
| `test_expiring_quota_consumed_first` | Allocations with expiration are reduced first                                                                    |
| `test_reduce_with_taken_leaves`      | Reduction with time off taken, negative without going below what was taken                                       |
| `test_negative_initial_and_transfer` | Negative initial balance, "clear the negative" and "whole balance" transfers with factor, negative overtime bank |
| `test_overtime_bank`                 | Overtime bank adjustments                                                                                        |
| `test_employee_sees_only_own`        | Visibility for the employee and colleagues                                                                       |
| `test_manager_edits_collaborator`    | Manager without HR access rights, from the public employee form                                                  |
| `test_wizard_unit_conversion`        | Days/hours conversion and 6-decimal precision                                                                    |
| `test_factor_on_days`                | Factor 1.2 on days and _Deduction_ note                                                                          |
| `test_factor_on_overtime_recovery`   | Factor 0.87 on a recovery from the overtime bank                                                                 |
| `test_paid_overtime_not_banked`      | Paid overtime excluded from the overtime bank                                                                    |

Running them (Odoo 18, database with `hr_holidays_attendance` already installed):

```bash
odoo-bin -c <conf> -d <test_db> -i hr_leave_balance_adjustment --stop-after-init
odoo-bin -c <conf> -d <test_db> -u hr_leave_balance_adjustment \
    --test-tags /hr_leave_balance_adjustment --stop-after-init --http-port=<free port>
```

On a new database install the modules first and then run the tests with `-u`: with `-i`
and `--test-tags` together the `web` tests run too, and they require `website`.

The wizard is tested with `Form` (simulated client behaviour); the visual layout must be
checked by hand in the browser.

### Translations

The template is exported from a database with the module installed:

```bash
odoo-bin -c <conf> -d <test_db> --i18n-export=i18n/hr_leave_balance_adjustment.pot \
    --modules=hr_leave_balance_adjustment --stop-after-init
```

When source texts change, export the template again and update the `.po` files (for
example with `msgmerge`, or by loading them in Odoo and exporting each language); all
116 entries are translated in each language. To check them, load the languages on a test
database (`--load-language=it_IT,fr_FR,es_ES,de_DE`).

## 8. Limitations and technical debt

- Factor not retroactive (D7).
- The tab is defined twice in the views (full and public employee form): Odoo does not
  allow sharing view fragments between different models.
- Managed allocations appear as written by the system user (D4); the actual author is in
  the entry.
- `_fmt` always formats numbers with a decimal comma, whatever the user's language.
- Stored `balance_name` in the company language (D10): users with another language see
  it in the company language when grouping.
- Manifest version still `18.0.1.0.0`: to be increased at the first release.
