from odoo import fields, models


class RepairOrder(models.Model):
    _inherit = "repair.order"

    date_repair = fields.Datetime(
        "Repair Date",
        default=fields.Datetime.now,
        copy=False,
        help="Date of the repair, this field and user_id defines the calendar",
    )
    duration = fields.Float("Repair Duration", help="Duration in hours and minutes.")
    # Nel core 17 il nome è sempre in sola lettura: in STEDA si completa a mano
    # con il ticket (RMA/2026/00001/HT00001), come nella 14.
    name = fields.Char(readonly=False)
    # Note del preventivo della 14-16: il core 17 ha tolto il campo, la colonna resta.
    # Solo consultazione: nei nuovi documenti non si inseriscono.
    quotation_notes = fields.Html("Note (storico 14-16)", readonly=True, copy=False)
