from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    session_guard_no_timeout_user_ids = fields.Many2many(
        "res.users",
        "auth_session_guard_no_timeout_rel",
        "company_id",
        "user_id",
        string="Users Without Idle Timeout",
    )
    session_guard_no_limit_user_ids = fields.Many2many(
        "res.users",
        "auth_session_guard_no_limit_rel",
        "company_id",
        "user_id",
        string="Users Without Session Limit",
    )
