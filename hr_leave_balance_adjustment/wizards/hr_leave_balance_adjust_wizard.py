from odoo import api, fields, models

from ..models.hr_leave_balance_adjustment import _fmt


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
    input_unit = fields.Selection(
        [("day", "giorni"), ("hour", "ore")], "Unità", required=True,
        compute="_compute_input_unit", store=True, readonly=False,
        help="Unità della quantità inserita. Se diversa da quella del saldo viene "
        "convertita con le ore giornaliere dell'orario di lavoro del dipendente.")
    unit_label = fields.Char("Unità del saldo", compute="_compute_preview")
    hours_per_day = fields.Float("Ore al giorno", compute="_compute_preview")
    converted_quantity = fields.Float("Quantità convertita", digits=(16, 2),
                                      compute="_compute_preview")
    conversion_note = fields.Char(compute="_compute_preview")
    date = fields.Date("Data", required=True, default=fields.Date.context_today)
    date_to = fields.Date("Scadenza", help="Facoltativa, solo per le aggiunte: entro questa "
                          "data la quota va goduta, poi Odoo la azzera.")
    reason = fields.Char("Motivo", required=True)
    current_balance = fields.Float("Saldo attuale", digits=(16, 2), compute="_compute_preview")
    new_balance = fields.Float("Saldo dopo", digits=(16, 2), compute="_compute_preview")

    def _balance_unit(self):
        hours = self.kind == "overtime" or self.leave_type_id.request_unit == "hour"
        return "hour" if hours else "day"

    @api.depends("kind", "leave_type_id")
    def _compute_input_unit(self):
        for wiz in self:
            wiz.input_unit = wiz._balance_unit()

    @api.depends("employee_id", "kind", "leave_type_id", "mode", "quantity", "date",
                 "input_unit")
    def _compute_preview(self):
        Adjustment = self.env["hr.leave.balance.adjustment"]
        for wiz in self:
            employee = wiz._employee()
            current = 0.0
            if employee and (wiz.kind == "overtime" or wiz.leave_type_id) \
                    and Adjustment._can_view(employee):
                current = Adjustment._current_balance(
                    employee, wiz.kind, wiz.leave_type_id, wiz.date)
            unit = wiz._balance_unit()
            hpd = (employee.sudo()._get_hours_per_day(wiz.date) if employee else 0.0) or 8.0
            qty = wiz.quantity
            if wiz.input_unit == "day" and unit == "hour":
                qty = wiz.quantity * hpd
            elif wiz.input_unit == "hour" and unit == "day":
                qty = wiz.quantity / hpd
            wiz.hours_per_day = hpd
            wiz.converted_quantity = qty
            wiz.unit_label = "ore" if unit == "hour" else "giorni"
            wiz.conversion_note = (
                "= %s %s (giornata di %s ore)" % (_fmt(qty), wiz.unit_label, _fmt(hpd))
                if wiz.input_unit != unit and wiz.quantity else False)
            wiz.current_balance = current
            wiz.new_balance = qty if wiz.mode == "set" else current + qty

    def _entered_label(self):
        one = abs(self.quantity) == 1
        unit = {"day": ("giorno", "giorni"), "hour": ("ora", "ore")}[self.input_unit]
        return "%s %s" % (_fmt(self.quantity), unit[0] if one else unit[1])

    def _employee(self):
        return self.env["hr.employee"].browse(self.employee_id.id)

    def action_confirm(self):
        self.ensure_one()
        self.env["hr.leave.balance.adjustment"]._apply_adjustment(
            self._employee(), self.kind, self.converted_quantity, self.reason, mode=self.mode,
            leave_type=self.leave_type_id if self.kind == "leave" else None,
            date=self.date, date_to=self.date_to,
            entered=self._entered_label())
        return {"type": "ir.actions.act_window_close"}
