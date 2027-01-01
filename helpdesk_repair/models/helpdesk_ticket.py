from odoo import api, fields, models

from .tools import form_action, with_source_company


class HelpdeskTicket(models.Model):
    _inherit = "helpdesk.ticket"

    repair_ids = fields.One2many(
        "repair.order",
        "ticket_id",
        "Repairs",
        copy=False,
        groups="stock.group_stock_user",
    )
    repair_count = fields.Integer(
        compute="_compute_repair_count",
        groups="stock.group_stock_user",
    )

    @api.depends("repair_ids")
    def _compute_repair_count(self):
        """
        Summary: Numero delle riparazioni collegate, per il pulsante del ticket
        """
        for ticket in self:
            ticket.repair_count = len(ticket.repair_ids)

    def _source_repair(self):
        """
        Summary: Riparazione da cui si crea il ticket (pulsante "Crea ticket")
        Return: repair.order dal contesto, vuota se manca o non esiste più
        """
        return (
            self.env["repair.order"]
            .browse(self.env.context.get("helpdesk_repair_from_repair_id"))
            .exists()
        )

    @api.model
    def default_get(self, fields_list):
        """
        Summary: Valori dalla riparazione (pulsante "Crea ticket"): cliente, nome, email
                 e prodotto, con i default dell'azienda della riparazione
        Parameters: fields_list - campi richiesti
        Return: Dict dei valori predefiniti
        """
        repair = self._source_repair()

        # ticket nella stessa azienda della riparazione (se consentita all'utente)
        res = super(
            HelpdeskTicket, with_source_company(self, repair.company_id)
        ).default_get(fields_list)

        # Valori dalla riparazione, solo per i campi richiesti
        if repair:
            partner = repair.partner_id
            vals = {
                "partner_id": partner.id,
                "partner_name": partner.name,
                "partner_email": partner.email,
                "product_id": repair.product_id.id,
            }
            res.update({k: v for k, v in vals.items() if k in fields_list})
        return res

    @api.model_create_multi
    def create(self, vals_list):
        """
        Summary: Crea i ticket; aperti dal pulsante di una riparazione senza ticket, il
                 primo viene collegato a quella riparazione
        Parameters: vals_list - lista dei valori dei ticket
        Return: I ticket creati (helpdesk.ticket)
        """
        tickets = super().create(vals_list)
        repair = self._source_repair()
        if repair and not repair.ticket_id:
            repair.ticket_id = tickets[:1]
        return tickets

    def copy(self, default=None):
        """
        Summary: Duplica il ticket senza il contesto del pulsante
        Parameters: default - valori da sovrascrivere nella copia
        Return: Le copie, nell'ambiente di partenza
        """
        # duplicando dal modulo aperto col pulsante il contesto è ancora attivo: senza
        # toglierlo la copia verrebbe collegata di nuovo
        records = super(
            HelpdeskTicket, self.with_context(helpdesk_repair_from_repair_id=False)
        ).copy(default)
        return records.with_env(self.env)

    def action_create_repair(self):
        """
        Summary: Pulsante "Crea riparazione": form di una riparazione nuova compilata
                 dal ticket
        Return: Dict dell'azione
        """
        self.ensure_one()
        return form_action(
            "repair.order",
            self.env._("New Repair"),
            context={"helpdesk_repair_from_ticket_id": self.id},
        )

    def action_view_repairs(self):
        """
        Summary: Pulsante delle riparazioni: il form se è una sola, altrimenti l'elenco
        Return: Dict dell'azione
        """
        self.ensure_one()
        if len(self.repair_ids) == 1:
            return form_action(
                "repair.order", self.env._("Repairs"), res_id=self.repair_ids.id
            )
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Repairs"),
            "res_model": "repair.order",
            "view_mode": "list,form",
            "domain": [("ticket_id", "=", self.id)],
        }
