from odoo import _, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    def _stl_label_code(self):
        """Text of the label QR code: the barcode, or the full name if missing."""
        self.ensure_one()
        return self.barcode or self.complete_name

    def action_stl_generate_barcodes(self):
        """Assign a short code (LOC00123) to locations without one."""
        todo = self.filtered(lambda loc: not loc.barcode)
        for location in todo:
            location.barcode = "LOC%05d" % location.id
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "message": _("Codes assigned: %s", len(todo)),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
