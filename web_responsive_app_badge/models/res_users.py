from odoo import api, models


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model_create_multi
    def create(self, vals_list):
        default_action = self.env.context.get("default_action_id")
        for vals in vals_list:
            if (
                not vals.get("action_id", default_action)
                and "is_redirect_home" not in vals
            ):
                vals["is_redirect_home"] = True
        return super().create(vals_list)
