from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class HrLeaveType(models.Model):
    _inherit = "hr.leave.type"

    deduction_factor = fields.Float(
        "Coefficiente di scalatura", default=1.0, digits=(16, 4), required=True,
        help="Quanto scala dal saldo ogni giorno (o ora) lavorativo di assenza. "
        "Es. 1,2: un giorno di ferie scala 1,2 giorni; 0,87: un'ora di recupero "
        "scala 0,87 ore di banca ore. Vale per le nuove richieste e per quelle "
        "di cui si cambiano le date: le assenze già registrate non cambiano.")

    @api.constrains("deduction_factor")
    def _check_deduction_factor(self):
        for leave_type in self:
            if leave_type.deduction_factor <= 0:
                raise ValidationError(_("Il coefficiente di scalatura deve essere maggiore di zero."))
