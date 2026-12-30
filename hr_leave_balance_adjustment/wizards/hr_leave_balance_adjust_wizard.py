from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from ..models.balance_summary import PREC, _fmt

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
        """Quantità convertita e saldo prima/dopo del saldo scelto (origine)."""
        unit = self._unit_of(self.kind, self.leave_type_id)
        qty = self._convert(self.quantity, self.input_unit, unit, hpd)
        current = self._balance_of(*self._source())
        self.converted_quantity = qty
        self.unit_label = UNIT_LABEL[unit]
        self.conversion_note = (
            "= %s %s (giornata di %s ore)" % (_fmt(qty), self.unit_label, _fmt(hpd))
            if self.input_unit != unit and self.quantity else False)
        self.current_balance = current
        if self.mode == "set":
            self.new_balance = qty
        elif self.mode == "add":
            self.new_balance = current + qty
        else:
            self.new_balance = current - qty

    def _preview_dest(self, hpd):
        """Quantità e saldo prima/dopo della destinazione di un trasferimento."""
        dest_unit = self._unit_of(self.dest_kind, self.dest_leave_type_id)
        dest_qty = self._convert(self.quantity, self.input_unit, dest_unit, hpd) * self.transfer_factor
        dest_current = (self._balance_of(*self._dest())
                        if self.mode == "transfer" and self._dest_ready() else 0.0)
        self.dest_unit_label = UNIT_LABEL[dest_unit]
        self.dest_quantity = dest_qty
        self.dest_current_balance = dest_current
        self.dest_new_balance = dest_current + dest_qty

    def _negative_message(self):
        """Avviso se l'operazione porta in negativo origine o destinazione."""
        negatives = []
        if float_compare(self.new_balance, 0, precision_digits=PREC) < 0:
            negatives.append(_("origine") if self.mode == "transfer" else _("saldo"))
        if self.mode == "transfer" and float_compare(self.dest_new_balance, 0, precision_digits=PREC) < 0:
            negatives.append(_("destinazione"))
        if not negatives:
            return False
        return _("Attenzione: il saldo (%s) diventa negativo.", ", ".join(negatives))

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
