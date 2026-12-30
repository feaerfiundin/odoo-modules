from markupsafe import Markup, escape

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare, float_is_zero, float_round

# Decimali per mostrare e confrontare i saldi (come Odoo, che li arrotonda a 2)
PREC = 2
# Decimali per i calcoli sulle quantità: 1 ora su un saldo in giorni vale 0,125 giorni
QTY_PREC = 6


def _fmt(value):
    return ("%.2f" % (value or 0.0)).rstrip("0").rstrip(".").replace(".", ",") or "0"


class HrLeaveBalanceAdjustment(models.Model):
    """Movimento sul saldo di ferie, permessi o banca ore di un dipendente."""

    _name = "hr.leave.balance.adjustment"
    _description = "Rettifica saldo ferie e permessi"
    _order = "date desc, id desc"

    employee_id = fields.Many2one("hr.employee", "Dipendente", required=True,
                                  index=True, ondelete="cascade", readonly=True)
    kind = fields.Selection([("leave", "Ferie e permessi"), ("overtime", "Banca ore")],
                            "Saldo", required=True, readonly=True)
    leave_type_id = fields.Many2one("hr.leave.type", "Tipo", readonly=True)
    unit = fields.Selection([("day", "giorni"), ("hour", "ore")], "Unità", readonly=True)
    date = fields.Date("Data", required=True, readonly=True, default=fields.Date.context_today)
    quantity = fields.Float("Variazione", digits=(16, 4), readonly=True)
    entered = fields.Char("Inserito", readonly=True,
                          help="Valore inserito nella rettifica, con la sua unità.")
    balance_before = fields.Float("Saldo prima", digits=(16, PREC), readonly=True)
    balance_after = fields.Float("Saldo dopo", digits=(16, PREC), readonly=True)
    date_to = fields.Date("Scadenza", readonly=True)
    reason = fields.Char("Motivo", required=True, readonly=True)
    user_id = fields.Many2one("res.users", "Registrata da", readonly=True,
                              default=lambda self: self.env.user)
    allocation_ids = fields.Many2many("hr.leave.allocation", string="Allocazioni", readonly=True)
    overtime_id = fields.Many2one("hr.attendance.overtime", "Rettifica ore extra", readonly=True)
    balance_name = fields.Char("Saldo di", compute="_compute_balance_name", store=True)
    transfer_id = fields.Many2one("hr.leave.balance.adjustment", "Trasferimento collegato",
                                  readonly=True, help="L'altro movimento dello stesso trasferimento.")

    @api.depends("kind", "leave_type_id")
    def _compute_balance_name(self):
        for rec in self:
            rec.balance_name = _("Banca ore") if rec.kind == "overtime" else rec.leave_type_id.name

    # ------------------------------------------------------------------
    # Permessi
    # ------------------------------------------------------------------
    @api.model
    def _can_manage(self, employee):
        """Responsabili ferie, amministratori, responsabile diretto o approvatore ferie."""
        user = self.env.user
        if user.has_group("hr_holidays.group_hr_holidays_user"):
            return True
        emp = employee.sudo()
        return user in (emp.leave_manager_id | emp.parent_id.user_id)

    @api.model
    def _can_view(self, employee):
        return self._can_manage(employee) or employee.sudo().user_id == self.env.user

    # ------------------------------------------------------------------
    # Unità e conversioni
    # ------------------------------------------------------------------
    @api.model
    def _balance_unit(self, kind, leave_type):
        """'hour' per la banca ore e i tipi in ore, altrimenti 'day'."""
        return "hour" if kind == "overtime" or leave_type.request_unit == "hour" else "day"

    @api.model
    def _hours_per_day(self, employee, date):
        """Ore giornaliere dell'orario del dipendente (8 se non determinabili)."""
        return (employee.sudo()._get_hours_per_day(date) if employee else 0.0) or 8.0

    @api.model
    def _convert(self, qty, from_unit, to_unit, hours_per_day):
        if from_unit == to_unit:
            return qty
        return qty * hours_per_day if from_unit == "day" else qty / hours_per_day

    # ------------------------------------------------------------------
    # Saldi
    # ------------------------------------------------------------------
    @api.model
    def _leave_types(self, employee):
        company = employee.sudo().company_id
        return self.env["hr.leave.type"].sudo().search([
            ("requires_allocation", "=", "yes"),
            ("company_id", "in", [False, company.id]),
        ])

    @api.model
    def _leave_data(self, employee, leave_types, date=None):
        """{tipo: dati di get_allocation_data} alla data indicata."""
        emp = employee.sudo()
        if not leave_types:
            return {}
        data = leave_types.sudo().get_allocation_data(emp, date or fields.Date.context_today(self))
        by_id = {item[3]: item[1] for item in data.get(emp, [])}
        return {lt: by_id.get(lt.id, {}) for lt in leave_types}

    @api.model
    def _current_balance(self, employee, kind, leave_type=None, date=None):
        if kind == "overtime":
            return employee.sudo().total_overtime
        info = self._leave_data(employee, leave_type, date).get(leave_type.sudo(), {})
        return info.get("remaining_leaves", 0.0)

    @api.model
    def _summary_rows(self, employee):
        rows = []
        types = self._leave_types(employee)
        for lt, info in self._leave_data(employee, types).items():
            if not info:
                continue
            rows.append({
                "name": lt.name,
                "unit": _("ore") if self._balance_unit("leave", lt) == "hour" else _("giorni"),
                "allocated": info.get("max_leaves", 0.0),
                "taken": info.get("leaves_taken", 0.0),
                "requested": info.get("leaves_requested", 0.0),
                "remaining": info.get("remaining_leaves", 0.0),
                "expire": info.get("closest_allocation_expire"),
                "expire_qty": info.get("closest_allocation_remaining", 0.0),
            })
        bank = employee.sudo().overtime_bank
        rows.append({
            "name": _("Banca ore") if bank else _("Banca ore (straordinari pagati, solo rettifiche)"),
            "unit": _("ore"), "allocated": None, "taken": None,
            "requested": None, "remaining": employee.sudo().total_overtime,
            "expire": False, "expire_qty": 0.0,
        })
        return rows

    @api.model
    def _summary_html(self, employee):
        head = Markup(
            "<table class='table table-sm o_leave_balance_summary'><thead><tr>"
            "<th>%s</th><th class='text-end'>%s</th><th class='text-end'>%s</th>"
            "<th class='text-end'>%s</th><th class='text-end'>%s</th><th>%s</th>"
            "</tr></thead><tbody>"
        ) % (_("Tipo"), _("Assegnato"), _("Goduto"), _("Richiesto"), _("Residuo"),
             _("Prossima scadenza"))
        body = Markup()
        for row in self._summary_rows(employee):
            expire = ""
            if row["expire"]:
                expire = _("%(qty)s %(unit)s entro il %(date)s", qty=_fmt(row["expire_qty"]),
                           unit=row["unit"], date=fields.Date.to_date(row["expire"]).strftime("%d/%m/%Y"))
            cls = "text-danger" if float_compare(row["remaining"], 0, precision_digits=PREC) < 0 else ""
            body += Markup(
                "<tr><td>%s <span class='text-muted small'>(%s)</span></td>"
                "<td class='text-end'>%s</td><td class='text-end'>%s</td><td class='text-end'>%s</td>"
                "<td class='text-end fw-bold %s'>%s</td><td class='small'>%s</td></tr>"
            ) % (row["name"], row["unit"],
                 "" if row["allocated"] is None else _fmt(row["allocated"]),
                 "" if row["taken"] is None else _fmt(row["taken"]),
                 "" if row["requested"] is None else _fmt(row["requested"]),
                 cls, _fmt(row["remaining"]), escape(expire))
        return head + body + Markup("</tbody></table>")

    # ------------------------------------------------------------------
    # Registrazione
    # ------------------------------------------------------------------
    @api.model
    def _apply_adjustment(self, employee, kind, quantity, reason, mode="add", leave_type=None,
                  date=None, date_to=None, entered=None):
        """Applica un movimento. mode: 'add' (+/-) oppure 'set' (nuovo saldo)."""
        if not self._can_manage(employee):
            raise AccessError(_("Non puoi modificare i saldi di %s.", employee.sudo().name))
        if not (reason or "").strip():
            raise UserError(_("Indica il motivo della rettifica."))
        if kind == "leave" and not leave_type:
            raise UserError(_("Scegli il tipo di ferie o permesso."))
        date = date or fields.Date.context_today(self)
        before = self._current_balance(employee, kind, leave_type, date)
        delta = float_round(quantity - before if mode == "set" else quantity, precision_digits=QTY_PREC)
        if float_is_zero(delta, precision_digits=PREC):
            raise UserError(_("Il saldo è già %s: nessuna variazione.", _fmt(before)))
        if date_to and delta < 0:
            raise UserError(_("La scadenza si indica solo per le aggiunte."))
        if date_to and date_to < date:
            raise UserError(_("La scadenza deve essere successiva alla data."))
        vals = {
            "employee_id": employee.id, "kind": kind, "date": date, "quantity": delta,
            "balance_before": before, "reason": reason.strip(), "date_to": date_to,
            "user_id": self.env.uid, "entered": entered,
        }
        if kind == "overtime":
            overtime = self.env["hr.attendance.overtime"].sudo().create({
                "employee_id": employee.id, "date": date, "duration": delta, "adjustment": True,
            })
            vals.update(unit="hour", overtime_id=overtime.id)
        else:
            leave_type = leave_type.sudo()
            allocations = (self._add_to_allocations(employee, leave_type, delta, date, date_to, reason)
                           if delta > 0 else
                           self._take_from_allocations(employee, leave_type, -delta, date))
            vals.update(unit=self._balance_unit(kind, leave_type),
                        leave_type_id=leave_type.id, allocation_ids=[(6, 0, allocations.ids)])
        rec = self.sudo().create(vals)
        rec.balance_after = self._current_balance(employee, kind, leave_type, date)
        return rec

    def _to_days(self, employee, leave_type, qty, date):
        unit = self._balance_unit("leave", leave_type)
        if unit == "day":
            return qty
        return self._convert(qty, unit, "day", self._hours_per_day(employee, date))

    def _allocation_model(self):
        # Utente di sistema: hr_holidays_attendance vieta di cambiare la durata di
        # un'allocazione approvata a chi non è responsabile ferie, anche in sudo.
        # I permessi qui sono già stati verificati da _can_manage.
        return self.env["hr.leave.allocation"].with_user(SUPERUSER_ID).sudo()

    def _validated_domain(self, employee, leave_type):
        """Allocazioni approvate del dipendente per il tipo."""
        return [("employee_id", "=", employee.id), ("holiday_status_id", "=", leave_type.id),
                ("state", "=", "validate")]

    def _managed_domain(self, employee, leave_type):
        """Allocazioni approvate gestite dalle rettifiche."""
        return self._validated_domain(employee, leave_type) + [("balance_managed", "=", True)]

    def _negative_allocations(self, employee, leave_type):
        return self._allocation_model().search(
            self._managed_domain(employee, leave_type) + [("number_of_days", "<", 0)], order="id")

    @api.model
    def _add_to_allocations(self, employee, leave_type, qty, date, date_to, reason):
        Allocation = self._allocation_model()
        days = self._to_days(employee, leave_type, qty, date)
        touched = Allocation
        # prima si riporta verso zero l'eventuale saldo negativo (solo aggiunte senza scadenza)
        if not date_to:
            for negative in self._negative_allocations(employee, leave_type):
                cover = min(days, -negative.number_of_days)
                new_days = negative.number_of_days + cover
                if float_is_zero(new_days, precision_digits=QTY_PREC):
                    negative.number_of_days = 0.0
                    negative.action_refuse()
                else:
                    negative.number_of_days = new_days
                touched |= negative
                days -= cover
                if float_is_zero(days, precision_digits=QTY_PREC):
                    return touched
        allocation = Allocation.search(
            self._managed_domain(employee, leave_type)
            + [("date_to", "=", date_to or False), ("number_of_days", ">=", 0)],
            order="id desc", limit=1)
        if allocation:
            allocation.number_of_days += days
            return touched | allocation
        return touched | self._create_managed_allocation(
            employee, leave_type, days, date, date_to, reason)

    def _create_managed_allocation(self, employee, leave_type, days, date, date_to, reason):
        Allocation = self._allocation_model()
        if days < 0:
            name = _("Saldo negativo")
        elif date_to:
            name = _("Residuo con scadenza %s", date_to.strftime("%d/%m/%Y"))
        else:
            name = _("Saldo e rettifiche")
        allocation = Allocation.create({
            "name": name,
            "employee_id": employee.id,
            "holiday_status_id": leave_type.id,
            "allocation_type": "regular",
            "number_of_days": days,
            "date_from": date,
            "date_to": date_to or False,
            "notes": reason,
            "balance_managed": True,
        })
        allocation.write({"state": "validate",
                          "approver_id": self.env.user.employee_id.id or False})
        return allocation

    @api.model
    def _take_from_allocations(self, employee, leave_type, qty, date):
        """Riduce il saldo: prima le quote che scadono prima, poi le rettifiche
        senza scadenza, infine le allocazioni a maturazione (le più recenti)."""
        Allocation = self._allocation_model()
        base = self._validated_domain(employee, leave_type) + [
            ("date_from", "<=", date), "|", ("date_to", "=", False), ("date_to", ">=", date)]
        managed = Allocation.search(base + [("balance_managed", "=", True)])
        ordered = (managed.filtered("date_to").sorted("date_to")
                   + managed.filtered(lambda a: not a.date_to)
                   + Allocation.search(base + [("balance_managed", "=", False),
                                               ("allocation_type", "=", "accrual")],
                                       order="date_from desc, id desc"))
        # residuo di ogni allocazione, al netto di ferie godute e richieste (unità del tipo)
        consumed = employee.sudo()._get_consumed_leaves(leave_type, date)[0]
        by_allocation = consumed.get(employee.sudo(), {}).get(leave_type, {})
        rest = qty
        touched = Allocation
        for allocation in ordered:
            available = by_allocation.get(allocation, {}).get("remaining_leaves", 0.0)
            if float_compare(available, 0, precision_digits=PREC) <= 0:
                continue
            take = min(available, rest)
            new_days = allocation.number_of_days - self._to_days(employee, leave_type, take, date)
            if allocation.allocation_type == "regular" and float_is_zero(new_days, precision_digits=4):
                allocation.action_refuse()
            else:
                allocation.number_of_days = max(new_days, 0.0)
            touched |= allocation
            rest = float_round(rest - take, precision_digits=QTY_PREC)
            if float_is_zero(rest, precision_digits=QTY_PREC):
                return touched
        # quello che manca va nel saldo negativo (allocazione separata: le quote positive non
        # scendono mai sotto quanto già goduto o richiesto)
        days = -self._to_days(employee, leave_type, rest, date)
        negative = self._negative_allocations(employee, leave_type)[:1]
        if negative:
            negative.number_of_days += days
            return touched | negative
        return touched | self._create_managed_allocation(
            employee, leave_type, days, date, False, _("Saldo negativo"))

    @api.model
    def _balance_label(self, kind, leave_type):
        return _("Banca ore") if kind == "overtime" else leave_type.sudo().name

    @api.model
    def _apply_transfer(self, employee, source, dest, source_qty, dest_qty, reason, date=None,
                        entered=None):
        """Trasferisce da un saldo a un altro in un'unica operazione.
        source, dest: (kind, leave_type o None); quantità nelle unità dei rispettivi saldi."""
        if source[0] == dest[0] and (source[0] == "overtime" or source[1] == dest[1]):
            raise UserError(_("Origine e destinazione del trasferimento coincidono."))
        if float_compare(source_qty, 0, precision_digits=QTY_PREC) <= 0 \
                or float_compare(dest_qty, 0, precision_digits=QTY_PREC) <= 0:
            raise UserError(_("La quantità da trasferire deve essere maggiore di zero."))
        out = self._apply_adjustment(
            employee, source[0], -source_qty,
            _("Trasferimento a %(dest)s: %(reason)s", dest=self._balance_label(*dest), reason=reason),
            mode="add", leave_type=source[1], date=date, entered=entered)
        inn = self._apply_adjustment(
            employee, dest[0], dest_qty,
            _("Trasferimento da %(src)s: %(reason)s", src=self._balance_label(*source), reason=reason),
            mode="add", leave_type=dest[1], date=date, entered=entered)
        out.transfer_id = inn
        inn.transfer_id = out
        return out | inn
