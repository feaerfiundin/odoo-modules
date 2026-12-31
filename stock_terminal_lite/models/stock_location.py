from odoo import _, models


class StockLocation(models.Model):
    _inherit = "stock.location"

    def _stl_label_code(self):
        """
        Summary: Text of the location's QR label
        Return: String, the barcode, or the full name if there is none
        """
        self.ensure_one()
        return self.barcode or self.complete_name

    def action_stl_generate_barcodes(self):
        """
        Summary: Assign a short barcode to the selected locations without one, using
                 the formula "LOC" + id on 5 digits (e.g. LOC00123)
        Return: Client action: notification with the number of codes assigned
        """
        todo = self.filtered(lambda loc: not loc.barcode)
        for location in todo:
            location.barcode = "LOC%05d" % location.id

        # Notification, then close any open dialog
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "message": _("Codes assigned: %s", len(todo)),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
