from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare, float_is_zero, float_round

from .balance_summary import PREC, _fmt

# Decimals for quantity calculations: 1 hour on a balance in days is 0.125 days
QTY_PREC = 6


def _qty_zero(qty):
    """
    Summary: Whether a quantity is zero at QTY_PREC decimals
    Parameters: qty - quantity in days or hours
    Return: Boolean
    """
    return float_is_zero(qty, precision_digits=QTY_PREC)


class HrLeaveBalanceAdjustment(models.Model):
    """Entry on an employee's time off, leave permission or overtime bank balance."""

    _name = "hr.leave.balance.adjustment"
    _inherit = ["hr.leave.balance.summary.mixin"]
    _description = "Time Off Balance Adjustment"
    _order = "date desc, id desc"

    employee_id = fields.Many2one(
        "hr.employee",
        "Employee",
        required=True,
        index=True,
        ondelete="cascade",
        readonly=True,
    )
    kind = fields.Selection(
        [("leave", "Time Off"), ("overtime", "Overtime Bank")],
        "Balance",
        required=True,
        readonly=True,
    )
    leave_type_id = fields.Many2one("hr.leave.type", "Type", readonly=True)
    unit = fields.Selection([("day", "days"), ("hour", "hours")], readonly=True)
    date = fields.Date(required=True, readonly=True, default=fields.Date.context_today)
    quantity = fields.Float("Change", digits=(16, 4), readonly=True)
    entered = fields.Char(
        readonly=True, help="Value entered in the adjustment, with its unit."
    )
    balance_before = fields.Float(digits=(16, PREC), readonly=True)
    balance_after = fields.Float(digits=(16, PREC), readonly=True)
    date_to = fields.Date("Expiration", readonly=True)
    reason = fields.Char(required=True, readonly=True)
    user_id = fields.Many2one(
        "res.users", "Recorded By", readonly=True, default=lambda self: self.env.user
    )
    allocation_ids = fields.Many2many(
        "hr.leave.allocation", string="Allocations", readonly=True
    )
    overtime_id = fields.Many2one(
        "hr.attendance.overtime", "Extra Hours Adjustment", readonly=True
    )
    balance_name = fields.Char(
        "Balance Of", compute="_compute_balance_name", store=True
    )
    transfer_id = fields.Many2one(
        "hr.leave.balance.adjustment",
        "Linked Transfer",
        readonly=True,
        help="The other entry of the same transfer.",
    )

    @api.depends("kind", "leave_type_id", "employee_id")
    def _compute_balance_name(self):
        """
        Summary: Name of the balance ("Overtime Bank" or the time off type), stored in
                 the company language, not in the language of whoever records the entry
        """
        # Stored value: use the company language, not the language of whoever records
        # it.
        for rec in self:
            lang = rec.employee_id.sudo().company_id.partner_id.lang or self.env.lang
            rec_lang = rec.with_context(lang=lang)
            rec.balance_name = rec_lang._balance_label(
                rec.kind, rec.leave_type_id.with_context(lang=lang)
            )

    # ------------------------------------------------------------------
    # Access rights
    # ------------------------------------------------------------------
    @api.model
    def _can_manage(self, employee):
        """
        Summary: Whether the current user can change the employee's balances: time off
                 officers and administrators of the employee's company, the direct
                 manager or the time off approver. Like Odoo, only time off
                 administrators can change their own balances
        Parameters: employee - hr.employee
        Return: Boolean
        """
        user = self.env.user
        emp = employee.sudo()
        # like Odoo: only time off administrators can change their own balances
        if emp.user_id == user and not user.has_group(
            "hr_holidays.group_hr_holidays_manager"
        ):
            return False
        if user.has_group("hr_holidays.group_hr_holidays_user"):
            # officers only within the companies they can access
            return not emp.company_id or emp.company_id in user.company_ids
        return user in (emp.leave_manager_id | emp.parent_id.user_id)

    @api.model
    def _can_view(self, employee):
        """
        Summary: Whether the current user can see the employee's balances: who can
                 change them, and the employee themselves
        Parameters: employee - hr.employee
        Return: Boolean
        """
        return self._can_manage(employee) or employee.sudo().user_id == self.env.user

    # ------------------------------------------------------------------
    # Units and conversions
    # ------------------------------------------------------------------
    @api.model
    def _balance_unit(self, kind, leave_type):
        """
        Summary: Unit of a balance: 'hour' for the overtime bank and types in hours,
                 otherwise 'day'
        Parameters: kind       - "leave" or "overtime"
                    leave_type - hr.leave.type, ignored for the overtime bank
        Return: String, 'day' or 'hour'
        """
        return (
            "hour" if kind == "overtime" or leave_type.request_unit == "hour" else "day"
        )

    @api.model
    def _hours_per_day(self, employee, date):
        """
        Summary: Daily hours of the employee's working schedule (8 if they cannot be
                 determined)
        Parameters: employee - hr.employee, possibly empty
                    date     - date of the schedule
        Return: Float, hours
        """
        return (employee.sudo()._get_hours_per_day(date) if employee else 0.0) or 8.0

    @api.model
    def _convert(self, qty, from_unit, to_unit, hours_per_day):
        """
        Summary: Convert a quantity between days and hours
        Parameters: qty           - quantity in from_unit
                    from_unit     - 'day' or 'hour'
                    to_unit       - 'day' or 'hour'
                    hours_per_day - hours of a working day
        Return: Float, the quantity in to_unit
        """
        if from_unit == to_unit:
            return qty
        return qty * hours_per_day if from_unit == "day" else qty / hours_per_day

    # ------------------------------------------------------------------
    # Balances
    # ------------------------------------------------------------------
    @api.model
    def _leave_types(self, employee):
        """
        Summary: Time off types whose balance can be adjusted for the employee: those
                 that require an allocation, shared or of the employee's company
        Parameters: employee - hr.employee
        Return: hr.leave.type (sudo)
        """
        company = employee.sudo().company_id
        return (
            self.env["hr.leave.type"]
            .sudo()
            .search(
                [
                    ("requires_allocation", "=", "yes"),
                    ("company_id", "in", [False, company.id]),
                ]
            )
        )

    @api.model
    def _leave_data(self, employee, leave_types, date=None):
        """
        Summary: Allocation data of Odoo (get_allocation_data) for each type, at the
                 date
        Parameters: employee    - hr.employee
                    leave_types - hr.leave.type
                    date        - reference date, default today
        Return: Dict {type: data dict}, empty data for types without allocations
        """
        emp = employee.sudo()
        if not leave_types:
            return {}
        data = leave_types.sudo().get_allocation_data(
            emp, date or fields.Date.context_today(self)
        )
        by_id = {item[3]: item[1] for item in data.get(emp, [])}
        return {lt: by_id.get(lt.id, {}) for lt in leave_types}

    @api.model
    def _current_balance(self, employee, kind, leave_type=None, date=None):
        """
        Summary: Current balance: overtime bank in hours, or remaining of the type in
                 its unit
        Parameters: employee   - hr.employee
                    kind       - "leave" or "overtime"
                    leave_type - hr.leave.type for "leave"
                    date       - reference date, default today
        Return: Float, the balance (Odoo rounds it to 2 decimals)
        """
        if kind == "overtime":
            return employee.sudo().total_overtime
        info = self._leave_data(employee, leave_type, date).get(leave_type.sudo(), {})
        return info.get("remaining_leaves", 0.0)

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------
    def _check_request(self, employee, kind, reason, leave_type):
        """
        Summary: Checks on the adjustment data, before reading the balance: access
                 rights, reason, time off type allowed for the employee. Raise
                 AccessError or UserError
        Parameters: employee   - hr.employee
                    kind       - "leave" or "overtime"
                    reason     - text of the reason
                    leave_type - hr.leave.type for "leave"
        """
        if not self._can_manage(employee):
            raise AccessError(
                _("You cannot change the balances of %s.", employee.sudo().name)
            )
        if not (reason or "").strip():
            raise UserError(_("Please enter the reason for the adjustment."))
        if kind == "leave" and not leave_type:
            raise UserError(_("Please choose the time off type."))
        if kind == "leave" and leave_type.sudo() not in self._leave_types(employee):
            raise UserError(
                _(
                    "The time off type %s cannot be adjusted for this employee.",
                    leave_type.sudo().name,
                )
            )

    def _check_delta(self, delta, before, date, date_to):
        """
        Summary: Checks on the computed change and on the expiration date. Raise
                 UserError for a zero change, an expiration on a reduction or before the
                 date
        Parameters: delta   - change in the balance unit
                    before  - balance before the change
                    date    - date of the entry
                    date_to - expiration date, or None
        """
        if float_is_zero(delta, precision_digits=PREC):
            raise UserError(
                _("The balance is already %s: nothing to change.", _fmt(before))
            )
        if date_to and delta < 0:
            raise UserError(_("An expiration date can only be set when adding."))
        if date_to and date_to < date:
            raise UserError(_("The expiration date must be after the date."))

    @api.model
    def _apply_adjustment(
        self,
        employee,
        kind,
        quantity,
        reason,
        mode="add",
        leave_type=None,
        date=None,
        date_to=None,
        entered=None,
    ):
        """
        Summary: Apply an entry: on the overtime bank an extra hours adjustment, on a
                 time off type additions to or reductions of the allocations. Records
                 the entry with the balance before and after
        Parameters: employee   - hr.employee
                    kind       - "leave" or "overtime"
                    quantity   - change ('add') or new balance ('set'), in the balance
                                 unit
                    reason     - text of the reason
                    mode       - 'add' (+/-) or 'set' (new balance)
                    leave_type - hr.leave.type for "leave"
                    date       - date of the entry, default today
                    date_to    - expiration date of an addition, or None
                    entered    - value as typed by the user (e.g. "1 day"), for the
                                 history
        Return: The hr.leave.balance.adjustment created
        """
        # Checks, then the change from the current balance
        self._check_request(employee, kind, reason, leave_type)
        date = date or fields.Date.context_today(self)
        before = self._current_balance(employee, kind, leave_type, date)
        delta = float_round(
            quantity - before if mode == "set" else quantity, precision_digits=QTY_PREC
        )
        self._check_delta(delta, before, date, date_to)
        vals = {
            "employee_id": employee.id,
            "kind": kind,
            "date": date,
            "quantity": delta,
            "balance_before": before,
            "reason": reason.strip(),
            "date_to": date_to,
            "user_id": self.env.uid,
            "entered": entered,
        }

        # Overtime bank: an extra hours adjustment; time off: the allocations
        if kind == "overtime":
            overtime = (
                self.env["hr.attendance.overtime"]
                .sudo()
                .create(
                    {
                        "employee_id": employee.id,
                        "date": date,
                        "duration": delta,
                        "adjustment": True,
                    }
                )
            )
            vals.update(unit="hour", overtime_id=overtime.id)
        else:
            leave_type = leave_type.sudo()
            allocations = self._apply_to_allocations(
                employee, leave_type, delta, date, date_to, reason
            )
            vals.update(
                unit=self._balance_unit(kind, leave_type),
                leave_type_id=leave_type.id,
                allocation_ids=[(6, 0, allocations.ids)],
            )

        # Entry with the balance read again after the change
        rec = self.sudo().create(vals)
        rec.balance_after = self._current_balance(employee, kind, leave_type, date)
        return rec

    def _apply_to_allocations(self, employee, leave_type, delta, date, date_to, reason):
        """
        Summary: Apply a change to the allocations of a type: additions or reductions
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type (sudo)
                    delta      - change in the unit of the type
                    date       - date of the entry
                    date_to    - expiration date of an addition, or None
                    reason     - text of the reason
        Return: hr.leave.allocation touched
        """
        if delta > 0:
            return self._add_to_allocations(
                employee, leave_type, delta, date, date_to, reason
            )
        return self._take_from_allocations(employee, leave_type, -delta, date)

    def _to_days(self, employee, leave_type, qty, date):
        """
        Summary: Quantity in the unit of the type converted to days, as allocations
                 store it
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
                    qty        - quantity in the unit of the type
                    date       - date for the daily hours
        Return: Float, days
        """
        unit = self._balance_unit("leave", leave_type)
        if unit == "day":
            return qty
        return self._convert(qty, unit, "day", self._hours_per_day(employee, date))

    def _allocation_model(self):
        """
        Summary: Allocation model as the system user. hr_holidays_attendance forbids
                 changing the duration of an approved allocation to anyone who is not a
                 time off officer, even with sudo; access rights have already been
                 checked here by _can_manage
        Return: hr.leave.allocation model (SUPERUSER, sudo)
        """
        # System user: hr_holidays_attendance forbids changing the duration of an
        # approved allocation to anyone who is not a time off officer, even with sudo.
        # Access rights have already been checked here by _can_manage.
        return self.env["hr.leave.allocation"].with_user(SUPERUSER_ID).sudo()

    def _validated_domain(self, employee, leave_type):
        """
        Summary: Domain of the approved allocations of the employee for the type
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
        Return: Domain list
        """
        return [
            ("employee_id", "=", employee.id),
            ("holiday_status_id", "=", leave_type.id),
            ("state", "=", "validate"),
        ]

    def _managed_domain(self, employee, leave_type):
        """
        Summary: Domain of the approved allocations managed by adjustments
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
        Return: Domain list
        """
        return self._validated_domain(employee, leave_type) + [
            ("balance_managed", "=", True)
        ]

    def _negative_allocations(self, employee, leave_type, date):
        """
        Summary: "Negative balance" allocations already in effect at the date
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
                    date       - date of the entry
        Return: hr.leave.allocation, oldest first
        """
        return self._allocation_model().search(
            self._managed_domain(employee, leave_type)
            + [("number_of_days", "<", 0), ("date_from", "<=", date)],
            order="id",
        )

    def _cover_negative(self, employee, leave_type, days, date):
        """
        Summary: Bring the negative balance back towards zero with days (positive); a
                 negative allocation that reaches zero is refused
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
                    days       - days to add
                    date       - date of the entry
        Return: Tuple (touched allocations, days left)
        """
        touched = self._allocation_model()
        for negative in self._negative_allocations(employee, leave_type, date):
            cover = min(days, -negative.number_of_days)
            new_days = negative.number_of_days + cover
            if _qty_zero(new_days):
                negative.number_of_days = 0.0
                negative.action_refuse()
            else:
                negative.number_of_days = new_days
            touched |= negative
            days -= cover
            if _qty_zero(days):
                break
        return touched, days

    @api.model
    def _add_to_allocations(self, employee, leave_type, qty, date, date_to, reason):
        """
        Summary: Add to the balance: first cover the negative balance (only additions
                 without expiration), then the managed allocation with the same
                 expiration in effect at the date, or a new one
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
                    qty        - quantity to add, in the unit of the type
                    date       - date of the entry
                    date_to    - expiration date, or None
                    reason     - text of the reason
        Return: hr.leave.allocation touched
        """
        Allocation = self._allocation_model()
        days = self._to_days(employee, leave_type, qty, date)
        touched = Allocation
        # first bring any negative balance back towards zero (only additions without
        # expiration)
        if not date_to:
            touched, days = self._cover_negative(employee, leave_type, days, date)
            if _qty_zero(days):
                return touched
        allocation = Allocation.search(
            self._managed_domain(employee, leave_type)
            + [
                ("date_to", "=", date_to or False),
                ("number_of_days", ">=", 0),
                ("date_from", "<=", date),
            ],
            order="id desc",
            limit=1,
        )
        if allocation:
            allocation.number_of_days += days
            return touched | allocation
        return touched | self._create_managed_allocation(
            employee, leave_type, days, date, date_to, reason
        )

    def _create_managed_allocation(
        self, employee, leave_type, days, date, date_to, reason
    ):
        """
        Summary: Create an allocation managed by adjustments, approved immediately; its
                 name tells a negative balance, an expiring balance or a plain one
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
                    days       - days of the allocation (negative for a negative
                                 balance)
                    date       - start date
                    date_to    - expiration date, or False
                    reason     - text of the reason, in the notes
        Return: The hr.leave.allocation created
        """
        Allocation = self._allocation_model()
        if days < 0:
            name = _("Negative balance")
        elif date_to:
            name = _("Balance expiring on %s", date_to.strftime("%d/%m/%Y"))
        else:
            name = _("Balance and adjustments")
        allocation = Allocation.create(
            {
                "name": name,
                "employee_id": employee.id,
                "holiday_status_id": leave_type.id,
                "allocation_type": "regular",
                "number_of_days": days,
                "date_from": date,
                "date_to": date_to or False,
                "notes": reason,
                "balance_managed": True,
            }
        )
        allocation.write(
            {"state": "validate", "approver_id": self.env.user.employee_id.id or False}
        )
        return allocation

    def _reduction_order(self, employee, leave_type, date):
        """
        Summary: Allocations to reduce, in order: managed ones expiring first, then
                 managed ones without expiration, finally accrual allocations (most
                 recent first). Only allocations in effect at the date
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
                    date       - date of the entry
        Return: hr.leave.allocation in reduction order
        """
        Allocation = self._allocation_model()
        base = self._validated_domain(employee, leave_type) + [
            ("date_from", "<=", date),
            "|",
            ("date_to", "=", False),
            ("date_to", ">=", date),
        ]
        managed = Allocation.search(base + [("balance_managed", "=", True)])
        return (
            managed.filtered("date_to").sorted("date_to")
            + managed.filtered(lambda a: not a.date_to)
            + Allocation.search(
                base
                + [
                    ("balance_managed", "=", False),
                    ("allocation_type", "=", "accrual"),
                ],
                order="date_from desc, id desc",
            )
        )

    def _book_negative(self, employee, leave_type, days, date):
        """
        Summary: Add days (negative) to the negative balance in effect at the date,
                 creating it if missing
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
                    days       - days to book, negative
                    date       - date of the entry
        Return: The "Negative balance" hr.leave.allocation
        """
        negative = self._negative_allocations(employee, leave_type, date)[:1]
        if negative:
            negative.number_of_days += days
            return negative
        return self._create_managed_allocation(
            employee, leave_type, days, date, False, _("Negative balance")
        )

    @api.model
    def _take_from_allocations(self, employee, leave_type, qty, date):
        """
        Summary: Reduce the balance by qty following _reduction_order. Each allocation
                 gives at most what is not taken nor requested, and never more than it
                 holds; any shortfall goes into the negative balance, a separate
                 allocation
        Parameters: employee   - hr.employee
                    leave_type - hr.leave.type
                    qty        - quantity to remove, positive, in the unit of the type
                    date       - date of the entry
        Return: hr.leave.allocation touched
        """
        touched = self._allocation_model()
        # remaining of each allocation, net of time off taken and requested (unit of the
        # type)
        consumed = employee.sudo()._get_consumed_leaves(leave_type, date)[0]
        by_allocation = consumed.get(employee.sudo(), {}).get(leave_type, {})
        unit = self._balance_unit("leave", leave_type)
        hpd = self._hours_per_day(employee, date)

        # Take from each allocation in order until the quantity is covered
        rest = qty
        for allocation in self._reduction_order(employee, leave_type, date):
            # net of time off requested too, so pending requests stay covered
            available = by_allocation.get(allocation, {}).get(
                "virtual_remaining_leaves", 0.0
            )
            # never more than the allocation holds (the remaining may include future
            # accrual)
            available = min(
                available, self._convert(allocation.number_of_days, "day", unit, hpd)
            )
            if float_compare(available, 0, precision_digits=PREC) <= 0:
                continue
            take = min(available, rest)
            new_days = allocation.number_of_days - self._to_days(
                employee, leave_type, take, date
            )
            if allocation.allocation_type == "regular" and _qty_zero(new_days):
                allocation.action_refuse()
            else:
                allocation.number_of_days = max(new_days, 0.0)
            touched |= allocation
            rest = float_round(rest - take, precision_digits=QTY_PREC)
            if _qty_zero(rest):
                return touched

        # What is left goes into the negative balance
        return touched | self._book_negative(
            employee, leave_type, -self._to_days(employee, leave_type, rest, date), date
        )

    @api.model
    def _balance_label(self, kind, leave_type):
        """
        Summary: Name of a balance: "Overtime Bank" or the name of the time off type
        Parameters: kind       - "leave" or "overtime"
                    leave_type - hr.leave.type for "leave"
        Return: String
        """
        return _("Overtime Bank") if kind == "overtime" else leave_type.sudo().name

    @api.model
    def _apply_transfer(
        self,
        employee,
        source,
        dest,
        source_qty,
        dest_qty,
        reason,
        date=None,
        entered=None,
    ):
        """
        Summary: Transfer from one balance to another in a single operation: two linked
                 entries, -source and +destination. Raise UserError for the same balance
                 or a quantity not greater than zero
        Parameters: employee   - hr.employee
                    source     - tuple (kind, leave_type or None)
                    dest       - tuple (kind, leave_type or None)
                    source_qty - quantity taken, in the source unit
                    dest_qty   - quantity added, in the destination unit
                    reason     - text of the reason
                    date       - date of the entries, default today
                    entered    - value as typed by the user, for the history
        Return: The two hr.leave.balance.adjustment
        """
        if source[0] == dest[0] and (source[0] == "overtime" or source[1] == dest[1]):
            raise UserError(_("The transfer source and destination are the same."))
        if (
            float_compare(source_qty, 0, precision_digits=QTY_PREC) <= 0
            or float_compare(dest_qty, 0, precision_digits=QTY_PREC) <= 0
        ):
            raise UserError(_("The quantity to transfer must be greater than zero."))

        # The two entries, linked to each other
        out = self._apply_adjustment(
            employee,
            source[0],
            -source_qty,
            _(
                "Transfer to %(dest)s: %(reason)s",
                dest=self._balance_label(*dest),
                reason=reason,
            ),
            mode="add",
            leave_type=source[1],
            date=date,
            entered=entered,
        )
        inn = self._apply_adjustment(
            employee,
            dest[0],
            dest_qty,
            _(
                "Transfer from %(src)s: %(reason)s",
                src=self._balance_label(*source),
                reason=reason,
            ),
            mode="add",
            leave_type=dest[1],
            date=date,
            entered=entered,
        )
        out.transfer_id = inn
        inn.transfer_id = out
        return out | inn
