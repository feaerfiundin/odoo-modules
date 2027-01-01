from odoo.tests import tagged
from odoo.tools import mute_logger

from ..models.common import MAX_AUTO_ATTEMPTS
from ..models.openmes_client import OpenmesApiError
from .common import FakeResponse, OpenmesCase, import_report

CLIENT_LOGGER = "odoo.addons.openmes_connector.models.openmes_client"
PULL_LOGGER = "odoo.addons.openmes_connector.models.openmes_work_order_pull"


@tagged("post_install", "-at_install")
class TestOpenmesClient(OpenmesCase):
    """Answers of OpenMES that do not follow the documented shape: each one is an
    OpenmesApiError for the user, never a Python error in the cron or the button."""

    def setUp(self):
        """
        Summary: Client of the configured test company
        """
        super().setUp()
        self.client = self.env["openmes.client"]

    @mute_logger(CLIENT_LOGGER)
    def test_422_with_errors_as_list(self):
        """
        Summary: A 422 whose "errors" is a list (not a dict of fields) still gives the
                 messages to the user
        """
        with self.mock_openmes(
            FakeResponse(422, {"message": "invalid", "errors": ["bad row", "bad qty"]})
        ):
            with self.assertRaises(OpenmesApiError) as caught:
                self.client._request("POST", "/orders/import", payload={})
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("bad row", str(caught.exception))
        self.assertIn("bad qty", str(caught.exception))

    @mute_logger(CLIENT_LOGGER)
    def test_422_with_field_errors_as_text(self):
        """
        Summary: A field whose errors are one string is not split into characters
        """
        with self.mock_openmes(
            FakeResponse(422, {"errors": {"qty": "must be positive"}})
        ):
            with self.assertRaises(OpenmesApiError) as caught:
                self.client._request("POST", "/orders/import", payload={})
        self.assertIn("qty: must be positive", str(caught.exception))

    def test_import_report_with_non_numeric_counts(self):
        """
        Summary: Counters that are not numbers are read as 0, the rows are kept
        """
        with self.mock_openmes(
            FakeResponse(
                200,
                {
                    "data": {
                        "imported": "many",
                        "updated": None,
                        "skipped": [1],
                        "errors": [{"row": 0, "message": "x"}],
                    }
                },
            )
        ):
            report = self.client._post_import("/orders/import", {})
        self.assertEqual(
            (report["imported"], report["updated"], report["skipped"]), (0, 0, 0)
        )
        self.assertEqual(len(report["errors"]), 1)

    @mute_logger(CLIENT_LOGGER)
    def test_export_with_repeated_cursor(self):
        """
        Summary: An export that answers the same cursor again stops with an error
                 instead of reading the same page for ever
        """
        page = {"data": [{"id": 1}], "meta": {"next_cursor": "c1"}}
        with self.mock_openmes(FakeResponse(200, page), FakeResponse(200, page)):
            with self.assertRaises(OpenmesApiError):
                list(self.client._iter_export("/lines/export"))

    def _queued_cancellation(self):
        """
        Summary: Work order of a confirmed sale order, known to OpenMES, whose
                 cancellation is queued
        Return: openmes.work.order
        """
        order = self._create_order([(self.bread, 5, {})])
        order.action_confirm()
        work_order = order.openmes_work_order_ids
        work_order.write({"state": "sent", "mes_id": 77, "mes_status": "IN_PROGRESS"})
        work_order._openmes_queue_cancellation()
        return work_order

    def test_send_with_non_numeric_id(self):
        """
        Summary: A row of the import report whose id is not a number fails only that
                 order, which is sent again later; the other order keeps its result
        """
        order = self._create_order([(self.bread, 5, {}), (self.cake, 2, {})])
        order.action_confirm()
        bread, cake = order.openmes_work_order_ids.sorted("id")
        response = import_report(
            imported=2,
            results=[
                {"row": 1, "id": "abc", "action": "created"},
                {"row": 2, "id": 502, "action": "created"},
            ],
        )
        with self.mock_openmes(response):
            (bread | cake)._openmes_send()
        self.assertEqual(bread.state, "error")
        self.assertEqual(bread.last_error, "Unexpected answer from OpenMES.")
        self.assertEqual((cake.state, cake.mes_id), ("sent", 502))

    def test_cancellation_with_non_numeric_id(self):
        """
        Summary: A cancellation answer whose ids are not numbers changes nothing and
                 counts an attempt
        """
        work_order = self._queued_cancellation()
        response = FakeResponse(
            200, {"data": {"result": "cancelled", "work_order": {"id": "x"}}}
        )
        with self.mock_openmes(response):
            work_order._openmes_send_cancellations()
        self.assertTrue(work_order.pending_cancel)
        self.assertEqual(work_order.state, "sent")
        self.assertEqual(work_order.attempt_count, 1)
        self.assertEqual(
            work_order.last_error, "Unexpected answer from OpenMES to the cancellation."
        )

    def test_cancellation_with_unknown_result_stops_after_the_attempts(self):
        """
        Summary: An unknown result counts an attempt, so the cron stops asking after
                 MAX_AUTO_ATTEMPTS instead of asking for ever
        """
        work_order = self._queued_cancellation()
        work_order.attempt_count = MAX_AUTO_ATTEMPTS - 1
        with self.mock_openmes(FakeResponse(200, {"data": {"result": "later"}})):
            self.env["openmes.work.order"]._cron_openmes_send()
        self.assertEqual(work_order.attempt_count, MAX_AUTO_ATTEMPTS)
        # No call is queued: mock_openmes fails on an unexpected request.
        with self.mock_openmes():
            self.env["openmes.work.order"]._cron_openmes_send()
        self.assertTrue(work_order.pending_cancel)

    @mute_logger(PULL_LOGGER)
    def test_status_pull_skips_a_malformed_row(self):
        """
        Summary: A row of the status feed with values of the wrong type (a quantity that
                 is not a number, an order number that is a list) is skipped: the other
                 rows are applied and the pull date advances, so one row never blocks
                 the statuses of the company for good
        """
        order = self._create_order([(self.bread, 5, {}), (self.cake, 2, {})])
        order.action_confirm()
        bread, cake = order.openmes_work_order_ids.sorted("id")
        (bread | cake).write(
            {"state": "sent", "mes_status": "PENDING", "sent_date": "2026-11-01 08:00"}
        )
        rows = [
            {
                "order_no": bread.name,
                "status": "IN_PROGRESS",
                "produced_qty": "abc",
                "updated_at": "2026-11-02T09:00:00Z",
            },
            {"order_no": [cake.name], "status": "DONE"},
            {
                "order_no": cake.name,
                "status": "IN_PROGRESS",
                "produced_qty": 1,
                "updated_at": "2026-11-02T10:00:00Z",
            },
        ]
        page = FakeResponse(200, {"data": rows, "meta": {"next_cursor": None}})
        with self.mock_openmes(page):
            self.env["openmes.work.order"]._cron_openmes_pull_status()
        self.assertEqual(bread.mes_status, "PENDING")
        self.assertEqual((cake.mes_status, cake.produced_qty), ("IN_PROGRESS", 1.0))
        self.assertEqual(
            str(self.env.company.sudo().openmes_status_since), "2026-11-02 10:00:00"
        )

    @mute_logger(PULL_LOGGER)
    def test_change_request_pull_skips_a_malformed_row(self):
        """
        Summary: A change request whose id is a list is skipped, the next one applied
        """
        work_order = self._queued_cancellation()
        work_order.write(
            {
                "pending_cancel": False,
                "change_request_id": 12,
                "change_request_type": "CANCEL",
                "change_request_status": "SUBMITTED",
            }
        )
        rows = [
            {"id": [12], "status": "REJECTED"},
            {"id": 12, "status": "APPROVED", "updated_at": "2026-11-02T10:00:00Z"},
        ]
        page = FakeResponse(200, {"data": rows, "meta": {"next_cursor": None}})
        with self.mock_openmes(page):
            self.env["openmes.work.order"].with_company(
                self.env.company
            )._openmes_pull_change_requests(self.client)
        self.assertEqual(work_order.change_request_status, "APPROVED")

    def test_stock_document_quantity_must_be_finite(self):
        """
        Summary: A quantity "nan" or "inf" is kept as an invalid quantity (booking
                 then says it is not a number), never stored as a number
        """
        Document = self.env["openmes.stock.document"]
        row = {
            "id": 5,
            "type": "ISSUE",
            "lines": [
                {"material_code": "X", "quantity": "nan"},
                {"material_code": "Y", "quantity": 1e400},
                {"material_code": "Z", "quantity": "2.5"},
            ],
        }
        lines = [
            vals
            for _cmd, _id, vals in Document._openmes_header_vals(row)["line_ids"][1:]
        ]
        self.assertEqual(
            [(vals["quantity"], vals["invalid_quantity"]) for vals in lines],
            [(0.0, "nan"), (0.0, "inf"), (2.5, False)],
        )
