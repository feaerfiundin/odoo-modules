import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)


class OpenmesCostUpdate(models.Model):
    """A cost change of a product: applied by itself, or proposed to a manager."""

    _name = "openmes.cost.update"
    _description = "OpenMES Product Cost Update"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "create_date desc, id desc"
    _rec_name = "product_id"

    product_id = fields.Many2one(
        "product.product", required=True, readonly=True, index=True, ondelete="cascade"
    )
    company_id = fields.Many2one(
        "res.company",
        required=True,
        readonly=True,
        index=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    state = fields.Selection(
        [
            ("pending", "To approve"),
            ("applied", "Applied"),
            ("rejected", "Rejected"),
            ("superseded", "Replaced"),
        ],
        required=True,
        default="pending",
        readonly=True,
        index=True,
        tracking=True,
    )
    mode = fields.Selection(
        [("auto", "Automatic"), ("manual", "Approved by a person")],
        readonly=True,
        help="How an applied change was decided.",
    )
    order_count = fields.Integer(
        "Orders", readonly=True, help="Orders in the window the median rests on."
    )
    median_cost = fields.Monetary(
        "Median cost", readonly=True, currency_field="currency_id"
    )
    mean_cost = fields.Monetary(
        "Mean cost", readonly=True, currency_field="currency_id"
    )
    old_cost = fields.Monetary(
        "Previous cost", readonly=True, currency_field="currency_id"
    )
    new_cost = fields.Monetary("New cost", readonly=True, currency_field="currency_id")
    variation_pct = fields.Float("Change (%)", readonly=True, digits=(16, 2))
    reason = fields.Char(readonly=True)
    decided_by = fields.Many2one("res.users", readonly=True)
    decided_on = fields.Datetime(readonly=True)

    # ── Engine ───────────────────────────────────────────────────────────────

    @api.model
    def _recompute(self, products, company=None):
        """
        Summary: Recompute the cost of each product from its settled work orders. Never
                 raises: a failure for one product is logged and the others go on,
                 because this runs inside the fetch of a settlement
        Parameters: products - product.product
                    company  - res.company, the current one by default
        """
        company = company or self.env.company
        for product in products:
            try:
                with self.env.cr.savepoint():
                    self._recompute_product(product, company)
            except Exception:
                _logger.exception("OpenMES costing of product %s failed", product.id)

    @api.model
    def _recompute_product(self, product, company):
        """
        Summary: Recompute the cost of one product: no change (waiting proposals are
                 replaced), an automatic update, or a proposal (a waiting one is
                 refreshed, its to-do too when the figures change)
        Parameters: product - product.product
                    company - res.company
        Return: The openmes.cost.update applied or proposed, empty when nothing changes
        """
        # Unit costs of the orders that count
        config = self.env["openmes.costing.config"]._get(company)
        if not config.enabled:
            return self.browse()
        values = config._unit_costs(product)
        if not values:
            return self.browse()

        # Statistics and decision against the current cost
        precision = self.env["decimal.precision"].precision_get("Product Price")
        median, mean = config._stats(values)
        median, mean = round(median, precision), round(mean, precision)
        current = self._product_cost(product, company)
        action, reason = config._decide(len(values), current, median)

        pending = self.sudo().search(
            [
                ("product_id", "=", product.id),
                ("company_id", "=", company.id),
                ("state", "=", "pending"),
            ]
        )
        vals = {
            "order_count": len(values),
            "median_cost": median,
            "mean_cost": mean,
            "old_cost": current,
            "new_cost": median,
            "variation_pct": (median - current) / current * 100 if current else 0.0,
            "reason": reason,
        }

        # Nothing to change: waiting proposals are replaced
        if action == "none":
            pending.write({"state": "superseded", "reason": reason})
            pending.activity_unlink(["mail.mail_activity_data_todo"])
            return self.browse()

        # Within the tolerance: applied at once, waiting proposals replaced
        if action == "apply":
            pending.write(
                {"state": "superseded", "reason": _("Replaced by an automatic update.")}
            )
            pending.activity_unlink(["mail.mail_activity_data_todo"])
            update = self._create_update(
                product,
                company,
                vals,
                state="applied",
                mode="auto",
                decided_on=fields.Datetime.now(),
            )
            update._apply_cost()
            return update

        # A proposal: refresh the waiting one, or create it
        if pending:
            proposal, others = pending[0], pending - pending[0]
            shown = (
                "order_count",
                "median_cost",
                "old_cost",
                "reason",
            )  # what its to-do says
            before = [proposal[name] for name in shown]
            proposal.write(vals)
            others.write(
                {"state": "superseded", "reason": _("Replaced by a newer proposal.")}
            )
            others.activity_unlink(["mail.mail_activity_data_todo"])

            # The proposal now rests on other figures: its to-do says the new ones. Same
            # figures: the to-do stays as it is.
            if [proposal[name] for name in shown] != before:
                proposal.activity_unlink(["mail.mail_activity_data_todo"])
                proposal._notify_proposal()
            return proposal
        update = self._create_update(product, company, vals, state="pending")
        update._notify_proposal()
        return update

    @api.model
    def _product_cost(self, product, company):
        """
        Summary: Current cost of a product in a company
        Parameters: product - product.product
                    company - res.company
        Return: Float
        """
        return product.with_company(company).sudo().standard_price

    @api.model
    def _create_update(self, product, company, vals, **extra):
        """
        Summary: Create a cost update of a product (sudo)
        Parameters: product - product.product
                    company - res.company
                    vals    - figures of the update
                    extra   - state, mode, decision date
        Return: The openmes.cost.update
        """
        return self.sudo().create(
            dict(vals, product_id=product.id, company_id=company.id, **extra)
        )

    def _apply_cost(self):
        """
        Summary: Write the new cost on the product, log it and send it to OpenMES
        """
        for update in self:
            update.product_id.with_company(update.company_id).sudo().write(
                {"standard_price": update.new_cost}
            )
            update.message_post(
                body=_(
                    "Cost of %(product)s changed from %(old)s to %(new)s (%(reason)s)",
                    product=update.product_id.display_name,
                    old=update.old_cost,
                    new=update.new_cost,
                    reason=update.reason,
                )
            )
            update._push_to_openmes()

    def _push_to_openmes(self):
        """
        Summary: Send the new cost to OpenMES as the price of a material: only a
                 component (used in a bill of materials) has one. A failure is logged
                 and noted on the update; the daily sync sends it later
        """
        self.ensure_one()
        product = self.product_id
        if not self.company_id.openmes_enabled:
            return
        if (
            not self.env["mrp.bom.line"]
            .sudo()
            .search_count([("product_id", "=", product.id)], limit=1)
        ):
            return
        try:
            with self.env.cr.savepoint():
                self.env["openmes.sync"].sudo().with_company(
                    self.company_id
                )._sync_materials(product)
        except Exception:
            _logger.exception(
                "Sending the new cost of product %s to OpenMES failed", product.id
            )
            self.message_post(
                body=_(
                    "The new cost could not be sent to OpenMES now; the next daily "
                    "sync will send it."
                )
            )

    def _manager(self):
        """
        Summary: User who gets the to-do of a proposal: a manufacturing manager of the
                 company, otherwise the administrator
        Return: res.users
        """
        group = self.env.ref("mrp.group_mrp_manager")
        users = (
            self.env["res.users"]
            .sudo()
            .search(
                [
                    ("groups_id", "in", group.id),
                    ("company_ids", "in", self.company_id.id),
                ],
                limit=1,
            )
        )
        return users or self.env.ref("base.user_admin")

    def _notify_proposal(self):
        """
        Summary: To-do for the manager with the median, the orders, the current cost and
                 the reason
        """
        for update in self:
            update.activity_schedule(
                "mail.mail_activity_data_todo",
                summary=_("Approve the new cost of %s", update.product_id.display_name),
                note=_(
                    "Median %(median)s over %(count)s order(s), current cost %(old)s. "
                    "%(reason)s",
                    median=update.median_cost,
                    count=update.order_count,
                    old=update.old_cost,
                    reason=update.reason,
                ),
                user_id=update._manager().id,
            )

    # ── Decisions ────────────────────────────────────────────────────────────

    def _check_manager(self):
        """
        Summary: Raise AccessError unless the user is a manufacturing manager
        """
        if not self.env.user.has_group("mrp.group_mrp_manager"):
            raise AccessError(
                _("Only manufacturing managers can approve or reject a cost change.")
            )

    def action_approve(self):
        """
        Summary: Button "Approve": apply the proposed cost, with the previous cost and
                 the change read now. Raise UserError for a change that is not waiting
        """
        self._check_manager()
        for update in self:
            if update.state != "pending":
                raise UserError(
                    _("Only a change waiting for approval can be approved.")
                )
            current = self._product_cost(update.product_id, update.company_id)
            update.sudo().write(
                {
                    "state": "applied",
                    "mode": "manual",
                    "decided_by": self.env.user.id,
                    "decided_on": fields.Datetime.now(),
                    "old_cost": current,
                    "variation_pct": (update.new_cost - current) / current * 100
                    if current
                    else 0.0,
                }
            )
            update.sudo()._apply_cost()
            update.sudo().activity_unlink(["mail.mail_activity_data_todo"])

    def action_reject(self):
        """
        Summary: Button "Reject": the cost stays. Raise UserError for a change that is
                 not waiting
        """
        self._check_manager()
        for update in self:
            if update.state != "pending":
                raise UserError(
                    _("Only a change waiting for approval can be rejected.")
                )
            update.sudo().write(
                {
                    "state": "rejected",
                    "decided_by": self.env.user.id,
                    "decided_on": fields.Datetime.now(),
                }
            )
            update.sudo().message_post(body=_("Rejected by %s.", self.env.user.name))
            update.sudo().activity_unlink(["mail.mail_activity_data_todo"])
