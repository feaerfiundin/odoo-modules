"""How an adjustment changes the allocations: added to them, taken from them in
order, or booked on a managed allocation when the balance goes negative."""

from odoo import SUPERUSER_ID, _, api, models
from odoo.tools import float_compare, float_round

from .balance_summary import PREC, QTY_PREC, _qty_zero


class HrLeaveBalanceAllocationMixin(models.AbstractModel):
    _name = "hr.leave.balance.allocation.mixin"
    _description = "Time Off Balance Adjustment - Allocations"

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
