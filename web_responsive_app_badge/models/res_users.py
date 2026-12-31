from odoo import api, models


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model_create_multi
    def create(self, vals_list):
        """
        Summary: New users open the app icons screen after login, unless they get a
                 home action or an explicit is_redirect_home (in the values, in the
                 context defaults or in ir.default)
        Parameters: vals_list - list of value dicts of the users to create
        Return: The created res.users records
        """
        # Defaults from the context and from ir.default, as super() would apply them
        defaults = self.default_get(["action_id", "is_redirect_home"])

        # Explicit True only when nothing else decides: an explicit value is kept by
        # web_responsive's compute
        for vals in vals_list:
            if (
                not vals.get("action_id", defaults.get("action_id"))
                and "is_redirect_home" not in vals
                and "is_redirect_home" not in defaults
            ):
                vals["is_redirect_home"] = True
        return super().create(vals_list)
