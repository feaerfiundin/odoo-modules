from odoo import api, models


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model_create_multi
    def create(self, vals_list):
        # Defaults from the context and from ir.default, as super() would apply them
        defaults = self.default_get(["action_id", "is_redirect_home"])
        for vals in vals_list:
            if (
                not vals.get("action_id", defaults.get("action_id"))
                and "is_redirect_home" not in vals
                and "is_redirect_home" not in defaults
            ):
                vals["is_redirect_home"] = True
        return super().create(vals_list)
