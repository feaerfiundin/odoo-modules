from odoo import models


class MailActivity(models.Model):
    _inherit = "mail.activity"

    def _action_done(self, feedback=False, attachment_ids=None):
        """
        Summary: Activities done on an attendance also clear its anomaly to check
        Parameters: feedback       - feedback of the activity
                    attachment_ids - attachments of the feedback
        Return: The result of the core method
        """
        attendance_ids = [a.res_id for a in self if a.res_model == "hr.attendance"]
        res = super()._action_done(feedback=feedback, attachment_ids=attachment_ids)
        if attendance_ids:
            attendances = (
                self.env["hr.attendance"].sudo().browse(attendance_ids).exists()
            )
            attendances.filtered("anomaly_to_check").write({"anomaly_to_check": False})
        return res
