"""Lightweight pages for warehouse terminals (server-side HTML, no Odoo assets).

They also work with old browsers (Chromium 64): each scanner read is a plain form
submission and the response is a page of a few KB.
"""

from werkzeug.exceptions import NotFound

from odoo import _, http
from odoo.exceptions import AccessDenied
from odoo.http import request
from odoo.tools.sql import escape_psql

from odoo.addons.web.controllers.utils import ensure_db

from ..models.stl_common import _fmt
from .common import (
    BASE,
    GUARD_MODEL,
    StockTerminalBase,
    _doc_types,
    _html_lang,
    _qty,
    _terminal_page,
)


class StockTerminal(StockTerminalBase):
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
                 quantity is empty. Raise NotFound (404) if the row id is missing,
                 not a number or of a row that does not exist
        Parameters: quant_id - id of the stock.quant of the row
                    qty      - new counted quantity (empty = clear the count)
        Return: Redirect to the inventory page of the row's location
        """
        quant = self._browse("stock.quant", quant_id)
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
