from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    auto_check_out_at_shift_end = fields.Boolean(
        related="company_id.auto_check_out_at_shift_end", readonly=False
    )
    attendance_break_fix = fields.Boolean(
        related="company_id.attendance_break_fix", readonly=False
    )
    attendance_break_fix_delay = fields.Integer(
        related="company_id.attendance_break_fix_delay", readonly=False
    )
    attendance_break_fix_grace = fields.Integer(
        related="company_id.attendance_break_fix_grace", readonly=False
    )
    attendance_double_badge_delay = fields.Integer(
        related="company_id.attendance_double_badge_delay", readonly=False
    )
    attendance_next_day_fix = fields.Boolean(
        related="company_id.attendance_next_day_fix", readonly=False
    )
    attendance_anomaly_activity = fields.Boolean(
        related="company_id.attendance_anomaly_activity", readonly=False
    )
    attendance_overtime_step = fields.Integer(
        related="company_id.attendance_overtime_step", readonly=False
    )
    attendance_lateness_step = fields.Integer(
        related="company_id.attendance_lateness_step", readonly=False
    )
