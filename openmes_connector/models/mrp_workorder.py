"""Work orders of the manufacturing orders being cancelled (see
openmes_cancellation.py)."""

import logging

from odoo import models

_logger = logging.getLogger(__name__)


class MrpWorkorder(models.Model):
    _inherit = "mrp.workorder"

    def button_start(self, *args, **kwargs):
        """
        Summary: Start a work order, refused while its MO waits for OpenMES to confirm
                 the cancellation
        Parameters: args   - passed to the core method
                    kwargs - passed to the core method
        Return: The result of the core method
        """
        self.production_id._openmes_check_not_cancelling()
        return super().button_start(*args, **kwargs)
