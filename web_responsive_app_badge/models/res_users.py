from odoo import api, models


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("action_id") and "is_redirect_home" not in vals:
                vals["is_redirect_home"] = True
        return super().create(vals_list)
