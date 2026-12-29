from odoo import _, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    def _stl_label_code(self):
        """Testo del QR dell'etichetta: il codice a barre, se manca il nome completo."""
        self.ensure_one()
        return self.barcode or self.complete_name

    def action_stl_generate_barcodes(self):
        """Assegna un codice breve (LOC00123) alle ubicazioni che non ne hanno."""
        todo = self.filtered(lambda loc: not loc.barcode)
        for location in todo:
            location.barcode = "LOC%05d" % location.id
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "message": _("Codici assegnati: %s", len(todo)),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
