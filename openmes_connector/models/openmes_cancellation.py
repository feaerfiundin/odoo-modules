"""Cancelling in Odoo only what OpenMES has confirmed as cancelled.

The user's "Cancel" first holds the work orders in OpenMES, so nobody starts or
goes on with them, and only then asks OpenMES to cancel. An order that has not
started is cancelled at once; for one in production a manager decides, and until
then everything stays "being cancelled". Odoo cancels each document when OpenMES
says its work order is cancelled, never before.

Component orders (semi-finished products) generated for a cancelled order go
with it when nobody has started them and nothing else needs them.
"""

import logging

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .common import (
    CONFIRMED,
    TODO_ACTIVITY,
    in_user_lang,
)
from .openmes_client import CONCURRENCY_ERRORS, OpenmesApiError

_logger = logging.getLogger(__name__)


class OpenmesCancellation(models.Model):
    _name = "openmes.cancellation"
    _description = "Cancellation waiting for OpenMES"
    _order = "id desc"

    state = fields.Selection(
        [
            ("waiting", "Waiting for OpenMES"),
            ("done", "Cancelled"),
            ("rejected", "Rejected"),
            ("releasing", "Releasing"),
        ],
        required=True,
        default="waiting",
        index=True,
    )
    company_id = fields.Many2one("res.company", required=True)
    user_id = fields.Many2one(
        "res.users", "Requested by", required=True, default=lambda self: self.env.user
    )
    root_production_ids = fields.Many2many(
        "mrp.production", "openmes_cancel_root_mo_rel"
    )
    child_production_ids = fields.Many2many(
        "mrp.production", "openmes_cancel_child_mo_rel"
    )
    root_order_ids = fields.Many2many(
        "openmes.work.order", "openmes_cancel_root_wo_rel"
    )
    child_order_ids = fields.Many2many(
        "openmes.work.order", "openmes_cancel_child_wo_rel"
    )
    sale_order_id = fields.Many2one("sale.order", ondelete="cascade")
    last_error = fields.Text(readonly=True)

    # ── Holding ──────────────────────────────────────────────────────────────

    @api.model
    def _hold(self, work_order, only_if_not_started=False):
        """
        Summary: Hold one work order: ``held``, ``started``, ``cancelled``, ``finished``
                 or ``unsent`` (OpenMES never got it). Raises OpenmesApiError.
        Parameters: work_order          - openmes.work.order
                    only_if_not_started - hold only if production has not started
        Return: String
        """
        try:
            data = work_order._openmes_cancel_client()._hold_work_order(
                work_order.name,
                only_if_not_started,
                _("Cancellation requested in Odoo."),
            )
        except OpenmesApiError as exc:
            if exc.status_code == 404 and not work_order.mes_id:
                return "unsent"
            raise
        result = data.get("result")
        order = data.get("work_order") or {}
        if order.get("id") and not work_order.mes_id:
            work_order.mes_id = int(order["id"])
        if result == "finished":
            return (
                "cancelled"
                if order.get("status") in ("CANCELLED", "REJECTED")
                else "finished"
            )
        if result not in ("held", "started"):
            raise OpenmesApiError(_("Unexpected answer from OpenMES."))
        return result

    @api.model
    def _release(self, work_orders):
        """
        Summary: Release holds; returns the work orders it could not release.
        Parameters: work_orders - openmes.work.order
        Return: openmes.work.order
        """
        failed = work_orders.browse()
        for work_order in work_orders:
            try:
                work_order._openmes_cancel_client()._release_work_order(work_order.name)
            except OpenmesApiError as exc:
                work_order.last_error = str(exc)
                failed |= work_order
            else:
                work_order.write({"cancelling": False, "last_error": False})
        return failed

    @api.model
    def _release_later(self, work_orders):
        """
        Summary: Keep trying to release holds that could not be released now.
        Parameters: work_orders - openmes.work.order
        """
        if not work_orders:
            return
        work_orders.sudo().write({"cancelling": True})
        self.sudo().create(
            {
                "state": "releasing",
                "company_id": work_orders[0].company_id.id,
                "root_order_ids": [(6, 0, work_orders.ids)],
            }
        )

    # ── Running a cancellation ───────────────────────────────────────────────

    @api.model
    def _start(
        self,
        root_productions=None,
        child_productions=None,
        root_orders=None,
        child_orders=None,
        sale_order=None,
    ):
        """
        Summary: Everything given is held already. Record it and ask OpenMES to cancel.
        Parameters: root_productions  - mrp.production requested
                    child_productions - mrp.production generated for them
                    root_orders       - openmes.work.order requested
                    child_orders      - openmes.work.order generated
                    sale_order        - sale.order cancelled, if any
        Return: openmes.cancellation
        """
        productions = self.env["mrp.production"]
        orders = self.env["openmes.work.order"]
        root_productions = root_productions or productions
        child_productions = child_productions or productions
        root_orders = root_orders or orders
        child_orders = child_orders or orders
        records = sale_order or root_productions or root_orders
        record = self.sudo().create(
            {
                "company_id": records[0].company_id.id,
                "user_id": self.env.uid,
                "root_production_ids": [(6, 0, root_productions.ids)],
                "child_production_ids": [(6, 0, child_productions.ids)],
                "root_order_ids": [(6, 0, root_orders.ids)],
                "child_order_ids": [(6, 0, child_orders.ids)],
                "sale_order_id": sale_order.id if sale_order else False,
            }
        )
        (root_orders | child_orders).sudo().write({"cancelling": True})
        (root_productions | child_productions).sudo().write(
            {"openmes_cancelling": True}
        )
        if sale_order:
            sale_order.sudo().openmes_cancelling = True
        record._advance()
        return record

    @api.model
    def _cron_advance(self):
        """
        Summary: Cron: advance the open cancellations, each one in a savepoint; an
                 unexpected error is stored on it
        """
        for record in self.search([("state", "in", ("waiting", "releasing"))]):
            try:
                with self.env.cr.savepoint():
                    record.with_company(record.company_id)._advance()
            except CONCURRENCY_ERRORS:
                raise
            except Exception:
                _logger.exception(
                    "OpenMES cancellation %s could not be advanced", record.id
                )
                self.env.invalidate_all()
                record.last_error = _("Unexpected error; see the server log.")

    def _advance(self):
        """
        Summary: Advance one cancellation: release the holds of a turned-down one,
                 otherwise ask OpenMES to cancel the requested orders, then the
                 generated ones, and cancel the documents it confirmed. Skipped while
                 the work orders are being updated elsewhere
        """
        self.ensure_one()
        orders = self.root_order_ids | self.child_order_ids
        if len(orders._openmes_try_lock()) < len(orders):
            return  # being updated elsewhere: the next run takes it
        # An event may have cancelled a work order before this check, which then
        # skips it: it is not waiting for anything any more.
        orders.filtered(
            lambda w: w.state == "cancelled" and w.cancelling
        )._openmes_mark_cancelled()
        if self.state == "releasing":
            failed = self._release(self.root_order_ids | self.child_order_ids)
            if not failed:
                self.state = "rejected"
            self._record_problems(failed)
            return
        # Without a decision on the requested orders, nothing else is cancelled.
        confirmed = True
        for work_order in self.root_order_ids.filtered(
            lambda w: w.state != "cancelled"
        ):
            outcome = self._ask_cancel(work_order)
            if outcome == "refused":
                return self._refuse(work_order)
            confirmed &= outcome == "cancelled"
        if not confirmed:
            self._record_problems(orders)
            return
        for work_order in self.child_order_ids.filtered(
            lambda w: w.state != "cancelled"
        ):
            if self._ask_cancel(work_order) != "cancelled":
                confirmed = False
        problems = self._cancel_confirmed_documents()
        if confirmed and not problems:
            self.state = "done"
        self._record_problems(orders, problems)

    def _record_problems(self, work_orders, problems=()):
        """
        Summary: What keeps this cancellation from finishing, for the problem alerts.
                 Waiting for a manager's decision is not a problem.
        Parameters: work_orders - openmes.work.order
                    problems    - other texts
        """
        errors = [
            f"{w.name}: {w.last_error}"
            for w in work_orders
            if w.state != "cancelled" and w.last_error
        ]
        self.last_error = "\n".join(list(problems) + errors) or False

    def _ask_cancel(self, work_order):
        """
        Summary: ``cancelled``, ``waiting`` or ``refused``.
        Parameters: work_order - openmes.work.order
        Return: String
        """
        client = work_order._openmes_cancel_client()
        requested = (
            work_order.change_request_type == "CANCEL"
            and work_order.change_request_status in ("DRAFT", "SUBMITTED", "APPROVED")
        )
        try:
            if requested:
                data = client._get_work_order_progress(work_order.name)
                work_order.last_error = False
                if data.get("status") in ("CANCELLED", "REJECTED"):
                    work_order._openmes_mark_cancelled()
                    return "cancelled"
                request = next(
                    (
                        r
                        for r in data.get("change_requests") or []
                        if r.get("id") == work_order.change_request_id
                    ),
                    {},
                )
                if data.get("status") == "DONE" or request.get("status") in (
                    "REJECTED",
                    "CANCELLED",
                ):
                    if request.get("status"):
                        work_order.change_request_status = request["status"]
                    return "refused"
                return "waiting"
            data = client._cancel_work_order(work_order.name, _("Cancelled in Odoo."))
        except OpenmesApiError as exc:
            if exc.status_code == 404 and not work_order.mes_id:
                work_order._openmes_mark_cancelled()
                return "cancelled"
            if exc.status_code == 409:
                try:
                    status = client._get_work_order_progress(work_order.name).get(
                        "status"
                    )
                except OpenmesApiError:
                    status = None
                if status in ("CANCELLED", "REJECTED"):
                    work_order._openmes_mark_cancelled()
                    return "cancelled"
                if status == "DONE":
                    return "refused"
            work_order.last_error = str(exc)
            return "waiting"
        if data.get("result") == "cancelled":
            work_order._openmes_mark_cancelled()
            return "cancelled"
        if data.get("result") == "change_requested":
            work_order.write(
                {
                    "change_request_id": int(data.get("change_request_id") or 0),
                    "change_request_type": "CANCEL",
                    "change_request_status": (data.get("change_request") or {}).get(
                        "status"
                    )
                    or "SUBMITTED",
                    "last_error": False,
                }
            )
            work_order._post_on_source(
                _(
                    "OpenMES work order %(order)s is in production: it is on hold "
                    "until a manager "
                    "decides on the cancellation.",
                    order=work_order.name,
                )
            )
            return "waiting"
        work_order.last_error = _("Unexpected answer from OpenMES to the cancellation.")
        return "waiting"

    def _cancel_document(self, record):
        """
        Summary: Cancel a document OpenMES agreed to. Returns why it could not be done:
                 OpenMES cannot be undone, so the attempt is repeated instead of raised.
        Parameters: record - mrp.production or sale.order
        Return: String, or False
        """
        try:
            with self.env.cr.savepoint():
                record.openmes_cancelling = False
                record.with_context(**{CONFIRMED: True})._action_cancel()
        except CONCURRENCY_ERRORS:
            raise
        except Exception as exc:
            self.env.invalidate_all()
            if isinstance(exc, UserError):
                reason = str(exc.args[0]) if exc.args else str(exc)
            else:
                _logger.exception(
                    "%s %s could not be cancelled after OpenMES",
                    record._name,
                    record.id,
                )
                reason = _("Unexpected error; see the server log.")
            problem = _(
                "OpenMES cancelled, but Odoo could not cancel %(document)s: %(error)s",
                document=record.display_name,
                error=reason,
            )
            if problem not in (self.last_error or ""):
                record.message_post(body=problem)
            return problem
        return False

    def _cancel_confirmed_documents(self, productions=None):
        """
        Summary: Cancel the documents whose work orders OpenMES has all cancelled.
                 Returns the problems met.
        Parameters: productions - mrp.production, None for all
        Return: List of strings
        """
        children = self.child_production_ids
        before = children.activity_ids
        problems = []
        if productions is None:
            productions = self.root_production_ids | children
        for production in productions:
            if production.state in ("done", "cancel"):
                production.openmes_cancelling = False
                continue
            if any(
                w._openmes_is_live() or w.cancelling
                for w in production.openmes_work_order_ids
            ):
                continue
            problem = self._cancel_document(production)
            if problem:
                problems.append(problem)
            else:
                production.message_post(body=_("Cancelled: OpenMES confirmed it."))
        # Odoo asks the owners of the component orders to react to the parent's
        # cancellation; nothing is left to do on those cancelled with it.
        children.invalidate_recordset(["activity_ids"])
        warning = self.env.ref("mail.mail_activity_data_warning")
        (
            children.filtered(lambda p: p.state == "cancel").activity_ids - before
        ).filtered(lambda a: a.automated and a.activity_type_id == warning).unlink()
        # Not repeated while a document that failed is being tried again.
        for work_order in self.root_order_ids.filtered(
            lambda w: w.state == "cancelled" and not problems
        ):
            work_order._post_on_source(
                _("OpenMES work order %(order)s was cancelled.", order=work_order.name)
            )
        sale = self.sale_order_id
        orders = self.root_order_ids | self.child_order_ids
        if (
            sale
            and sale.openmes_cancelling
            and not orders.filtered(lambda w: w.state != "cancelled")
        ):
            problem = self._cancel_document(sale)
            if problem:
                problems.append(problem)
        return problems

    def _refuse(self, work_order):
        """
        Summary: The requested cancellation was turned down: put everything back.
        Parameters: work_order - openmes.work.order turned down
        """
        orders = self.root_order_ids | self.child_order_ids
        failed = self._release(orders.filtered(lambda w: w.state != "cancelled"))
        self.state = "releasing" if failed else "rejected"
        (
            self.root_production_ids | self.child_production_ids
        ).openmes_cancelling = False
        if self.sale_order_id:
            self.sale_order_id.openmes_cancelling = False
        cancelled = orders.filtered(lambda w: w.state == "cancelled")
        if cancelled:
            self._cancel_confirmed_documents(self.root_production_ids)
        record = work_order.production_id or work_order._source_document()
        note = _(
            "OpenMES did not cancel work order %(order)s. Nothing was cancelled and "
            "the orders "
            "put on hold are released.",
            order=work_order.name,
        )
        if cancelled:
            note = _(
                "OpenMES did not cancel work order %(order)s. Work orders "
                "%(cancelled)s were already "
                "cancelled; the others put on hold are released.",
                order=work_order.name,
                cancelled=", ".join(cancelled.mapped("name")),
            )
        record.sudo().activity_schedule(
            TODO_ACTIVITY,
            user_id=self.user_id.id,
            openmes_until_cancelled=True,
            summary=_("Cancellation refused by OpenMES"),
            note=Markup("<p>%s</p>") % note,
        )

    # ── Checking the component orders ────────────────────────────────────────

    @api.model
    def _hold_idle(self, productions):
        """
        Summary: Check each MO and hold those nobody has started. Returns ``({mo id:
                 (blocker, step details)}, {"held": …, "unsent": …})``.
        Parameters: productions - mrp.production
        Return: Tuple (dict, dict)
        """
        report = {}
        orders = {
            key: self.env["openmes.work.order"].sudo() for key in ("held", "unsent")
        }
        try:
            for production in productions.sudo():
                blocker, details = False, []
                if production.state == "done":
                    blocker = _("already done")
                elif production.openmes_cancelling:
                    blocker = _("already being cancelled")
                elif (
                    production.state in ("progress", "to_close")
                    or production.qty_producing
                    or any(
                        m.picked and m.quantity
                        for m in production.move_raw_ids
                        if m.state != "cancel"
                    )
                ):
                    blocker = _("production has started in Odoo")
                work_orders = production.openmes_work_order_ids.filtered(
                    lambda w: w.state != "cancelled"
                )
                if not work_orders:
                    details.append(_("not in OpenMES"))
                for work_order in work_orders:
                    if blocker:
                        details.append(self._describe(work_order))
                        continue
                    result = self._hold(work_order, only_if_not_started=True)
                    if result == "unsent":
                        orders["unsent"] |= work_order
                        details.append(
                            _(
                                "%(order)s: not sent to OpenMES yet",
                                order=work_order.name,
                            )
                        )
                        continue
                    if result == "held":
                        orders["held"] |= work_order
                    elif result == "cancelled":
                        work_order._openmes_mark_cancelled()
                    else:
                        blocker = _("production has started in OpenMES")
                    details.append(self._describe(work_order))
                report[production.id] = (blocker, details)
        except OpenmesApiError:
            # The caller cannot know what was held here: undo it before giving up.
            self._release(orders["held"])
            raise
        return report, orders

    @api.model
    def _describe(self, work_order):
        """
        Summary: One line on a work order and every one of its steps, from OpenMES.
        Parameters: work_order - openmes.work.order
        Return: String
        """
        data = work_order._openmes_cancel_client()._get_work_order_progress(
            work_order.name
        )
        statuses = dict(
            work_order._fields["mes_status"]._description_selection(
                in_user_lang(work_order).env
            )
        )
        step_statuses = {
            "PENDING": _("Pending"),
            "READY": _("Ready"),
            "IN_PROGRESS": _("In progress"),
            "DONE": _("Done"),
            "SKIPPED": _("Skipped"),
        }
        operations = data.get("operations") or []
        if operations:
            phases = _(
                "steps completed %(done)s of %(total)s (%(steps)s)",
                done=sum(1 for step in operations if step.get("status") == "DONE"),
                total=len(operations),
                steps="; ".join(
                    "{}. {}: {}".format(  # noqa: UP032 (f-strings break the .pot export)
                        step.get("step_number"),
                        step.get("name"),
                        step_statuses.get(step.get("status"), step.get("status")),
                    )
                    for step in operations
                ),
            )
        else:
            phases = _("no production step opened yet")
        return _(
            "%(order)s: %(status)s, produced %(produced)s, %(phases)s",
            order=work_order.name,
            status=statuses.get(data.get("status"), data.get("status")),
            produced=format(float(data.get("produced_qty") or 0.0), "g"),
            phases=phases,
        )

    @api.model
    def _pick(self, leaving_roots, candidates, report, sale_order=None):
        """
        Summary: The MOs that go: idle, and everything they make was for orders that go.
        Parameters: leaving_roots - mrp.production that go
                    candidates    - mrp.production generated
                    report        - result of _hold_idle
                    sale_order    - sale.order cancelled, if any
        Return: mrp.production
        """
        idle = candidates.filtered(lambda p: p.id in report and not report[p.id][0])
        cancel = candidates.browse()
        while True:
            leaving = leaving_roots | cancel
            more = (idle - cancel).filtered(
                lambda p, leaving=leaving: not p._openmes_other_consumer(
                    leaving, sale_order
                )
            )
            if not more:
                break
            cancel |= more
        for production in idle - cancel:
            consumer = production._openmes_other_consumer(
                leaving_roots | cancel, sale_order
            )
            report[production.id] = (
                _("also needed by %(order)s", order=consumer),
                report[production.id][1],
            )
        return cancel
