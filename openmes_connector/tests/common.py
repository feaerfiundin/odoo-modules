import json
from contextlib import contextmanager
from unittest.mock import patch

import requests

from odoo.tests.common import TransactionCase

REQUEST_PATH = "odoo.addons.openmes_connector.models.openmes_client.requests.request"
API_URL = "https://mes.example.test"
API_KEY = "omk_" + "a" * 40


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        """
        Summary: Fake HTTP answer
        Parameters: status_code - HTTP status
                    body        - JSON body, None for an answer without JSON
        """
        self.status_code = status_code
        self._body = body

    def json(self):
        """
        Summary: Copy of the body, as requests would parse it; raise ValueError without
                 a body
        Return: Dict or list
        """
        if self._body is None:
            raise ValueError("no body")
        return json.loads(json.dumps(self._body))


def import_report(
    imported=0, updated=0, skipped=0, errors=None, status=None, results=None, rows=None
):
    """
    Summary: Answer of an OpenMES import (207 when there are errors)
    Parameters: imported - rows created
                updated  - rows updated
                skipped  - rows skipped
                errors   - row errors
                status   - HTTP status, computed by default
                results  - per-row results
                rows     - per-row report
    Return: FakeResponse
    """
    errors = errors or []
    data = {
        "imported": imported,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
    }
    if results is not None:
        data["results"] = results
    if rows is not None:
        data["rows"] = rows
    return FakeResponse(status or (207 if errors else 200), {"data": data})


def lines_page(rows, next_cursor=None):
    """
    Summary: One page of a cursor-paginated export
    Parameters: rows        - rows of the page
                next_cursor - cursor of the next page, None on the last one
    Return: FakeResponse
    """
    return FakeResponse(200, {"data": rows, "meta": {"next_cursor": next_cursor}})


class FakeMes:
    """The work orders OpenMES knows, answering hold / release / cancel / show."""

    def __init__(self, work_orders):
        """
        Summary: Fake OpenMES knowing these work orders, all pending and not held
        Parameters: work_orders - openmes.work.order
        """
        self.orders = {
            w.name: {
                "status": "PENDING",
                "steps": ["PENDING"],
                "held": False,
                "requests": [],
            }
            for w in work_orders
        }
        self.calls = []
        self.down = set()

    def set(self, record, **vals):
        """
        Summary: Change what OpenMES holds for the work order of a record
        Parameters: record - openmes.work.order, or a document with one work order
                    vals   - status, steps, held, requests
        """
        self.orders[
            record.openmes_work_order_ids.name
            if record._name != "openmes.work.order"
            else record.name
        ].update(vals)

    def get(self, record):
        """
        Summary: What OpenMES holds for the work order of a document
        Parameters: record - document with one work order
        Return: Dict
        """
        return self.orders[record.openmes_work_order_ids.name]

    def __call__(self, method, url, **kwargs):
        """
        Summary: Answer a request (show, hold, release or cancel) like OpenMES; the
                 actions in down fail with a connection error
        Parameters: method - HTTP method
                    url    - URL of the request
                    kwargs - other arguments of requests.request
        Return: FakeResponse
        """
        path = url.split("/work-orders/")[1].split("/")
        name, action = path[0], path[1] if len(path) > 1 else "show"
        self.calls.append((action, name))
        if action in self.down or (action, name) in self.down:
            raise requests.ConnectionError("down")
        order = self.orders[name]
        status = order["status"]
        summary = {"id": 1, "order_no": name, "status": status}
        started = status not in ("PENDING", "ACCEPTED") or any(
            s in ("IN_PROGRESS", "DONE") for s in order["steps"]
        )
        if action == "show":
            return FakeResponse(
                200,
                {
                    "data": dict(
                        summary,
                        produced_qty=0,
                        change_requests=order["requests"],
                        operations=[
                            {"step_number": i, "name": f"Step {i}", "status": s}
                            for i, s in enumerate(order["steps"], 1)
                        ],
                    )
                },
            )
        if action == "hold":
            if status in ("DONE", "CANCELLED"):
                return FakeResponse(
                    200, {"data": {"result": "finished", "work_order": summary}}
                )
            if started and kwargs["json"]["only_if_not_started"]:
                return FakeResponse(
                    200, {"data": {"result": "started", "work_order": summary}}
                )
            order["held"] = True
            return FakeResponse(
                200, {"data": {"result": "held", "work_order": summary}}
            )
        if action == "release":
            order["held"] = False
            return FakeResponse(
                200, {"data": {"result": "released", "work_order": summary}}
            )
        if started:
            order["requests"] = [{"id": 5, "status": "SUBMITTED"}]
            return FakeResponse(
                202,
                {
                    "data": {
                        "result": "change_requested",
                        "change_request_id": 5,
                        "change_request": {"status": "SUBMITTED"},
                    }
                },
            )
        order.update(status="CANCELLED", held=False)
        return FakeResponse(
            200, {"data": {"result": "cancelled", "work_order": summary}}
        )


class OpenmesCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: OpenMES enabled on the company, two lines, a customer, two components
                 (one lot-tracked), bread with a BoM, cake on line L2, a service
        """
        super().setUpClass()

        # The crons of the module as installed: active. A copy of a database can
        # have them switched off, and an inactive cron ignores _trigger().
        cron_ids = (
            cls.env["ir.model.data"]
            .search([("module", "=", "openmes_connector"), ("model", "=", "ir.cron")])
            .mapped("res_id")
        )
        cls.env["ir.cron"].browse(cron_ids).write({"active": True})
        cls.uom_unit = cls.env.ref("uom.product_uom_unit")
        cls.uom_dozen = cls.env.ref("uom.product_uom_dozen")
        cls.uom_kg = cls.env.ref("uom.product_uom_kgm")
        cls.uom_gram = cls.env.ref("uom.product_uom_gram")

        cls.line_l1 = cls.env["openmes.line"].create({"code": "L1", "name": "Line one"})
        cls.line_l2 = cls.env["openmes.line"].create({"code": "L2", "name": "Line two"})
        cls.env.company.write(
            {
                "openmes_enabled": True,
                "openmes_api_url": API_URL,
                "openmes_api_key": API_KEY,
                "openmes_default_line_id": cls.line_l1.id,
                "openmes_order_prefix": "ODOO",
            }
        )

        cls.partner = cls.env["res.partner"].create({"name": "Bakery Customer"})
        cls.flour = cls.env["product.product"].create(
            {
                "name": "Rye flour",
                "default_code": "FLOUR-01",
                "is_storable": True,
                "uom_id": cls.uom_kg.id,
                "uom_po_id": cls.uom_kg.id,
                "standard_price": 2.5,
            }
        )
        cls.yeast = cls.env["product.product"].create(
            {
                "name": "Yeast",
                "default_code": "YEAST-01",
                "is_storable": True,
                "uom_id": cls.uom_kg.id,
                "uom_po_id": cls.uom_kg.id,
                "tracking": "lot",
            }
        )
        cls.bread = cls.env["product.product"].create(
            {
                "name": "Rye bread",
                "default_code": "BREAD-01",
                "is_storable": True,
                "openmes_manufacture": True,
                "list_price": 4.0,
            }
        )
        cls.cake = cls.env["product.product"].create(
            {
                "name": "Cake",
                "default_code": "CAKE-01",
                "openmes_manufacture": True,
                "openmes_line_id": cls.line_l2.id,
                "list_price": 10.0,
            }
        )
        cls.service = cls.env["product.product"].create(
            {"name": "Delivery", "type": "service", "list_price": 5}
        )
        # 10 breads need 5 kg flour and 100 g yeast.
        cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": cls.bread.product_tmpl_id.id,
                "product_qty": 10,
                "bom_line_ids": [
                    (0, 0, {"product_id": cls.flour.id, "product_qty": 5}),
                    (
                        0,
                        0,
                        {
                            "product_id": cls.yeast.id,
                            "product_qty": 100,
                            "product_uom_id": cls.uom_gram.id,
                        },
                    ),
                ],
            }
        )

    @classmethod
    def _configure(cls, company=None, **vals):
        """
        Summary: Write OpenMES settings (``enabled=False``, ``order_source=…``) on a
                 company.
        Parameters: company - res.company, the current one by default
                    vals    - settings without the openmes_ prefix
        """
        company = company or cls.env.company
        company.sudo().write({f"openmes_{key}": value for key, value in vals.items()})

    def _create_order(self, lines):
        """
        Summary: Sale order of the test customer
        Parameters: lines - list of tuples (product, quantity, other line values)
        Return: sale.order
        """
        return self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "order_line": [
                    (0, 0, {"product_id": product.id, "product_uom_qty": qty, **extra})
                    for product, qty, extra in lines
                ],
            }
        )

    @contextmanager
    def mock_openmes(self, *responses):
        """
        Summary: Patch HTTP; each call pops the next response (or calls it with the
                 request). When the block triggered the stock document acknowledgement
                 cron, the cron runs at the end of the block, as the commit of the
                 transaction would start it; its sync logs go to ``self.ack_logs``
        Parameters: responses - FakeResponse or callables (method, url, **kwargs)
        Return: Context manager yielding the list of calls; checks that every response
                was used
        """
        queue = list(responses)
        calls = []
        ack_cron = self.env.ref("openmes_connector.ir_cron_openmes_stock_document_ack")
        Trigger = self.env["ir.cron.trigger"].sudo()
        triggers_before = Trigger.search([("cron_id", "=", ack_cron.id)])

        def fake_request(method, url, **kwargs):
            """
            Summary: Record the call and answer with the next queued response; raise
                     AssertionError when none is left
            Parameters: method - HTTP method
                        url    - URL
                        kwargs - other arguments
            Return: FakeResponse
            """
            calls.append({"method": method, "url": url, **kwargs})
            if not queue:
                raise AssertionError(f"Unexpected OpenMES call {method} {url}")
            response = queue.pop(0)
            return response(method, url, **kwargs) if callable(response) else response

        with patch(REQUEST_PATH, side_effect=fake_request):
            yield calls

            # The acknowledgements follow the commit of the bookings
            new_triggers = (
                Trigger.search([("cron_id", "=", ack_cron.id)]) - triggers_before
            )
            self.ack_logs = self.env["openmes.sync.log"]
            if new_triggers:
                new_triggers.unlink()
                before = self.env["openmes.sync.log"].search([])
                self.env["openmes.stock.document"]._cron_openmes_acknowledge_documents()
                self.ack_logs = self.env["openmes.sync.log"].search([]) - before
        self.assertFalse(queue, "Not every mocked OpenMES response was consumed")
