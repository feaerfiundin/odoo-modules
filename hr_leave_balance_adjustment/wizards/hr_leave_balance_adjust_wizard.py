from odoo import api, fields, models


class HrLeaveBalanceAdjustWizard(models.TransientModel):
    _name = "hr.leave.balance.adjust.wizard"
    _description = "Aggiorna saldo ferie, permessi e banca ore"

    # hr.employee.public: leggibile anche dai responsabili senza diritti sul personale
    employee_id = fields.Many2one("hr.employee.public", "Dipendente", required=True, readonly=True)
    kind = fields.Selection([("leave", "Ferie e permessi"), ("overtime", "Banca ore")],
                            "Saldo", required=True, default="leave")
    leave_type_id = fields.Many2one(
        "hr.leave.type", "Tipo", domain="[('requires_allocation', '=', 'yes')]")
    mode = fields.Selection([("set", "Imposta il saldo a"), ("add", "Aggiungi o togli")],
                            "Operazione", required=True, default="set")
    quantity = fields.Float("Quantità", digits=(16, 2))
    unit_label = fields.Char(compute="_compute_preview")
    date = fields.Date("Data", required=True, default=fields.Date.context_today)
    date_to = fields.Date("Scadenza", help="Facoltativa, solo per le aggiunte: entro questa "
                          "data la quota va goduta, poi Odoo la azzera.")
    reason = fields.Char("Motivo", required=True)
    current_balance = fields.Float("Saldo attuale", digits=(16, 2), compute="_compute_preview")
    new_balance = fields.Float("Saldo dopo", digits=(16, 2), compute="_compute_preview")

    @api.depends("employee_id", "kind", "leave_type_id", "mode", "quantity", "date")
    def _compute_preview(self):
        Adjustment = self.env["hr.leave.balance.adjustment"]
        for wiz in self:
            employee = wiz._employee()
            current = 0.0
            if employee and (wiz.kind == "overtime" or wiz.leave_type_id) \
                    and Adjustment._can_view(employee):
                current = Adjustment._current_balance(
                    employee, wiz.kind, wiz.leave_type_id, wiz.date)
            wiz.current_balance = current
            wiz.new_balance = wiz.quantity if wiz.mode == "set" else current + wiz.quantity
            hours = wiz.kind == "overtime" or wiz.leave_type_id.request_unit == "hour"
            wiz.unit_label = "ore" if hours else "giorni"

    def _employee(self):
        return self.env["hr.employee"].browse(self.employee_id.id)

    def action_confirm(self):
        self.ensure_one()
        self.env["hr.leave.balance.adjustment"]._apply_adjustment(
            self._employee(), self.kind, self.quantity, self.reason, mode=self.mode,
            leave_type=self.leave_type_id if self.kind == "leave" else None,
            date=self.date, date_to=self.date_to)
        return {"type": "ir.actions.act_window_close"}
