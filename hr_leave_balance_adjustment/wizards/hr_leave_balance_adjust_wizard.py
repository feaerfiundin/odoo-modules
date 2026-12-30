from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from ..models.hr_leave_balance_adjustment import _fmt

KINDS = [("leave", "Ferie e permessi"), ("overtime", "Banca ore")]
UNITS = [("day", "giorni"), ("hour", "ore")]
UNIT_LABEL = {"day": "giorni", "hour": "ore"}


class HrLeaveBalanceAdjustWizard(models.TransientModel):
    _name = "hr.leave.balance.adjust.wizard"
    _description = "Aggiorna saldo ferie, permessi e banca ore"

    # hr.employee.public: leggibile anche dai responsabili senza diritti sul personale
    employee_id = fields.Many2one("hr.employee.public", "Dipendente", required=True, readonly=True)
    mode = fields.Selection([("set", "Imposta il saldo a"), ("add", "Aggiungi o togli"),
                             ("transfer", "Trasferisci ad altro saldo")],
                            "Operazione", required=True, default="set")
    kind = fields.Selection(KINDS, "Saldo", required=True, default="leave")
    leave_type_id = fields.Many2one(
        "hr.leave.type", "Tipo", domain="[('requires_allocation', '=', 'yes')]")
    dest_kind = fields.Selection(KINDS, "Verso", default="leave")
    dest_leave_type_id = fields.Many2one(
        "hr.leave.type", "Tipo di destinazione", domain="[('requires_allocation', '=', 'yes')]")
    transfer_amount = fields.Selection(
        [("manual", "Quantità indicata"), ("all", "Tutto il saldo di origine"),
         ("cover", "Quanto basta per azzerare il negativo della destinazione")],
        "Quanto trasferire", default="manual")
    transfer_factor = fields.Float(
        "Coefficiente di conversione", digits=(16, 4), default=1.0,
        help="Quanto vale nella destinazione ogni unità tolta dall'origine "
        "(1 = un'ora di banca ore diventa un'ora di riposi compensativi).")
    quantity = fields.Float("Quantità", digits=(16, 2), compute="_compute_quantity",
                            store=True, readonly=False)
    input_unit = fields.Selection(
        UNITS, "Unità", required=True,
        compute="_compute_input_unit", store=True, readonly=False,
        help="Unità della quantità inserita. Se diversa da quella del saldo viene "
        "convertita con le ore giornaliere dell'orario di lavoro del dipendente.")
    date = fields.Date("Data", required=True, default=fields.Date.context_today)
    date_to = fields.Date("Scadenza", help="Facoltativa, solo per le aggiunte: entro questa "
                          "data la quota va goduta, poi Odoo la azzera.")
    reason = fields.Char("Motivo", required=True)

    # anteprima
    hours_per_day = fields.Float("Ore al giorno", compute="_compute_preview")
    unit_label = fields.Char("Unità del saldo", compute="_compute_preview")
    converted_quantity = fields.Float("Quantità convertita", digits=(16, 6),
                                      compute="_compute_preview")
    conversion_note = fields.Char(compute="_compute_preview")
    current_balance = fields.Float("Saldo attuale", digits=(16, 2), compute="_compute_preview")
    new_balance = fields.Float("Saldo dopo", digits=(16, 2), compute="_compute_preview")
    dest_unit_label = fields.Char(compute="_compute_preview")
    dest_quantity = fields.Float("Quantità in destinazione", digits=(16, 6),
                                 compute="_compute_preview")
    dest_current_balance = fields.Float("Saldo attuale destinazione", digits=(16, 2),
                                        compute="_compute_preview")
    dest_new_balance = fields.Float("Saldo dopo destinazione", digits=(16, 2),
                                    compute="_compute_preview")
    negative_warning = fields.Char(compute="_compute_preview")

    # ------------------------------------------------------------------
    @staticmethod
    def _unit_of(kind, leave_type):
        return "hour" if kind == "overtime" or leave_type.request_unit == "hour" else "day"

    @staticmethod
    def _convert(qty, from_unit, to_unit, hpd):
        if from_unit == to_unit:
            return qty
        return qty * hpd if from_unit == "day" else qty / hpd

    def _employee(self):
        return self.env["hr.employee"].browse(self.employee_id.id)

    def _hpd(self):
        employee = self._employee()
        return (employee.sudo()._get_hours_per_day(self.date) if employee else 0.0) or 8.0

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
            unit = wiz._unit_of(wiz.kind, wiz.leave_type_id)
            qty = wiz._convert(wiz.quantity, wiz.input_unit, unit, hpd)
            current = wiz._balance_of(*wiz._source())
            wiz.hours_per_day = hpd
            wiz.converted_quantity = qty
            wiz.unit_label = UNIT_LABEL[unit]
            wiz.conversion_note = (
                "= %s %s (giornata di %s ore)" % (_fmt(qty), wiz.unit_label, _fmt(hpd))
                if wiz.input_unit != unit and wiz.quantity else False)
            wiz.current_balance = current
            if wiz.mode == "set":
                wiz.new_balance = qty
            elif wiz.mode == "add":
                wiz.new_balance = current + qty
            else:
                wiz.new_balance = current - qty
            dest_unit = wiz._unit_of(wiz.dest_kind, wiz.dest_leave_type_id)
            dest_qty = wiz._convert(wiz.quantity, wiz.input_unit, dest_unit, hpd) * wiz.transfer_factor
            dest_current = wiz._balance_of(*wiz._dest()) if wiz.mode == "transfer" and wiz._dest_ready() else 0.0
            wiz.dest_unit_label = UNIT_LABEL[dest_unit]
            wiz.dest_quantity = dest_qty
            wiz.dest_current_balance = dest_current
            wiz.dest_new_balance = dest_current + dest_qty
            negatives = []
            if float_compare(wiz.new_balance, 0, precision_digits=2) < 0:
                negatives.append(_("origine") if wiz.mode == "transfer" else _("saldo"))
            if wiz.mode == "transfer" and float_compare(wiz.dest_new_balance, 0, precision_digits=2) < 0:
                negatives.append(_("destinazione"))
            wiz.negative_warning = (
                _("Attenzione: il saldo (%s) diventa negativo.", ", ".join(negatives))
                if negatives else False)

    # ------------------------------------------------------------------
    def _entered_label(self):
        one = abs(self.quantity) == 1
        unit = {"day": ("giorno", "giorni"), "hour": ("ora", "ore")}[self.input_unit]
        return "%s %s" % (_fmt(self.quantity), unit[0] if one else unit[1])

    def action_confirm(self):
        self.ensure_one()
        Adjustment = self.env["hr.leave.balance.adjustment"]
        if self.mode == "transfer":
            if not self._dest_ready():
                raise UserError(_("Scegli il saldo di destinazione."))
            if self.transfer_factor <= 0:
                raise UserError(_("Il coefficiente di conversione deve essere maggiore di zero."))
            if not (self.reason or "").strip():
                raise UserError(_("Indica il motivo del trasferimento."))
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
