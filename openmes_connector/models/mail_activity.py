"""Activities of the cancellation (see openmes_cancellation.py)."""

import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class MailActivity(models.Model):
    _inherit = "mail.activity"

    # To-dos asking for, or about, a cancellation that is still missing.
    openmes_until_cancelled = fields.Boolean(readonly=True, copy=False)

    def _openmes_close_cancelled(self):
        """
        Summary: Mark done the to-dos that the confirmed cancellation has answered.
        """
        root = self.env.ref("base.user_root")
        for activity in self.sudo().filtered("openmes_until_cancelled"):
            closing = activity.with_user(root).with_context(lang=activity.user_id.lang)
            closing.action_feedback(
                feedback=closing.env._(
                    "Closed automatically: OpenMES confirmed the cancellation."
                )
            )
