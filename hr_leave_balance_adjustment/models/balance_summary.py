from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.tools import float_compare

# Decimali per mostrare e confrontare i saldi (come Odoo, che li arrotonda a 2)
PREC = 2


def _fmt(value):
    """Numero all'italiana senza zeri inutili: 2.50 -> '2,5'."""
    return ("%.2f" % (value or 0.0)).rstrip("0").rstrip(".").replace(".", ",") or "0"


class LeaveBalanceSummaryMixin(models.AbstractModel):
    """Tabella dei saldi della scheda Ferie e permessi.

    Usata da hr.leave.balance.adjustment, che fornisce _leave_types, _leave_data
    e _balance_unit."""

    _name = "hr.leave.balance.summary.mixin"
    _description = "Tabella dei saldi ferie e permessi"

    @api.model
    def _unit_label(self, unit, qty=None):
        """Etichetta traducibile dell'unità ('day' o 'hour'). Con qty uguale a 1 (o -1)
        al singolare, altrimenti al plurale."""
        if qty is not None and abs(qty) == 1:
            return _("ora") if unit == "hour" else _("giorno")
        return _("ore") if unit == "hour" else _("giorni")

    @api.model
    def _summary_rows(self, employee):
        rows = []
        types = self._leave_types(employee)
        for lt, info in self._leave_data(employee, types).items():
            if not info:
                continue
            rows.append({
                "name": lt.name,
                "unit": self._unit_label(self._balance_unit("leave", lt)),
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
            "unit": self._unit_label("hour"), "allocated": None, "taken": None,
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
