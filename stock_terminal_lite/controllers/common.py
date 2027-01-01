"""Constants and helpers shared by the terminal controllers."""

import functools
import math

from werkzeug.exceptions import NotFound

from odoo import _, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

from ..models.stl_common import _fmt

BASE = "/magazzino"  # URL prefix of every terminal page
SESSION_FLASH = "stl_flash"  # session key of the messages to show
SESSION_CURSOR = "stl_cursor"  # session key of the transfer cursors
GUARD_MODEL = "auth.session.guard.session"  # model of auth_session_guard, if installed


def _doc_types():
    """
    Summary: Describe the document lists of the terminal. The labels are
             translated here, at request time, in the user's language
    Return: Dict {list key used in the URL: (Odoo picking type code, translated label)}
    """
    return {
        "consegne": ("outgoing", _("Picking (deliveries)")),
        "ricevimenti": ("incoming", _("Receipts")),
    }


def _terminal_page(func):
    """
    Summary: Decorator for the pages reserved to inventory users. Visitors not
             logged in go to the lightweight login; logged-in users without the
             Inventory / User group get an "access denied" page
    Parameters: func - route method to protect
    Return: The wrapped route method
    """

    @functools.wraps(func)
    def wrapper(self, *args, **kw):
        """
        Summary: Check the user, then run the protected route
        Parameters: args, kw - arguments of the route
        Return: The route's response, a redirect to the login or the "access denied"
                page
        """
        user = request.env.user

        # Not logged in: lightweight login instead of the standard Odoo one
        if not request.session.uid or user._is_public():
            return request.redirect(f"{BASE}/login")

        # Logged in, but not a warehouse user
        if not user.has_group("stock.group_stock_user"):
            return self._render(
                "stock_terminal_lite.page_message",
                {
                    "title": _("Access denied"),
                    "message": _("User %s has no inventory access rights.", user.name),
                },
            )
        return func(self, *args, **kw)

    return wrapper


def _qty(value, default=1.0):
    """
    Summary: Read a quantity typed on the terminal; a comma is accepted as decimal
             separator. Raise UserError if the text is not a finite number
    Parameters: value   - text sent by the form (None or "" if the field was empty)
                default - quantity used when the field is empty
    Return: Float, the quantity
    """
    try:
        value = (
            float(str(value).replace(",", ".")) if value not in (None, "") else default
        )
    except ValueError as e:
        raise UserError(_("Invalid quantity: %s", value)) from e

    # float() also accepts "nan" and "inf", which cannot be stored as quantities
    if not math.isfinite(value):
        raise UserError(_("Invalid quantity: %s", value))
    return value


def _html_lang():
    """
    Summary: Language of the page for the <html lang> attribute
    Return: String, the language code without the country (e.g. "it" for it_IT)
    """
    return (request.env.lang or "en_US").split("_")[0]


def _short(location):
    """
    Summary: Short location name, to fit the small terminal screen
    Parameters: location - stock.location record, possibly empty
    Return: String with the last two parts of the path (e.g. "Stock/Shelf A"),
            "" for an empty location
    """
    if not location:
        return ""
    parts = (location.complete_name or location.name).split("/")
    return "/".join(parts[-2:])


class StockTerminalBase(http.Controller):
    # Helpers of the terminal pages; no route, so each controller that inherits
    # it keeps its own routes.

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _flash(self, message, kind="ok"):
        """
        Summary: Queue a message for the next page shown (it survives the redirect
                 because it is kept in the session)
        Parameters: message - text to show
                    kind    - "ok" (green), "warn" (yellow) or "err" (red)
        """
        flashes = request.session.get(SESSION_FLASH) or []
        flashes.append([kind, message])
        request.session[SESSION_FLASH] = flashes

    def _render(self, template, values=None):
        """
        Summary: Render a terminal page with the values every page needs. The queued
                 messages are taken out of the session, so they are shown only once
        Parameters: template - xml id of the QWeb template
                    values   - dict of values specific to the page
        Return: HTTP response, never cached by the browser
        """

        # Values shared by every page
        values = dict(values or {})
        values.setdefault("flashes", request.session.pop(SESSION_FLASH, None) or [])
        values.update(
            {
                "base": BASE,
                "fmt": _fmt,
                "short": _short,
                "html_lang": _html_lang(),
                "default_title": _("Warehouse"),
                "user": request.env.user,
                "csrf": request.csrf_token(),
                "guard_config": self._guard_config(),
            }
        )

        # Not stored by the browser: going back reloads the current state
        response = request.render(template, values)
        response.headers["Cache-Control"] = "no-store"
        return response

    def _guard_config(self):
        """
        Summary: Configuration of the idle timer of auth_session_guard, if installed
        Return: JSON string for the page script, "" if the module is missing or
                nobody is logged in
        """
        user = request.env.user
        if (
            GUARD_MODEL not in request.env
            or not request.session.uid
            or user._is_public()
        ):
            return ""
        return request.env[GUARD_MODEL]._guard_client_config_json(
            user, terminal=True, logout_url=f"{BASE}/esci"
        )

    def _try(self, func):
        """
        Summary: Run `func` in a savepoint. A UserError or ValidationError rolls back
                 the savepoint and becomes a red message
        Parameters: func - callable without arguments
        Return: Tuple (succeeded, result of func or None)
        """
        try:
            with request.env.cr.savepoint():
                return True, func()
        except (UserError, ValidationError) as e:
            self._flash(e.args[0] if e.args else str(e), "err")
            return False, None

    def _run(self, action, redirect):
        """
        Summary: Run `action` with _try; a non-empty text returned by it becomes a
                 yellow warning
        Parameters: action   - callable without arguments
                    redirect - URL to go to afterwards, whatever the outcome
        Return: Redirect response
        """
        ok, result = self._try(action)
        if ok and isinstance(result, str) and result:
            self._flash(result, "warn")
        return request.redirect(redirect)

    def _fail(self, message, redirect):
        """
        Summary: Show an error message on the next page and go there
        Parameters: message  - text of the error
                    redirect - URL of the next page
        Return: Redirect response
        """
        self._flash(message, "err")
        return request.redirect(redirect)

    def _browse(self, model, record_id):
        """
        Summary: Record with the id received from a form or a URL
        Parameters: model     - model name
                    record_id - id as text or number; anything that is not a number
                                is ignored
        Return: The existing record, or an empty recordset if the id is missing, not
                a number or the record does not exist
        """
        records = request.env[model]
        if not record_id or not str(record_id).isdigit():
            return records
        return records.browse(int(record_id)).exists()

    def _doc_url(self, picking, fase=None):
        """
        Summary: URL of the document page
        Parameters: picking - stock.picking record
                    fase    - optional phase: "verifica" (stock check), "mancanti"
                              (missing units) or "scegli" (choose a product)
        Return: String, the URL
        """
        url = f"{BASE}/doc/{picking.id}"
        return f"{url}?fase={fase}" if fase else url

    def _pending_domain(self, picking_type_code):
        """
        Summary: Domain of the documents of a type still to process
        Parameters: picking_type_code - "outgoing" or "incoming"
        Return: Domain list: documents of that type ready or waiting for availability
        """
        return [
            ("picking_type_code", "=", picking_type_code),
            ("state", "in", ("assigned", "confirmed")),
        ]

    def _picking(self, picking_id):
        """
        Summary: Document of the URL; raise NotFound (404) if it does not exist
        Parameters: picking_id - id of the stock.picking
        Return: The stock.picking record
        """
        picking = request.env["stock.picking"].browse(int(picking_id)).exists()
        if not picking:
            raise NotFound()
        return picking

    def _cursor(self, picking):
        """
        Summary: Current source and destination of a terminal transfer: the shelves
                 the operator takes from and puts into. They are kept in the session,
                 one pair per transfer
        Parameters: picking - stock.picking record of a terminal transfer
        Return: Tuple (source, destination) of stock.location records; the document's
                own locations when no cursor is set or its locations no longer exist
        """
        cursors = request.session.get(SESSION_CURSOR) or {}
        src_id, dst_id = cursors.get(str(picking.id)) or [False, False]
        Location = request.env["stock.location"]
        src = Location.browse(src_id).exists() or picking.location_id
        dst = Location.browse(dst_id).exists() or picking.location_dest_id
        return src, dst

    def _set_cursor(self, picking, src, dst):
        """
        Summary: Store the current source and destination of a transfer in the session
        Parameters: picking - stock.picking record of a terminal transfer
                    src     - stock.location to take from
                    dst     - stock.location to put into
        """

        # A new dict, so the session notices the change and saves it
        cursors = dict(request.session.get(SESSION_CURSOR) or {})
        cursors[str(picking.id)] = [src.id, dst.id]
        request.session[SESSION_CURSOR] = cursors

    def _clear_cursor(self, picking):
        """
        Summary: Remove the cursor of a transfer from the session, if there is one
        Parameters: picking - stock.picking record
        """
        cursors = dict(request.session.get(SESSION_CURSOR) or {})
        if cursors.pop(str(picking.id), None):
            request.session[SESSION_CURSOR] = cursors

    def _doc_kind(self, picking):
        """
        Summary: List a validated document goes back to
        Parameters: picking - stock.picking record
        Return: String, the list key of _doc_types(); "consegne" (deliveries) for the
                types without a list
        """
        for kind, (code, _label) in _doc_types().items():
            if code == picking.picking_type_code:
                return kind
        return "consegne"

    def _van_locations(self):
        """
        Summary: Van locations, offered as buttons in the transfers. The is_van field
                 comes from the optional repair_van_stock module
        Return: stock.location recordset, empty if that module is not installed
        """
        Location = request.env["stock.location"]
        if "is_van" not in Location._fields:
            return Location
        return Location.search([("is_van", "=", True)], order="complete_name")

    def _main_locations(self):
        """
        Summary: Locations offered as buttons on the new transfer page
        Return: stock.location recordset: the stock location of each warehouse of the
                user's companies, then the vans
        """
        warehouses = request.env["stock.warehouse"].search(
            [("company_id", "in", request.env.user.company_ids.ids)]
        )
        return warehouses.lot_stock_id | self._van_locations()

    def _search_locations(self, code):
        """
        Summary: Internal locations whose full name contains the text
        Parameters: code - text scanned or typed
        Return: stock.location recordset, at most 20, sorted by name
        """
        return request.env["stock.location"].search(
            [("usage", "=", "internal"), ("complete_name", "ilike", code)],
            limit=20,
            order="complete_name",
        )

    def _search_products(self, code):
        """
        Summary: Storable products whose internal reference, barcode or name contains
                 the text, to let the operator choose one
        Parameters: code - text scanned or typed
        Return: product.product recordset, at most 15
        """
        return request.env["product.product"].search(
            [
                ("is_storable", "=", True),
                "|",
                "|",
                ("default_code", "ilike", code),
                ("barcode", "ilike", code),
                ("name", "ilike", code),
            ],
            limit=15,
        )

    def _scanned_product(self, code, pid):
        """
        Summary: Product chosen from the list or scanned
        Parameters: code - text scanned or typed
                    pid  - id of the product chosen from the list; it wins over code
        Return: Tuple (product, error). The product is empty if the code matches no
                product; error is the message to show if the code matches more than
                one, otherwise None
        """
        if pid:
            return self._browse("product.product", pid), None
        try:
            return request.env["stock.terminal.line"]._stl_find_product(
                code, raise_if_missing=False
            ), None
        except UserError as e:
            return request.env["product.product"], e.args[0]
