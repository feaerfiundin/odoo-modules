"""HTTP client for the OpenMES ERP integration API (``/api/v1/erp``).

The ERP API is machine-to-machine: it authenticates with a per-integration API
key (``omk_…``) sent in the ``X-Api-Key`` header and authorizes every endpoint
by scope. Every ``*/import`` endpoint answers with a per-row report
(``imported`` / ``updated`` / ``skipped`` / ``errors``) and returns ``200`` when
all rows were applied or ``207`` when some failed; ``422`` means the payload
itself was malformed.

All methods are private so they can never be reached through RPC.
"""

import logging
from datetime import datetime, timezone
from urllib.parse import quote, urlparse

import psycopg2
import requests

from odoo import _, api, models

_logger = logging.getLogger(__name__)

# Another transaction changed or holds the same rows (a webhook event and a
# send on one work order): not a business error, the same work succeeds when
# it is run again in a new transaction.
CONCURRENCY_ERRORS = (
    psycopg2.errors.SerializationFailure,
    psycopg2.errors.LockNotAvailable,
    psycopg2.errors.DeadlockDetected,
)

# Global settings up to 18.0.1.1.6; read only by the migration to res.company.
PARAM_ENABLED = "openmes_connector.enabled"
PARAM_API_URL = "openmes_connector.api_url"
PARAM_API_KEY = "openmes_connector.api_key"
PARAM_DEFAULT_LINE = "openmes_connector.default_line_code"
PARAM_ORDER_PREFIX = "openmes_connector.order_prefix"
PARAM_STATUS_SINCE = "openmes_connector.status_since"
PARAM_CR_SINCE = "openmes_connector.change_request_since"
PARAM_ORDER_SOURCE = "openmes_connector.order_source"
PARAM_WEBHOOK_ID = "openmes_connector.webhook_id"
PARAM_WEBHOOK_SECRET = "openmes_connector.webhook_secret"
PARAM_WEBHOOK_URL = "openmes_connector.webhook_url"

# Webhooks pushed by OpenMES (``/openmes/webhook``).
WEBHOOK_PATH = "/openmes/webhook"
WEBHOOK_EVENTS = (
    "work_order.created",
    "work_order.status_changed",
    "work_order.progress",
    "stock_document.posted",
    "quality_issue.created",
)
# Maximum distance between X-OpenMES-Timestamp and now, in seconds.
WEBHOOK_TOLERANCE = 300
WEBHOOK_MAX_BODY = 1024 * 1024

# Where OpenMES work orders come from.
SOURCE_SALE_LINES = "sale_lines"
SOURCE_MANUFACTURING = "manufacturing_orders"
ORDER_SOURCES = (SOURCE_SALE_LINES, SOURCE_MANUFACTURING)

API_KEY_PREFIX = "omk_"
DEFAULT_ORDER_PREFIX = "ODOO"
REQUEST_TIMEOUT = 20
EXPORT_PAGE_SIZE = 500
USER_AGENT = "odoo-openmes-connector/18.0.1.1.8"

# Scopes the module uses, in the order Test Connection lists them.
REQUIRED_SCOPES = (
    "erp:orders:import",
    "erp:production:read",
    "erp:masterdata:read",
    "erp:masterdata:write",
    "erp:stock:read",
    "erp:stock:write",
    "erp:webhooks:manage",
)


class OpenmesApiError(Exception):
    """A request to OpenMES failed as a whole (transport, auth, 4xx/5xx)."""

    def __init__(self, message, status_code=None):
        """
        Summary: Error of an OpenMES request
        Parameters: message     - text shown to the user
                    status_code - HTTP status, None when OpenMES was not reached
        """
        super().__init__(message)
        self.status_code = status_code


def validate_api_url(env, url):
    """
    Summary: Check that a URL is a usable OpenMES base URL (http/https with a host, no
             credentials, query or fragment)
    Parameters: env - Odoo environment, for the translations
                url - URL to check
    Return: String, the error message, or None when it is usable
    """
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return env._(
            "The OpenMES URL must start with http:// or https:// and name a host."
        )
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return env._(
            "The OpenMES URL must not contain credentials, a query string or a "
            "fragment."
        )
    return None


def parse_iso_datetime(value):
    """
    Summary: Parse an ISO 8601 timestamp from OpenMES
    Parameters: value - text from OpenMES
    Return: Naive UTC datetime, False when empty or not valid
    """
    if not value:
        return False
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return False
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _count(value):
    """
    Summary: A counter of an import report
    Parameters: value - value from OpenMES
    Return: Integer, 0 when the value is missing or not a number
    """
    if isinstance(value, bool):
        return 0
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _validation_detail(body):
    """
    Summary: Text of a 422 answer: the errors per field ({"field": ["message"]}),
             or a plain list of messages, or the message; at most 10 items
    Parameters: body - dict, the JSON answer
    Return: String, empty when OpenMES gave no detail
    """
    errors = body.get("errors")
    if isinstance(errors, dict):
        details = [
            f"{field}: "
            + (
                ", ".join(map(str, messages))
                if isinstance(messages, list)
                else str(messages)
            )
            for field, messages in errors.items()
        ]
    elif isinstance(errors, list):
        details = [str(error) for error in errors]
    else:
        details = []
    return "; ".join(details[:10]) or str(body.get("message") or "")


class OpenmesClient(models.AbstractModel):
    _name = "openmes.client"
    _description = "OpenMES ERP API client"

    # The configuration is the one of ``self.env.company``: callers pick the
    # company with ``with_company`` (the record's company, or each enabled
    # company in the crons).

    @api.model
    def _company(self):
        """
        Summary: Current company, as superuser (its OpenMES fields are admin-only)
        Return: res.company
        """
        return self.env.company.sudo()

    @api.model
    def _is_enabled(self):
        """
        Summary: Whether the integration is enabled for the current company
        Return: Boolean
        """
        return bool(self._company().openmes_enabled)

    @api.model
    def _order_source(self):
        """
        Summary: Where work orders come from for the current company
        Return: String, "sale_lines" (default) or "manufacturing_orders"
        """
        source = self._company().openmes_order_source
        return source if source in ORDER_SOURCES else SOURCE_SALE_LINES

    @api.model
    def _get_connection(self, api_url=None, api_key=None):
        """
        Summary: URL and key to use: the given ones, otherwise those of the company.
                 Raise OpenmesApiError when they are missing or the URL is not valid
        Parameters: api_url - URL to test, None for the company one
                    api_key - key to test, None for the company one
        Return: Tuple (base URL, key)
        """
        company = self._company()
        api_url = (api_url if api_url is not None else company.openmes_api_url) or ""
        api_key = (api_key if api_key is not None else company.openmes_api_key) or ""
        api_url = api_url.strip().rstrip("/")
        api_key = api_key.strip()
        if not api_url or not api_key:
            raise OpenmesApiError(
                _(
                    "OpenMES is not configured for company %s: set the API URL and "
                    "API key in Settings.",
                    company.name,
                )
            )
        error = validate_api_url(self.env, api_url)
        if error:
            raise OpenmesApiError(error)
        return api_url, api_key

    @api.model
    def _request(
        self,
        method,
        path,
        payload=None,
        params=None,
        api_url=None,
        api_key=None,
        allow_empty=False,
    ):
        """
        Summary: Call the ERP API of OpenMES; errors are raised as OpenmesApiError
        Parameters: method      - HTTP method
                    path        - path after /api/v1/erp
                    payload     - JSON body
                    params      - query parameters
                    api_url     - URL, None for the company one
                    api_key     - key, None for the company one
                    allow_empty - accept a 2xx answer without a JSON body
        Return: Dict, the JSON answer
        """
        base_url, key = self._get_connection(api_url, api_key)
        url = f"{base_url}/api/v1/erp{path}"
        headers = {
            "X-Api-Key": key,
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        try:
            response = requests.request(
                method,
                url,
                json=payload,
                params=params,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            # The exception text can carry the URL but never the key (sent as a header).
            _logger.warning("OpenMES request %s %s failed: %s", method, path, exc)
            raise OpenmesApiError(
                _("Cannot reach OpenMES (%s).", type(exc).__name__)
            ) from exc

        return self._handle_response(method, path, response, allow_empty=allow_empty)

    @api.model
    def _handle_response(self, method, path, response, allow_empty=False):
        """
        Summary: JSON body of an answer, or OpenmesApiError with a message for the user.
                 allow_empty: a 2xx answer without a JSON body counts as success. Only
                 for writes whose answer carries nothing we need (acknowledgements);
                 reads and imports must stay strict, or an HTML page answering 200
                 (proxy, maintenance page, wrong URL) would look like an empty result
        Parameters: method      - HTTP method, for the log
                    path        - path, for the log
                    response    - requests response
                    allow_empty - see above
        Return: Dict
        """
        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = None

        if status in (200, 201, 202, 207) and isinstance(body, dict):
            return body
        if allow_empty and status in (200, 201, 202, 204) and body is None:
            return {}

        _logger.warning("OpenMES request %s %s returned HTTP %s", method, path, status)
        messages = {
            401: _("OpenMES rejected the API key (missing, inactive or expired)."),
            403: _("The OpenMES API key lacks the scope required for this operation."),
            404: _(
                "OpenMES endpoint not found. Check that the ERP integration module "
                "(and Warehouses, for stock) is enabled in OpenMES."
            ),
            429: _("OpenMES rate limit exceeded; the operation will be retried later."),
        }
        if status in messages:
            raise OpenmesApiError(messages[status], status)
        if status == 409:
            # A state conflict the caller handles (e.g. cancelling a finished order).
            detail = body.get("message") if isinstance(body, dict) else None
            raise OpenmesApiError(
                detail or _("OpenMES refused the change in the order's current state."),
                status,
            )
        if status == 422 and isinstance(body, dict):
            detail = _validation_detail(body)
            raise OpenmesApiError(_("OpenMES rejected the payload: %s", detail), status)
        if 300 <= status < 400:
            raise OpenmesApiError(
                _(
                    "OpenMES answered with a redirect (HTTP %s). Check the URL (http "
                    "vs https).",
                    status,
                ),
                status,
            )
        raise OpenmesApiError(
            _("Unexpected response from OpenMES (HTTP %s).", status), status
        )

    # ── Endpoints ────────────────────────────────────────────────────────────

    @api.model
    def _post_import(self, path, body):
        """
        Summary: POST an import payload
        Parameters: path - import endpoint
                    body - payload
        Return: Dict, the normalised per-row report (imported, updated, errors...)
        """
        response = self._request("POST", path, payload=body)
        data = response.get("data") or {}
        return {
            "imported": _count(data.get("imported")),
            "updated": _count(data.get("updated")),
            "skipped": _count(data.get("skipped")),
            "errors": [
                err for err in (data.get("errors") or []) if isinstance(err, dict)
            ],
            # Per-row outcome (work orders) and per-row notes (master data);
            # absent on older OpenMES versions.
            "results": [
                res for res in (data.get("results") or []) if isinstance(res, dict)
            ],
            "rows": [row for row in (data.get("rows") or []) if isinstance(row, dict)],
            "warnings": [
                w for w in (data.get("warnings") or []) if isinstance(w, dict)
            ],
        }

    @api.model
    def _cancel_work_order(self, order_no, reason=None):
        """
        Summary: Ask OpenMES to cancel a work order. Raise OpenmesApiError with status
                 409 when the order is already finished
        Parameters: order_no - number of the work order
                    reason   - reason, cut to 1000 characters
        Return: Dict, the data of the answer: result is "cancelled" (applied at once)
                or "change_requested" (the order is in production, so a manager decides)
        """
        body = {"reason": reason[:1000]} if reason else {}
        response = self._request(
            "POST",
            f"/work-orders/{quote(order_no, safe='')}/cancel",
            payload=body,
            params={"by": "order_no"},
        )
        return response.get("data") or {}

    @api.model
    def _get_work_order_settlement(self, order_no):
        """
        Summary: Work order with the settlement sections (consumption, scrap, costs)
        Parameters: order_no - number of the work order
        Return: Dict, the data of GET /work-orders/{order_no}
        """
        response = self._request(
            "GET",
            f"/work-orders/{quote(order_no, safe='')}",
            params={"by": "order_no", "include": "consumption,scrap,costs"},
        )
        data = response.get("data")
        return data if isinstance(data, dict) else {}

    @api.model
    def _ack_stock_document(self, mes_id, erp_reference=None):
        """
        Summary: Mark an OpenMES stock document as booked in the ERP
        Parameters: mes_id        - id of the document in OpenMES
                    erp_reference - reference of the booking in Odoo
        Return: Dict, the answer (may be empty)
        """
        body = {"erp_reference": erp_reference[:255]} if erp_reference else {}
        return self._request(
            "POST",
            f"/stock-documents/{int(mes_id)}/ack",
            payload=body,
            allow_empty=True,
        )

    @api.model
    def _register_webhook(self, name, url, events):
        """
        Summary: Register a webhook owned by this API key. OpenMES generates the secret
                 and returns it only in this answer
        Parameters: name   - name of the webhook
                    url    - URL OpenMES calls
                    events - events to send
        Return: Dict {"data": {...}, "secret": ...}
        """
        return self._request(
            "POST",
            "/webhooks",
            payload={
                "name": name[:255],
                "url": url,
                "events": list(events),
                "is_active": True,
            },
        )

    @api.model
    def _delete_webhook(self, webhook_id):
        """
        Summary: Delete (soft-delete) a webhook; OpenMES answers 204
        Parameters: webhook_id - id of the webhook
        Return: Dict, empty
        """
        return self._request("DELETE", f"/webhooks/{int(webhook_id)}", allow_empty=True)

    @api.model
    def _iter_export(self, path, params=None):
        """
        Summary: Every row of a cursor-paginated export endpoint
        Parameters: path   - export endpoint
                    params - query parameters
        Return: Generator of dicts
        """
        params = dict(params or {}, limit=EXPORT_PAGE_SIZE)
        while True:
            response = self._request("GET", path, params=dict(params))
            yield from response.get("data") or []
            next_cursor = (response.get("meta") or {}).get("next_cursor")
            if not next_cursor:
                return
            if next_cursor == params.get("cursor"):
                # The same page again would be read for ever.
                raise OpenmesApiError(
                    _("OpenMES returned the same page twice for %s.", path)
                )
            params["cursor"] = next_cursor

    @api.model
    def _get_key_info(self, api_url, api_key):
        """
        Summary: What the key may do. Errors other than 404 are raised
        Parameters: api_url - URL to test
                    api_key - key to test
        Return: Dict, the data of GET /me, or None when this OpenMES version has no such
                endpoint
        """
        try:
            response = self._request("GET", "/me", api_url=api_url, api_key=api_key)
        except OpenmesApiError as exc:
            if exc.status_code == 404:
                return None
            raise
        return response.get("data")

    @api.model
    def _test_connection(self, api_url, api_key):
        """
        Summary: Raise OpenmesApiError unless the URL and key reach the ERP API
        Parameters: api_url - URL to test
                    api_key - key to test
        """
        self._request(
            "GET",
            "/production/completions",
            params={"limit": 1},
            api_url=api_url,
            api_key=api_key,
        )
