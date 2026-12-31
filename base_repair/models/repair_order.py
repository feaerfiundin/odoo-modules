from odoo import api, fields, models


class RepairOrder(models.Model):
    _inherit = "repair.order"

    date_repair = fields.Datetime(
        "Repair Date",
        default=fields.Datetime.now,
        copy=False,
        help="Date of the repair, this field and user_id defines the calendar",
    )
    duration = fields.Float("Repair Duration", help="Duration in hours and minutes.")
    # Nel core 17-18 il nome è sempre in sola lettura: in STEDA si completa a mano
    # con il ticket (RMA/2026/00001/HT00001), come nella 14.
    name = fields.Char(readonly=False)
    # Note del preventivo della 14-16: il core 17-18 ha tolto il campo, la colonna resta.
    # Solo consultazione: nei nuovi documenti non si inseriscono.
    quotation_notes = fields.Html("Note (storico 14-16)", readonly=True, copy=False)

    # La macchina di solito è già registrata presso il cliente: si propone quella
    # ubicazione invece dello stock del magazzino (default del tipo operazione).
    @api.depends("picking_type_id", "product_id")
    def _compute_product_location_src_id(self):
        res = super()._compute_product_location_src_id()
        self._set_customer_product_location("product_location_src_id")
        return res

    @api.depends("picking_type_id", "product_id")
    def _compute_product_location_dest_id(self):
        res = super()._compute_product_location_dest_id()
        self._set_customer_product_location("product_location_dest_id")
        return res

    def _set_customer_product_location(self, field_name):
        for repair in self:
            location = repair._get_customer_product_location()
            if location:
                repair[field_name] = location

    def _get_customer_product_location(self):
        """Ubicazione cliente del prodotto, solo se è una sola."""
        self.ensure_one()
        if not self.product_id:
            return self.env["stock.location"]
        quants = self.env["stock.quant"].sudo().search(
            [
                ("product_id", "=", self.product_id.id),
                ("quantity", ">", 0),
                ("location_id.usage", "=", "customer"),
                ("company_id", "in", (self.company_id.id, False)),
            ]
        )
        location = quants.location_id
        return location if len(location) == 1 else self.env["stock.location"]
