from collections import Counter

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..lib.actions import form_action

FOCUS_PARAM = "startup_setup.focus_step"


class StartupSetupPlan(models.Model):
    """An imported module list: its modules and their dependencies in install order."""

    _name = "startup.setup.plan"
    _description = "Module setup plan"
    _order = "id desc"

    name = fields.Char(required=True)
    filename = fields.Char(readonly=True)
    step_ids = fields.One2many("startup.setup.step", "plan_id")
    import_errors = fields.Text(
        readonly=True, help="Lines of the file that are not module names."
    )
    count_total = fields.Integer(compute="_compute_counts")
    count_pending = fields.Integer(compute="_compute_counts")
    count_configure = fields.Integer(compute="_compute_counts")
    count_done = fields.Integer(compute="_compute_counts")
    count_problem = fields.Integer(compute="_compute_counts")
    next_step_id = fields.Many2one("startup.setup.step", compute="_compute_counts")
    batch_size = fields.Integer(
        "Modules per batch",
        default=10,
        help="How many modules 'Install the next modules' installs together. "
        "Keep it small in production: the whole batch must finish within the "
        "worker time limit (limit_time_real) and a failure rolls back all of it.",
    )

    @api.depends("step_ids.state", "step_ids.sequence")
    def _compute_counts(self):
        """
        Summary: Number of steps per state and the next step to install
        """
        for plan in self:
            states = Counter(plan.step_ids.mapped("state"))
            plan.count_total = len(plan.step_ids)
            plan.count_pending = states["pending"]
            plan.count_configure = states["configure"]
            plan.count_done = states["done"]
            plan.count_problem = states["missing"] + states["blocked"]
            plan.next_step_id = plan._pending_steps()[:1]

    def _pending_steps(self):
        """
        Summary: Steps still to install, in install order
        Return: startup.setup.step
        """
        return self.step_ids.sorted("sequence").filtered(lambda s: s.state == "pending")

    def action_install_next(self):
        """
        Summary: Install the first module still to install (its dependencies come before
                 it); raise UserError when none is left
        Return: Action of the install
        """
        self.ensure_one()
        if not self.next_step_id:
            raise UserError(_("Every installable module of this plan is installed."))
        return self.next_step_id.action_install()

    def action_install_batch(self):
        """
        Summary: Install the next modules to install together (batch_size of them);
                 raise UserError when batch_size is below 1 or none is left
        Return: Action of the install
        """
        self.ensure_one()
        if self.batch_size < 1:
            raise UserError(_("Set how many modules to install together (at least 1)."))
        steps = self._pending_steps()[: self.batch_size]
        if not steps:
            raise UserError(_("Every installable module of this plan is installed."))
        return steps._install(focus="plan:%d" % self.id)

    def action_refresh_guides(self):
        """
        Summary: Add the checklist lines of guides added after the import
        Return: True
        """
        self.step_ids._sync_checks()
        return True

    def _open_steps(self, states):
        """
        Summary: List of the steps of this plan in some states, grouped by area
        Parameters: states - list of step states
        Return: Dict of the window action
        """
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "startup_setup.action_startup_setup_step"
        )
        action["domain"] = [("plan_id", "=", self.id), ("state", "in", states)]
        action["context"] = {"search_default_group_area": 1}
        return action

    def action_open_pending(self):
        """
        Summary: Counter button: steps to install
        Return: Dict of the window action
        """
        return self._open_steps(["pending"])

    def action_open_configure(self):
        """
        Summary: Counter button: steps to configure
        Return: Dict of the window action
        """
        return self._open_steps(["configure"])

    def action_open_done(self):
        """
        Summary: Counter button: steps done
        Return: Dict of the window action
        """
        return self._open_steps(["done"])

    def action_open_problem(self):
        """
        Summary: Counter button: steps missing or blocked
        Return: Dict of the window action
        """
        return self._open_steps(["missing", "blocked"])

    @api.model
    def _action_open_current(self):
        """
        Summary: Action of the menu entry and of the reload after an install: the step
                 installed alone, if it needs configuring; the plan of the last install;
                 otherwise the latest plan (or the import wizard). The stored focus is
                 cleared
        Return: Dict of the action
        """
        params = self.env["ir.config_parameter"].sudo()
        kind, _sep, ident = (params.get_param(FOCUS_PARAM) or "").partition(":")
        params.set_param(FOCUS_PARAM, "")
        ident = int(ident) if ident.isdigit() else 0
        step = (
            self.env["startup.setup.step"]
            .browse(ident if kind == "step" else 0)
            .exists()
        )
        if step and step.state == "configure":
            return step._form_action()
        plan = (
            step.plan_id
            or self.browse(ident if kind == "plan" else 0).exists()
            or self.search([], limit=1)
        )
        if not plan:
            return self.env["ir.actions.actions"]._for_xml_id(
                "startup_setup.action_startup_setup_import"
            )
        return form_action(self._name, plan.id)
