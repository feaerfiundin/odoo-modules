import re

from markupsafe import Markup

from odoo import api, fields, models

from .tools import form_action


class RepairOrder(models.Model):
    _inherit = "repair.order"

    ticket_id = fields.Many2one(
        "helpdesk.ticket",
        "Ticket",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        tracking=True,
    )
    ticket_check = fields.Char(
        "Ticket da controllare",
        copy=False,
        help="Numero di ticket trovato nel nome della riparazione ma non collegato in "
        "automatico. Scegliere il ticket corretto oppure svuotare questo campo.",
    )

    @api.model
    def default_get(self, fields_list):
        """Valori dal ticket (pulsante "Crea riparazione"). Chiave di contesto dedicata e non
        default_*: quelle passerebbero anche ai ricambi creati insieme alla riparazione."""
        ticket = self._source_ticket()
        # azienda del ticket (se consentita all'utente): così anche il tipo operazione di
        # default è di quell'azienda e il controllo multi-azienda non blocca il salvataggio
        company = ticket.company_id
        if company and company != self.env.company and company in self.env.user.company_ids:
            res = super(RepairOrder, self.with_company(company)).default_get(fields_list)
        else:
            res = super().default_get(fields_list)
        if ticket:
            res.update(
                {k: v for k, v in self._vals_from_ticket(ticket).items() if k in fields_list}
            )
        return res

    def _source_ticket(self):
        return (
            self.env["helpdesk.ticket"]
            .browse(self.env.context.get("helpdesk_repair_from_ticket_id"))
            .exists()
        )

    @api.model
    def _vals_from_ticket(self, ticket):
        vals = {
            "ticket_id": ticket.id,
            "partner_id": ticket.partner_id.id,
            "internal_notes": Markup("<p><strong>%s</strong></p>%s")
            % (ticket.name, ticket.description or ""),
        }
        if ticket.product_id.type == "consu":  # le riparazioni accettano solo beni
            vals["product_id"] = ticket.product_id.id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        repairs = super().create(vals_list)
        repairs._append_ticket_number()
        return repairs

    def copy(self, default=None):
        # duplicando dal modulo aperto col pulsante il contesto è ancora attivo: senza
        # toglierlo la copia verrebbe collegata di nuovo
        records = super(RepairOrder, self.with_context(helpdesk_repair_from_ticket_id=False)).copy(default)
        return records.with_env(self.env)

    def write(self, vals):
        if vals.get("ticket_id"):
            vals = dict(vals, ticket_check=False)
        res = super().write(vals)
        # cambiando il tipo operazione il core assegna un nome nuovo, senza ticket
        if vals.get("ticket_id") or vals.get("picking_type_id"):
            self._append_ticket_number()
        return res

    def _append_ticket_number(self):
        """RMA/2026/00002 -> RMA/2026/00002/HT00002. Non tocca i nomi che contengono già un
        ticket né le riparazioni chiuse."""
        for repair in self:
            number = repair.ticket_id.sudo().number
            name = repair.name or ""
            if (
                number
                and number != "/"
                and repair.state not in ("done", "cancel")
                and number not in name
                and not re.search(r"HT\d+", name)
            ):
                repair.name = f"{repair.name}/{number}"

    def action_create_ticket(self):
        self.ensure_one()
        return form_action("helpdesk.ticket", "Nuovo ticket",
                           context={"helpdesk_repair_from_repair_id": self.id})

    def action_view_ticket(self):
        self.ensure_one()
        return form_action("helpdesk.ticket", res_id=self.ticket_id.id)
