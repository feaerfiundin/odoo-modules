from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from ..models.balance_summary import PREC, _fmt

KINDS = [("leave", "Time Off"), ("overtime", "Overtime Bank")]
UNITS = [("day", "days"), ("hour", "hours")]


class HrLeaveBalanceAdjustWizard(models.TransientModel):
    _name = "hr.leave.balance.adjust.wizard"
    _description = "Update Time Off and Overtime Balance"

    # hr.employee.public: readable also by managers without HR access rights
    employee_id = fields.Many2one("hr.employee.public", "Employee", required=True, readonly=True)
    mode = fields.Selection([("set", "Set balance to"), ("add", "Add or remove"),
                             ("transfer", "Transfer to another balance")],
                            "Operation", required=True, default="set")
    kind = fields.Selection(KINDS, "Balance", required=True, default="leave")
    leave_type_id = fields.Many2one(
        "hr.leave.type", "Type", domain="[('requires_allocation', '=', 'yes')]")
    dest_kind = fields.Selection(KINDS, "To", default="leave")
    dest_leave_type_id = fields.Many2one(
        "hr.leave.type", "Destination Type", domain="[('requires_allocation', '=', 'yes')]")
    transfer_amount = fields.Selection(
        [("manual", "Entered quantity"), ("all", "Whole source balance"),
         ("cover", "Enough to clear the destination's negative balance")],
        "Amount to Transfer", default="manual")
    transfer_factor = fields.Float(
        "Conversion Factor", digits=(16, 4), default=1.0,
        help="How much each unit taken from the source is worth in the destination "
        "(1 = one hour of overtime bank becomes one hour of compensatory time off).")
    quantity = fields.Float("Quantity", digits=(16, 2), compute="_compute_quantity",
                            store=True, readonly=False)
    input_unit = fields.Selection(
        UNITS, "Unit", required=True,
        compute="_compute_input_unit", store=True, readonly=False,
        help="Unit of the entered quantity. If it differs from the balance unit, it is "
        "converted with the daily hours of the employee's working schedule.")
    date = fields.Date("Date", required=True, default=fields.Date.context_today)
    date_to = fields.Date("Expiration", help="Optional, additions only: the amount must "
                          "be used by this date, then Odoo clears it.")
    reason = fields.Char("Reason", required=True)

    # preview
    hours_per_day = fields.Float("Hours per Day", compute="_compute_preview")
    unit_label = fields.Char("Balance Unit", compute="_compute_preview")
    converted_quantity = fields.Float("Converted Quantity", digits=(16, 6),
                                      compute="_compute_preview")
    conversion_note = fields.Char(compute="_compute_preview")
    current_balance = fields.Float("Current Balance", digits=(16, 2), compute="_compute_preview")
    new_balance = fields.Float("Balance After", digits=(16, 2), compute="_compute_preview")
    dest_unit_label = fields.Char(compute="_compute_preview")
    dest_quantity = fields.Float("Destination Quantity", digits=(16, 6),
                                 compute="_compute_preview")
    dest_current_balance = fields.Float("Destination Current Balance", digits=(16, 2),
                                        compute="_compute_preview")
    dest_new_balance = fields.Float("Destination Balance After", digits=(16, 2),
                                    compute="_compute_preview")
    negative_warning = fields.Char(compute="_compute_preview")

    # ------------------------------------------------------------------
    def _unit_of(self, kind, leave_type):
        return self.env["hr.leave.balance.adjustment"]._balance_unit(kind, leave_type)

    def _convert(self, qty, from_unit, to_unit, hpd):
        return self.env["hr.leave.balance.adjustment"]._convert(qty, from_unit, to_unit, hpd)

    def _employee(self):
        return self.env["hr.employee"].browse(self.employee_id.id)

    def _hpd(self):
        return self.env["hr.leave.balance.adjustment"]._hours_per_day(self._employee(), self.date)

    def _balance_of(self, kind, leave_type):
        employee = self._employee()
        Adjustment = self.env["hr.leave.balance.adjustment"]
        if not employee or (kind == "leave" and not leave_type) or not Adjustment._can_view(employee):
            return 0.0
        return Adjustment._current_balance(employee, kind, leave_type, self.date)

    def _source(self):
        return self.kind, (self.leave_type_id if self.kind == "leave" else None)

    def _dest(self):
        return self.dest_kind, (self.dest_leave_type_id if self.dest_kind == "leave" else None)

    def _dest_ready(self):
        return self.dest_kind == "overtime" or bool(self.dest_leave_type_id)

    # ------------------------------------------------------------------
    @api.depends("kind", "leave_type_id")
    def _compute_input_unit(self):
        for wiz in self:
            wiz.input_unit = wiz._unit_of(wiz.kind, wiz.leave_type_id)

    @api.depends("mode", "transfer_amount", "employee_id", "kind", "leave_type_id", "dest_kind",
                 "dest_leave_type_id", "transfer_factor", "input_unit", "date")
    def _compute_quantity(self):
        for wiz in self:
            if wiz.mode != "transfer" or wiz.transfer_amount in (False, "manual"):
                wiz.quantity = wiz.quantity or 0.0
                continue
            hpd = wiz._hpd()
            src_unit = wiz._unit_of(wiz.kind, wiz.leave_type_id)
            if wiz.transfer_amount == "all":
                available = max(wiz._balance_of(*wiz._source()), 0.0)
                wiz.quantity = wiz._convert(available, src_unit, wiz.input_unit, hpd)
            elif wiz._dest_ready() and wiz.transfer_factor > 0:
                dest_unit = wiz._unit_of(wiz.dest_kind, wiz.dest_leave_type_id)
                missing = max(-wiz._balance_of(*wiz._dest()), 0.0) / wiz.transfer_factor
                wiz.quantity = wiz._convert(missing, dest_unit, wiz.input_unit, hpd)
            else:
                wiz.quantity = 0.0

    @api.depends("employee_id", "kind", "leave_type_id", "mode", "quantity", "date",
                 "input_unit", "dest_kind", "dest_leave_type_id", "transfer_factor")
    def _compute_preview(self):
        for wiz in self:
            hpd = wiz._hpd()
            wiz.hours_per_day = hpd
            wiz._preview_source(hpd)
            wiz._preview_dest(hpd)
            wiz.negative_warning = wiz._negative_message()

    def _preview_source(self, hpd):
        """Converted quantity and before/after of the chosen balance (source)."""
        unit = self._unit_of(self.kind, self.leave_type_id)
        qty = self._convert(self.quantity, self.input_unit, unit, hpd)
        current = self._balance_of(*self._source())
        self.converted_quantity = qty
        self.unit_label = self.env["hr.leave.balance.adjustment"]._unit_label(unit)
        self.conversion_note = (
            _("= %(qty)s %(unit)s (%(hours)s-hour day)",
              qty=_fmt(qty), unit=self.unit_label, hours=_fmt(hpd))
            if self.input_unit != unit and self.quantity else False)
        self.current_balance = current
        if self.mode == "set":
            self.new_balance = qty
        elif self.mode == "add":
            self.new_balance = current + qty
        else:
            self.new_balance = current - qty

    def _preview_dest(self, hpd):
        """Quantity and before/after of a transfer destination."""
        dest_unit = self._unit_of(self.dest_kind, self.dest_leave_type_id)
        dest_qty = self._convert(self.quantity, self.input_unit, dest_unit, hpd) * self.transfer_factor
        dest_current = (self._balance_of(*self._dest())
                        if self.mode == "transfer" and self._dest_ready() else 0.0)
        self.dest_unit_label = self.env["hr.leave.balance.adjustment"]._unit_label(dest_unit)
        self.dest_quantity = dest_qty
        self.dest_current_balance = dest_current
        self.dest_new_balance = dest_current + dest_qty

    def _negative_message(self):
        """Warning when the operation makes the source or destination negative."""
        negatives = []
        if float_compare(self.new_balance, 0, precision_digits=PREC) < 0:
            negatives.append(_("source") if self.mode == "transfer" else _("balance"))
        if self.mode == "transfer" and float_compare(self.dest_new_balance, 0, precision_digits=PREC) < 0:
            negatives.append(_("destination"))
        if not negatives:
            return False
        return _("Warning: the balance (%s) becomes negative.", ", ".join(negatives))

    # ------------------------------------------------------------------
    def _entered_label(self):
        label = self.env["hr.leave.balance.adjustment"]._unit_label(self.input_unit, self.quantity)
        return "%s %s" % (_fmt(self.quantity), label)

    def action_confirm(self):
        self.ensure_one()
        Adjustment = self.env["hr.leave.balance.adjustment"]
        if self.mode == "transfer":
            if not self._dest_ready():
                raise UserError(_("Please choose the destination balance."))
            if self.transfer_factor <= 0:
                raise UserError(_("The conversion factor must be greater than zero."))
            if not (self.reason or "").strip():
                raise UserError(_("Please enter the reason for the transfer."))
            Adjustment._apply_transfer(
                self._employee(), self._source(), self._dest(), self.converted_quantity,
                self.dest_quantity, self.reason.strip(), date=self.date,
                entered=self._entered_label())
        else:
            Adjustment._apply_adjustment(
                self._employee(), self.kind, self.converted_quantity, self.reason, mode=self.mode,
                leave_type=self.leave_type_id if self.kind == "leave" else None,
                date=self.date, date_to=self.date_to, entered=self._entered_label())
        return {"type": "ir.actions.act_window_close"}
