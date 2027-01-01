"""Lightweight pages for warehouse terminals (server-side HTML, no Odoo assets).

They also work with old browsers (Chromium 64): each scanner read is a plain form
submission and the response is a page of a few KB.
"""

import functools
import math
from urllib.parse import urlencode

from werkzeug.exceptions import NotFound

from odoo import _, http
from odoo.exceptions import AccessDenied, UserError, ValidationError
from odoo.http import request
from odoo.tools import float_compare
from odoo.tools.sql import escape_psql

from odoo.addons.web.controllers.utils import ensure_db

from ..models.stock_picking import _fmt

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


class StockTerminal(http.Controller):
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

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------
    @http.route(
        f"{BASE}/login",
        type="http",
        auth="none",
        methods=["GET", "POST"],
        sitemap=False,
        readonly=False,
    )
    def login(self, login=None, password=None, **kw):
        """
        Summary: Lightweight login page (GET) and login (POST). A user already logged
                 in goes straight to the terminal menu
        Parameters: login    - user login sent by the form
                    password - password sent by the form
        Return: The login page, or a redirect to the menu or to the two-factor page
        """

        # auth="none" gives no environment: use the session user, or the public
        # user, so that the page can be rendered and translated
        ensure_db()
        if request.env.uid is None:
            if request.session.uid is None:
                request.env["ir.http"]._auth_method_public()
            else:
                request.update_env(user=request.session.uid)
        values = {
            "login": login or request.session.get("auth_login") or "",
            "html_lang": _html_lang(),
            "default_title": _("Warehouse"),
        }

        # Form sent: check the credentials
        if request.httprequest.method == "POST":
            try:
                request.session.authenticate(
                    request.db,
                    {"login": login, "password": password, "type": "password"},
                )
                if not request.session.uid:
                    # Two-factor authentication: the standard page is needed.
                    return request.redirect("/web/login/totp")
                return request.redirect(BASE)
            except AccessDenied:
                values["error"] = _("Wrong login or password")
        elif request.session.uid:
            return request.redirect(BASE)

        # Show the form (again, with the error if the login failed)
        response = request.render(
            "stock_terminal_lite.page_login",
            dict(values, base=BASE, csrf=request.csrf_token(), flashes=[]),
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @http.route(f"{BASE}/esci", type="http", auth="public", sitemap=False)
    def logout(self, **kw):
        """
        Summary: Log out and go back to the lightweight login. With auth_session_guard
                 the session is also closed in its register
        Return: Redirect to the login page
        """
        if request.session.uid and GUARD_MODEL in request.env:
            request.env[GUARD_MODEL]._guard_logout(request)
        request.session.logout(keep_db=True)
        return request.redirect(f"{BASE}/login")

    @http.route(BASE, type="http", auth="public", sitemap=False)
    @_terminal_page
    def home(self, **kw):
        """
        Summary: Terminal menu, with the number of documents still to process in
                 each list
        Return: The menu page
        """
        Picking = request.env["stock.picking"]
        counts = {}
        doc_types = _doc_types()
        for key, (code, _label) in doc_types.items():
            counts[key] = Picking.search_count(self._pending_domain(code))
        return self._render(
            "stock_terminal_lite.page_home", {"counts": counts, "doc_types": doc_types}
        )

    # ------------------------------------------------------------------
    # Inventory
    # ------------------------------------------------------------------
    @http.route(f"{BASE}/inventario", type="http", auth="public", sitemap=False)
    @_terminal_page
    def inventory(self, loc=None, **kw):
        """
        Summary: Inventory page: without a location it asks for one, with a location
                 it lists the counts already made there
        Parameters: loc - id of the location being counted
        Return: The inventory page
        """
        Line = request.env["stock.terminal.line"]
        location = self._browse("stock.location", loc)
        quants = Line.stl_counted_quants(location) if location else []
        return self._render(
            "stock_terminal_lite.page_inventory",
            {"location": location, "quants": quants},
        )

    @http.route(
        f"{BASE}/inventario/leggi",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def inventory_scan(self, loc=None, code=None, qty=None, pid=None, **kw):
        """
        Summary: Read in the inventory. A location code opens that location; a product
                 code adds `qty` units to the product's count in the current location
        Parameters: loc  - id of the current location, if one is open
                    code - text scanned or typed
                    qty  - units to add (empty = 1)
                    pid  - id of a product chosen from the list
        Return: Redirect to the inventory page, or the page with a list to choose from
        """
        Line = request.env["stock.terminal.line"]
        location = self._browse("stock.location", loc)
        back = f"{BASE}/inventario" + (f"?loc={location.id}" if location else "")
        code = (code or "").strip()

        # A location code always changes location, even with one already open
        scanned_loc = Line._stl_find_location(code) if code and not pid else None
        if scanned_loc:
            return request.redirect(f"{BASE}/inventario?loc={scanned_loc.id}")

        # No location yet: search it by name; one match opens it, more give a list
        if not location:
            choices = self._search_locations(code) if code else []
            if len(choices) == 1:
                return request.redirect(f"{BASE}/inventario?loc={choices.id}")
            if choices:
                return self._render(
                    "stock_terminal_lite.page_inventory",
                    {"location": None, "quants": [], "location_choices": choices},
                )
            return self._fail(_("Location not found: %s", code), back)

        # Product: exact code, or a list to choose from if the text matches by name
        product, error = self._scanned_product(code, pid)
        if error:
            return self._fail(error, back)
        if not product and code and not pid:
            choices = self._search_products(code)
            if choices:
                return self._render(
                    "stock_terminal_lite.page_inventory",
                    {
                        "location": location,
                        "quants": Line.stl_counted_quants(location),
                        "product_choices": choices,
                        "qty": qty,
                    },
                )
        if not product:
            return self._fail(_("Unknown code: %s", code), back)

        def action():
            """
            Summary: Add the units to the count and confirm the new total
            """
            quant = Line.stl_count(product, location, _qty(qty))
            self._flash(
                _(
                    "%(product)s: %(qty)s counted",
                    product=product.display_name,
                    qty=_fmt(quant.inventory_quantity),
                )
            )

        return self._run(action, back)

    @http.route(
        f"{BASE}/inventario/imposta",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def inventory_set(self, quant_id=None, qty=None, **kw):
        """
        Summary: "Fix" button of a counted row: replace its count, or clear it if the
                 quantity is empty. Raise NotFound (404) if the row does not exist
        Parameters: quant_id - id of the stock.quant of the row
                    qty      - new counted quantity (empty = clear the count)
        Return: Redirect to the inventory page of the row's location
        """
        quant = request.env["stock.quant"].browse(int(quant_id)).exists()
        if not quant:
            raise NotFound()
        back = f"{BASE}/inventario?loc={quant.location_id.id}"

        def action():
            """
            Summary: Clear or replace the count of the row
            Return: Message to show as a warning, "" for none
            """
            if qty in (None, ""):
                # Clear the count
                quant.with_context(
                    inventory_mode=True
                ).action_clear_inventory_quantity()
                return _("Count cleared")

            # Write on the row shown (it may carry a lot, package or owner).
            quant.with_context(inventory_mode=True).write(
                {
                    "inventory_quantity": max(_qty(qty), 0.0),
                    "user_id": request.env.uid,
                    "inventory_quantity_set": True,
                }
            )
            return ""

        return self._run(action, back)

    # ------------------------------------------------------------------
    # Picking and receipts
    # ------------------------------------------------------------------
    @http.route(
        f"{BASE}/documenti/<string:kind>", type="http", auth="public", sitemap=False
    )
    @_terminal_page
    def documents(self, kind, **kw):
        """
        Summary: List of the documents to process, by scheduled date (at most 80).
                 Raise NotFound (404) for an unknown list
        Parameters: kind - list key of _doc_types() ("consegne" or "ricevimenti")
        Return: The list page
        """
        doc_types = _doc_types()
        if kind not in doc_types:
            raise NotFound()
        code, label = doc_types[kind]
        pickings = request.env["stock.picking"].search(
            self._pending_domain(code), order="scheduled_date, id", limit=80
        )
        return self._render(
            "stock_terminal_lite.page_documents",
            {"kind": kind, "label": label, "pickings": pickings},
        )

    @http.route(
        f"{BASE}/documenti/<string:kind>/cerca",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def documents_search(self, kind, code=None, **kw):
        """
        Summary: Open a document of the list by its reference or its source document
                 (e.g. the sale order), case-insensitive. Raise NotFound (404) for an
                 unknown list
        Parameters: kind - list key of _doc_types()
                    code - reference scanned or typed
        Return: Redirect to the document, or back to the list with an error
        """
        if kind not in _doc_types():
            raise NotFound()
        code = (code or "").strip()

        # escape_psql: "_" and "%" in the code are characters, not wildcards
        picking = request.env["stock.picking"].search(
            [
                ("picking_type_code", "=", _doc_types()[kind][0]),
                ("state", "not in", ("done", "cancel")),
                "|",
                ("name", "=ilike", escape_psql(code)),
                ("origin", "=ilike", escape_psql(code)),
            ],
            limit=1,
        )
        if not picking:
            return self._fail(
                _("Document not found: %s", code), f"{BASE}/documenti/{kind}"
            )
        return request.redirect(self._doc_url(picking))

    # ------------------------------------------------------------------
    # Direct transfers
    # ------------------------------------------------------------------
    @http.route(f"{BASE}/trasferimento", type="http", auth="public", sitemap=False)
    @_terminal_page
    def transfer(self, da=None, **kw):
        """
        Summary: New transfer page: first the source, then the destination. It also
                 lists the user's terminal transfers not finished yet
        Parameters: da - id of the source location, once chosen
        Return: The new transfer page
        """
        src = self._browse("stock.location", da)
        open_transfers = request.env["stock.picking"].search(
            [
                ("stl_direct", "=", True),
                ("state", "=", "draft"),
                ("create_uid", "=", request.env.uid),
            ],
            order="id desc",
        )
        return self._render(
            "stock_terminal_lite.page_transfer_start",
            {
                "src": src,
                "choices": self._main_locations(),
                "open_transfers": open_transfers,
            },
        )

    @http.route(
        f"{BASE}/trasferimento/scegli",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def transfer_choose(self, da=None, a=None, code=None, **kw):
        """
        Summary: Choose the source and destination of a new transfer, with a button or
                 a scanned code. With both chosen, the transfer is created
        Parameters: da   - id of the source location (button or previous step)
                    a    - id of the destination location (button)
                    code - location code or name scanned or typed
        Return: Redirect to the new transfer, or back to the start page for the next
                step
        """
        Location = request.env["stock.location"]
        src = self._browse("stock.location", da)
        dst = self._browse("stock.location", a)

        # A scanned location fills the source first, then the destination
        if code:
            found = request.env["stock.terminal.line"]._stl_find_location(code)
            if not found:
                choices = self._search_locations(code.strip())
                found = choices if len(choices) == 1 else Location
            if not found:
                return self._fail(
                    _("Location not found: %s", code),
                    f"{BASE}/trasferimento" + (f"?da={src.id}" if src else ""),
                )
            if src:
                dst = found
            else:
                src = found

        # One of the two still missing: back to the start page to choose it
        if not src:
            return request.redirect(f"{BASE}/trasferimento")
        if not dst:
            return request.redirect(f"{BASE}/trasferimento?da={src.id}")

        # Both chosen: create the transfer
        picking = None

        def action():
            """
            Summary: Create the transfer; it is kept in `picking` for the redirect
            """
            nonlocal picking
            picking = request.env["stock.picking"].stl_transfer_create(src, dst)

        response = self._run(action, f"{BASE}/trasferimento?da={src.id}")
        if picking:
            return request.redirect(self._doc_url(picking))
        return response

    # ------------------------------------------------------------------
    # Document: reads, check, validation
    # ------------------------------------------------------------------
    @http.route(
        f"{BASE}/doc/<int:picking_id>", type="http", auth="public", sitemap=False
    )
    @_terminal_page
    def document(self, picking_id, fase=None, **kw):
        """
        Summary: Document page: rows read so far, and the dialog of the phase, if any
        Parameters: picking_id - id of the stock.picking
                    fase       - "verifica" (stock check), "mancanti" (missing units)
                                 or "scegli" (choose a product; with code and qty in kw)
        Return: The document page
        """
        picking = self._picking(picking_id)
        values = {"picking": picking, "fase": fase, "rows": self._rows(picking)}
        if picking.stl_direct:
            values["cur_src"], values["cur_dst"] = self._cursor(picking)

        # Stock check: the next group of lines to check; none left closes the dialog
        if fase == "verifica":
            group = picking.stl_next_check()
            if group:
                values["check"] = {
                    "product": group.product_id,
                    "location": group.location_id,
                    "taken": sum(group.mapped("qty")),
                    "expected": picking.stl_expected_after(
                        group.product_id, group.location_id
                    ),
                    "line_ids": ",".join(str(i) for i in group.ids),
                }
            else:
                values["fase"] = None

        # Missing units: the moves read only in part, to decide about the backorder
        elif fase == "mancanti":
            values["missing"] = picking.stl_missing()

        # Choose a product: the text typed matched more than one product by name
        elif fase == "scegli":
            values["product_choices"] = self._search_products(kw.get("code") or "")
            values["qty"] = kw.get("qty")
        return self._render("stock_terminal_lite.page_document", values)

    def _rows(self, picking):
        """
        Summary: Rows of the document page
        Parameters: picking - stock.picking record
        Return: List of dicts with line (stock.terminal.line or None), product, src,
                dst, read (units read), todo (units to read, None in transfers) and,
                for the units Odoo could not reserve, unavailable=True
        """
        rows = []

        # Terminal transfer: one row per read line, with its exact locations
        if picking.stl_direct:
            for tl in picking.stl_line_ids:
                rows.append(
                    {
                        "line": tl,
                        "product": tl.product_id,
                        "src": tl.location_id,
                        "dst": tl.location_dest_id,
                        "read": tl.qty,
                        "todo": None,
                    }
                )
            return rows

        # Picking and receipts: one row per reserved move line. Picking rows are
        # sorted by source location, receipt rows by product reference
        internal_src = picking.picking_type_code != "incoming"
        mls = picking.move_line_ids.sorted(
            lambda ml: (
                ml.location_id.complete_name or "",
                ml.product_id.default_code or "",
            )
            if internal_src
            else (ml.product_id.default_code or "", ml.id)
        )
        for ml in mls:
            tl = picking._stl_lines_for(ml)[:1]
            rows.append(
                {
                    "line": tl,
                    "product": ml.product_id,
                    "src": ml.location_id,
                    "dst": ml.location_dest_id,
                    "read": tl.qty if tl else 0.0,
                    "todo": ml.quantity,
                }
            )

        # Requested units without a reservation: shown as not available in stock
        for move in picking.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        ):
            short = move.product_uom_qty - move.quantity
            if (
                float_compare(short, 0, precision_rounding=move.product_uom.rounding)
                > 0
            ):
                rows.append(
                    {
                        "line": None,
                        "product": move.product_id,
                        "src": None,
                        "dst": None,
                        "read": 0.0,
                        "todo": short,
                        "unavailable": True,
                    }
                )
        return rows

    @http.route(
        f"{BASE}/doc/<int:picking_id>/leggi",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_scan(self, picking_id, code=None, qty=None, pid=None, **kw):
        """
        Summary: Read in a document. In a transfer a location code changes the source
                 or the destination; a product code adds `qty` units read
        Parameters: picking_id - id of the stock.picking
                    code       - text scanned or typed
                    qty        - units to add (empty = 1; negative in transfers to
                                 remove units)
                    pid        - id of a product chosen from the list
        Return: Redirect to the document page, possibly on the "choose a product" phase
        """
        picking = self._picking(picking_id)
        back = self._doc_url(picking)
        Line = request.env["stock.terminal.line"]
        code = (code or "").strip()

        # Transfer: a location code moves the cursor
        if picking.stl_direct and code and not pid:
            location = Line._stl_find_location(code)
            if location:
                return self._move_cursor(picking, location, back)

        # Product: exact code, or in a transfer a list to choose from by name
        product, error = self._scanned_product(code, pid)
        if error:
            return self._fail(error, back)
        if not product and code and not pid and picking.stl_direct:
            if self._search_products(code):
                return request.redirect(
                    f"{back}?"
                    + urlencode({"fase": "scegli", "code": code, "qty": qty or ""})
                )
        if not product:
            return self._fail(_("Unknown code: %s", code), back)

        # Record the units: in a transfer between the cursor locations, otherwise
        # on the reserved move lines
        if picking.stl_direct:
            src, dst = self._cursor(picking)

            def action():
                """
                Summary: Add the units to the transfer and confirm the new total
                Return: "" (no warning)
                """
                line = picking.stl_transfer_add(product, src, dst, _qty(qty))
                if line:
                    self._flash(
                        _(
                            "%(product)s: %(qty)s from %(src)s",
                            product=product.display_name,
                            qty=_fmt(line.qty),
                            src=_short(src),
                        )
                    )
                return ""
        else:

            def action():
                """
                Summary: Add the units to the reserved move lines
                Return: Warning to show (e.g. more received than expected), or ""
                """
                return picking.stl_scan_product(product, _qty(qty))

        return self._run(action, back)

    def _move_cursor(self, picking, location, back):
        """
        Summary: A location scanned in a transfer becomes the new source, if it is
                 inside the document's source, or the new destination, if it is inside
                 the document's destination
        Parameters: picking  - stock.picking record of a terminal transfer
                    location - stock.location scanned
                    back     - URL of the document page
        Return: Redirect to the document page
        """
        src, dst = self._cursor(picking)

        # The location must be inside the source or the destination of the document
        roots = [
            root
            for root in (picking.location_id, picking.location_dest_id)
            if location._child_of(root)
        ]
        if not roots:
            return self._fail(
                _("%s is not part of this transfer.", location.complete_name), back
            )

        # Inside both (e.g. Stock and Stock/Van): the more specific one, the
        # deeper in the tree, decides
        root = max(roots, key=lambda r: len(r.parent_path or ""))
        if root == picking.location_id:
            src = location
            self._flash(_("Taking from: %s", location.complete_name))
        else:
            dst = location
            self._flash(_("Putting into: %s", location.complete_name))
        self._set_cursor(picking, src, dst)
        return request.redirect(back)

    @http.route(
        f"{BASE}/doc/<int:picking_id>/riga",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_line(self, picking_id, line_id=None, qty=None, **kw):
        """
        Summary: Fix the quantity of a read line (0 or empty removes it)
        Parameters: picking_id - id of the stock.picking
                    line_id    - id of the stock.terminal.line
                    qty        - new quantity
        Return: Redirect to the document page
        """
        picking = self._picking(picking_id)
        line = self._browse("stock.terminal.line", line_id)
        return self._run(
            lambda: picking.stl_set_line_qty(line, _qty(qty, 0.0)),
            self._doc_url(picking),
        )

    @http.route(
        f"{BASE}/doc/<int:picking_id>/riserva",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_reserve(self, picking_id, **kw):
        """
        Summary: "Check availability" button: ask Odoo to reserve the document again
        Parameters: picking_id - id of the stock.picking
        Return: Redirect to the document page
        """
        picking = self._picking(picking_id)
        return self._run(picking.action_assign, self._doc_url(picking))

    @http.route(
        f"{BASE}/doc/<int:picking_id>/annulla",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_cancel(self, picking_id, **kw):
        """
        Summary: Cancel a terminal transfer not validated yet, deleting it. Any other
                 document gives NotFound (404)
        Parameters: picking_id - id of the stock.picking
        Return: Redirect to the new transfer page
        """
        picking = self._picking(picking_id)
        if not picking.stl_direct or picking.state != "draft":
            raise NotFound()

        def action():
            """
            Summary: Delete the transfer and confirm it
            """
            picking.unlink()
            self._flash(_("Transfer cancelled"))

        return self._run(action, f"{BASE}/trasferimento")

    @http.route(
        f"{BASE}/doc/<int:picking_id>/valida",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_validate(self, picking_id, backorder=None, **kw):
        """
        Summary: "Validate" button and the choices of the missing units dialog
        Parameters: picking_id - id of the stock.picking
                    backorder  - "1" keep the rest open, "0" no backorder, empty
                                 not chosen yet
        Return: Redirect, see _validate_flow
        """
        picking = self._picking(picking_id)
        return self._validate_flow(picking, backorder)

    @http.route(
        f"{BASE}/doc/<int:picking_id>/verifica",
        type="http",
        auth="public",
        methods=["POST"],
        sitemap=False,
    )
    @_terminal_page
    def document_check(
        self, picking_id, line_ids=None, counted=None, confirm=None, **kw
    ):
        """
        Summary: Answer of the stock check dialog, then go on with the validation
        Parameters: picking_id - id of the stock.picking
                    line_ids   - ids of the checked lines, comma separated
                    counted    - units counted by the operator
                    confirm    - set when the operator confirms the expected quantity
        Return: Redirect, see _validate_flow; back to the dialog on errors
        """
        picking = self._picking(picking_id)

        # Only lines of this document: the ids come from the page
        ids = [int(i) for i in (line_ids or "").split(",") if i.isdigit()]
        lines = (
            request.env["stock.terminal.line"]
            .browse(ids)
            .exists()
            .filtered(lambda tl: tl.picking_id == picking)
        )
        back = self._doc_url(picking, "verifica")

        # Either confirm or a count is needed
        if not confirm and counted in (None, ""):
            return self._fail(_("Enter how many units you counted."), back)

        # Record the check, then the next check or the validation
        ok, _result = self._try(
            lambda: picking.stl_confirm_check(lines, None if confirm else _qty(counted))
        )
        if not ok:
            return request.redirect(back)
        return self._validate_flow(picking, kw.get("backorder"))

    def _validate_flow(self, picking, backorder):
        """
        Summary: Steps of the validation: stock checks first, then the backorder choice
                 if units are missing, then the validation itself. Each step sends the
                 operator to its dialog, and the dialog comes back here
        Parameters: picking   - stock.picking record
                    backorder - "1" keep the rest open, "0" no backorder, None or ""
                                not chosen yet
        Return: Redirect to the next dialog, back to the document on errors, or to
                the list after the validation
        """
        back = self._doc_url(picking)

        # Reservation redone from a computer: the reads can no longer be matched
        unlinked = picking._stl_unlinked_lines()
        if unlinked:
            # Their units can no longer be matched to the document: clear them,
            # the operator reads the units again.
            unlinked.unlink()
            return self._fail(picking._stl_unlinked_message(), back)

        # Stock checks still to do, then the choice about the missing units
        if picking.stl_next_check():
            return request.redirect(self._doc_url(picking, "verifica"))
        if backorder in (None, "") and picking.stl_missing():
            return request.redirect(self._doc_url(picking, "mancanti"))

        # Validation
        ok, _result = self._try(
            lambda: picking.stl_validate(backorder=backorder != "0")
        )
        if not ok:
            return request.redirect(back)
        self._flash(_("%s validated", picking.name))
        self._clear_cursor(picking)

        # Back to where the operator started: new transfer or the document list
        if picking.stl_direct:
            return request.redirect(f"{BASE}/trasferimento")
        return request.redirect(f"{BASE}/documenti/{self._doc_kind(picking)}")
