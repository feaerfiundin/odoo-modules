from odoo import fields, models
from odoo.fields import Command


class RepairService(models.Model):
    _inherit = "repair.service"

    # Riga dell'ordine di vendita creata da questo servizio: OCA repair_service non la
    # memorizza, serve a segnare il servizio come consegnato a fine riparazione.
    sale_line_id = fields.Many2one(
        "sale.order.line",
        "Riga ordine di vendita",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="set null",
    )

    def _prepare_sale_order_line_vals(self, product_qty):
        vals = super()._prepare_sale_order_line_vals(product_qty)
        vals["repair_service_ids"] = [Command.link(self.id)]
        if self.repair_id.state == "done":
            # preventivo creato dopo la fine della riparazione: alla creazione della riga
            # il default (0) di qty_delivered prevale sul calcolo
            vals["qty_delivered"] = product_qty
        return vals
