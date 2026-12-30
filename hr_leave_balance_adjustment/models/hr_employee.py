from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class LeaveBalanceMixin(models.AbstractModel):
    """Campi della scheda Ferie e permessi, comuni a dipendente e dipendente pubblico."""

    _name = "hr.leave.balance.mixin"
    _description = "Scheda saldi ferie e permessi"

    leave_balance_visible = fields.Boolean(compute="_compute_leave_balance")
    leave_balance_can_edit = fields.Boolean(compute="_compute_leave_balance")
    leave_balance_html = fields.Html("Saldi", compute="_compute_leave_balance", sanitize=False)
    leave_balance_adjustment_ids = fields.Many2many(
        "hr.leave.balance.adjustment", string="Movimenti", compute="_compute_leave_balance")

    def _leave_balance_employee(self):
        return self.env["hr.employee"].sudo().browse(self.id)

    @api.depends_context("uid")
    def _compute_leave_balance(self):
        Adjustment = self.env["hr.leave.balance.adjustment"]
        for rec in self:
            employee = rec._leave_balance_employee()
            visible = bool(rec.id) and Adjustment._can_view(employee)
            rec.leave_balance_visible = visible
            rec.leave_balance_can_edit = visible and Adjustment._can_manage(employee)
            rec.leave_balance_html = Adjustment._summary_html(employee) if visible else False
            rec.leave_balance_adjustment_ids = Adjustment.sudo().search(
                [("employee_id", "=", employee.id)]) if visible else False

    def action_leave_balance_adjust(self):
        self.ensure_one()
        employee = self._leave_balance_employee()
        if not self.env["hr.leave.balance.adjustment"]._can_manage(employee):
            raise AccessError(_("Non puoi modificare i saldi di %s.", employee.name))
        return {
            "type": "ir.actions.act_window",
            "name": _("Aggiorna saldo di %s", employee.name),
            "res_model": "hr.leave.balance.adjust.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_employee_id": employee.id},
        }


class HrEmployee(models.Model):
    _name = "hr.employee"
    _inherit = ["hr.employee", "hr.leave.balance.mixin"]

    overtime_bank = fields.Boolean(
        "Accumula gli straordinari in banca ore", default=True, tracking=True,
        groups="hr.group_hr_user",
        help="Se disattivato gli straordinari restano nelle presenze (da pagare) ma "
        "non entrano nella banca ore: il saldo contiene solo le rettifiche manuali "
        "e non si possono chiedere recuperi oltre quel saldo.")

    @api.depends("overtime_bank")
    def _compute_total_overtime(self):
        super()._compute_total_overtime()
        paid = self.filtered(lambda e: not e.sudo().overtime_bank)
        if not paid:
            return
        adjustments = dict(self.env["hr.attendance.overtime"].sudo()._read_group(
            domain=[("adjustment", "=", True), ("employee_id", "in", paid.ids)],
            groupby=["employee_id"], aggregates=["duration:sum"]))
        for employee in paid:
            employee.total_overtime = adjustments.get(employee, 0.0)


class HrEmployeePublic(models.Model):
    _name = "hr.employee.public"
    _inherit = ["hr.employee.public", "hr.leave.balance.mixin"]
