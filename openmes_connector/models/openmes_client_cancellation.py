"""OpenMES API calls of the cancellation (see openmes_cancellation.py)."""

import logging
from urllib.parse import quote

from odoo import api, models

_logger = logging.getLogger(__name__)


class OpenmesClient(models.AbstractModel):
    _inherit = "openmes.client"

    @api.model
    def _order_call(self, method, order_no, action="", payload=None, params=None):
        """
        Summary: Call an endpoint of a work order, addressed by its number
        Parameters: method   - HTTP method
                    order_no - number of the work order
                    action   - path after the order (hold, release...), None for the
                               order
                    payload  - JSON body
                    params   - query parameters
        Return: Dict, the data of the answer
        """
        path = f"/work-orders/{quote(order_no, safe='')}"
        response = self._request(
            method,
            f"{path}/{action}" if action else path,
            payload=payload,
            params=dict(params or {}, by="order_no"),
        )
        data = response.get("data")
        return data if isinstance(data, dict) else {}

    @api.model
    def _get_work_order_progress(self, order_no):
        """
        Summary: State of a work order, of every production step and of its change
                 requests.
        Parameters: order_no - number of the work order
        Return: Dict
        """
        return self._order_call("GET", order_no, params={"include": "operations"})

    @api.model
    def _hold_work_order(self, order_no, only_if_not_started=False, reason=None):
        """
        Summary: ``result``: held, started (only with ``only_if_not_started``) or
                 finished.
        Parameters: order_no            - number of the work order
                    only_if_not_started - hold only if production has not started
                    reason              - reason, cut to 1000 characters
        Return: Dict
        """
        payload = {"only_if_not_started": only_if_not_started}
        if reason:
            payload["reason"] = reason[:1000]
        return self._order_call("POST", order_no, "hold", payload=payload)

    @api.model
    def _release_work_order(self, order_no):
        """
        Summary: Release the hold of a work order
        Parameters: order_no - number of the work order
        Return: Dict, the data of the answer
        """
        return self._order_call("POST", order_no, "release", payload={})
