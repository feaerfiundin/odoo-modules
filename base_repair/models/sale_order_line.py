from odoo import api, fields, models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    repair_service_ids = fields.One2many(
        "repair.service",
        "sale_line_id",
        "Servizi della riparazione",
        copy=False,
        groups="stock.group_stock_user",
    )

    @api.depends(
        "product_uom_qty",
        "repair_service_ids.repair_id.state",
    )
    def _compute_qty_delivered(self):
        """
        Summary: I servizi di una riparazione completata sono consegnati (quindi
                 fatturabili), come fa il core per i ricambi. Vale la quantità
                 dell'ordine, non quella della riparazione: il preventivo è il punto in
                 cui si validano le prestazioni. Il valore resta modificabile a mano
                 sull'ordine. Le altre righe seguono il calcolo del core
        Return: Il risultato del metodo del core
        """

        # Righe a consegna manuale di servizi di riparazioni completate
        done_lines = self.filtered(
            lambda line: line.qty_delivered_method == "manual"
            and "done" in line.sudo().repair_service_ids.repair_id.mapped("state")
        )
        for line in done_lines:
            line.qty_delivered = line.product_uom_qty

        # Le altre righe: calcolo del core
        return super(SaleOrderLine, self - done_lines)._compute_qty_delivered()
