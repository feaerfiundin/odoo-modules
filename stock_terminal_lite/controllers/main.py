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

BASE = "/magazzino"
SESSION_FLASH = "stl_flash"
SESSION_CURSOR = "stl_cursor"
GUARD_MODEL = "auth.session.guard.session"


def _doc_types():
    """{list (URL): (Odoo picking type code, translated label)} of the document lists."""
    return {
        "consegne": ("outgoing", _("Picking (deliveries)")),
        "ricevimenti": ("incoming", _("Receipts")),
    }


def _terminal_page(func):
    """Page reserved to inventory users; the others go to the lightweight login."""

    @functools.wraps(func)
    def wrapper(self, *args, **kw):
        user = request.env.user
        if not request.session.uid or user._is_public():
            return request.redirect(f"{BASE}/login")
        if not user.has_group("stock.group_stock_user"):
            return self._render("stock_terminal_lite.page_message", {
                "title": _("Access denied"),
                "message": _("User %s has no inventory access rights.", user.name),
            })
        return func(self, *args, **kw)

    return wrapper


def _qty(value, default=1.0):
    try:
        value = float(str(value).replace(",", ".")) if value not in (None, "") else default
    except ValueError as e:
        raise UserError(_("Invalid quantity: %s", value)) from e
    if not math.isfinite(value):
        raise UserError(_("Invalid quantity: %s", value))
    return value


def _html_lang():
    """Language of the page for the <html lang> attribute (e.g. "it")."""
    return (request.env.lang or "en_US").split("_")[0]


def _short(location):
    """Short location name: the last two parts of the path."""
    if not location:
        return ""
    parts = (location.complete_name or location.name).split("/")
    return "/".join(parts[-2:])


class StockTerminal(http.Controller):
    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _flash(self, message, kind="ok"):
        flashes = request.session.get(SESSION_FLASH) or []
        flashes.append([kind, message])
        request.session[SESSION_FLASH] = flashes

    def _render(self, template, values=None):
        values = dict(values or {})
        values.setdefault("flashes", request.session.pop(SESSION_FLASH, None) or [])
        values.update({"base": BASE, "fmt": _fmt, "short": _short, "html_lang": _html_lang(),
                       "default_title": _("Warehouse"),
                       "user": request.env.user, "csrf": request.csrf_token(),
                       "guard_config": self._guard_config()})
        response = request.render(template, values)
        response.headers["Cache-Control"] = "no-store"
        return response

    def _guard_config(self):
        """Idle timer of auth_session_guard, if installed."""
        user = request.env.user
        if GUARD_MODEL not in request.env or not request.session.uid or user._is_public():
            return ""
        return request.env[GUARD_MODEL]._guard_client_config_json(user, terminal=True, logout_url=f"{BASE}/esci")

    def _try(self, func):
        """Run `func` in a savepoint; an error becomes a red message.
        Return (succeeded, result)."""
        try:
            with request.env.cr.savepoint():
                return True, func()
        except (UserError, ValidationError) as e:
            self._flash(e.args[0] if e.args else str(e), "err")
            return False, None

    def _run(self, action, redirect):
        """Run `action` with _try; a returned text becomes a yellow warning."""
        ok, result = self._try(action)
        if ok and isinstance(result, str) and result:
            self._flash(result, "warn")
        return request.redirect(redirect)

    def _browse(self, model, record_id):
        """Existing record with that id; empty if the id is missing or the record does not exist."""
        records = request.env[model]
        if not record_id or not str(record_id).isdigit():
            return records
        return records.browse(int(record_id)).exists()

    def _doc_url(self, picking, fase=None):
        """Document page, optionally opened on a phase (verifica = check, mancanti = missing)."""
        url = f"{BASE}/doc/{picking.id}"
        return f"{url}?fase={fase}" if fase else url

    def _pending_domain(self, picking_type_code):
        """Documents of a type still to process: ready or waiting for availability."""
        return [("picking_type_code", "=", picking_type_code),
                ("state", "in", ("assigned", "confirmed"))]

    def _picking(self, picking_id):
        picking = request.env["stock.picking"].browse(int(picking_id)).exists()
        if not picking:
            raise NotFound()
        return picking

    def _cursor(self, picking):
        cursors = request.session.get(SESSION_CURSOR) or {}
        src_id, dst_id = cursors.get(str(picking.id)) or [False, False]
        Location = request.env["stock.location"]
        src = Location.browse(src_id).exists() or picking.location_id
        dst = Location.browse(dst_id).exists() or picking.location_dest_id
        return src, dst

    def _set_cursor(self, picking, src, dst):
        cursors = dict(request.session.get(SESSION_CURSOR) or {})
        cursors[str(picking.id)] = [src.id, dst.id]
        request.session[SESSION_CURSOR] = cursors

    def _clear_cursor(self, picking):
        cursors = dict(request.session.get(SESSION_CURSOR) or {})
        if cursors.pop(str(picking.id), None):
            request.session[SESSION_CURSOR] = cursors

    def _doc_kind(self, picking):
        """List a validated document goes back to; deliveries for the other types."""
        for kind, (code, _label) in _doc_types().items():
            if code == picking.picking_type_code:
                return kind
        return "consegne"

    def _van_locations(self):
        Location = request.env["stock.location"]
        if "is_van" not in Location._fields:
            return Location
        return Location.search([("is_van", "=", True)], order="complete_name")

    def _main_locations(self):
        warehouses = request.env["stock.warehouse"].search(
            [("company_id", "in", request.env.user.company_ids.ids)])
        return warehouses.lot_stock_id | self._van_locations()

    def _search_locations(self, code):
        return request.env["stock.location"].search([
            ("usage", "=", "internal"), ("complete_name", "ilike", code)],
            limit=20, order="complete_name")

    def _search_products(self, code):
        return request.env["product.product"].search([
            ("is_storable", "=", True), "|", "|",
            ("default_code", "ilike", code), ("barcode", "ilike", code),
            ("name", "ilike", code)], limit=15)

    def _scanned_product(self, code, pid):
        """Product chosen from the list (pid) or scanned (code): (product, error).
        A code matching no product gives an empty product."""
        if pid:
            return self._browse("product.product", pid), None
        try:
            return request.env["stock.terminal.line"]._stl_find_product(
                code, raise_if_missing=False), None
        except UserError as e:
            return request.env["product.product"], e.args[0]

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------
    @http.route(f"{BASE}/login", type="http", auth="none", methods=["GET", "POST"],
                sitemap=False, readonly=False)
    def login(self, login=None, password=None, **kw):
        ensure_db()
        if request.env.uid is None:
            if request.session.uid is None:
                request.env["ir.http"]._auth_method_public()
            else:
                request.update_env(user=request.session.uid)
        values = {"login": login or request.session.get("auth_login") or "", "html_lang": _html_lang(),
                  "default_title": _("Warehouse")}
        if request.httprequest.method == "POST":
            try:
                request.session.authenticate(request.db, {
                    "login": login, "password": password, "type": "password"})
                if not request.session.uid:
                    # Two-factor authentication: the standard page is needed.
                    return request.redirect("/web/login/totp")
                return request.redirect(BASE)
            except AccessDenied:
                values["error"] = _("Wrong login or password")
        elif request.session.uid:
            return request.redirect(BASE)
        response = request.render("stock_terminal_lite.page_login", dict(
            values, base=BASE, csrf=request.csrf_token(), flashes=[]))
        response.headers["Cache-Control"] = "no-store"
        return response

    @http.route(f"{BASE}/esci", type="http", auth="public", sitemap=False)
    def logout(self, **kw):
        if request.session.uid and GUARD_MODEL in request.env:
            request.env[GUARD_MODEL]._guard_logout(request)
        request.session.logout(keep_db=True)
        return request.redirect(f"{BASE}/login")

    @http.route(BASE, type="http", auth="public", sitemap=False)
    @_terminal_page
    def home(self, **kw):
        Picking = request.env["stock.picking"]
        counts = {}
        doc_types = _doc_types()
        for key, (code, _label) in doc_types.items():
            counts[key] = Picking.search_count(self._pending_domain(code))
        return self._render("stock_terminal_lite.page_home", {
            "counts": counts, "doc_types": doc_types})

    # ------------------------------------------------------------------
    # Inventory
    # ------------------------------------------------------------------
    @http.route(f"{BASE}/inventario", type="http", auth="public", sitemap=False)
    @_terminal_page
    def inventory(self, loc=None, **kw):
        Line = request.env["stock.terminal.line"]
        location = self._browse("stock.location", loc)
        quants = Line.stl_counted_quants(location) if location else []
        return self._render("stock_terminal_lite.page_inventory", {
            "location": location, "quants": quants})

    @http.route(f"{BASE}/inventario/leggi", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def inventory_scan(self, loc=None, code=None, qty=None, pid=None, **kw):
        Line = request.env["stock.terminal.line"]
        location = self._browse("stock.location", loc)
        back = f"{BASE}/inventario" + (f"?loc={location.id}" if location else "")
        code = (code or "").strip()
        scanned_loc = Line._stl_find_location(code) if code and not pid else None
        if scanned_loc:
            return request.redirect(f"{BASE}/inventario?loc={scanned_loc.id}")
        if not location:
            choices = self._search_locations(code) if code else []
            if len(choices) == 1:
                return request.redirect(f"{BASE}/inventario?loc={choices.id}")
            if choices:
                return self._render("stock_terminal_lite.page_inventory", {
                    "location": None, "quants": [], "location_choices": choices})
            self._flash(_("Location not found: %s", code), "err")
            return request.redirect(back)
        product, error = self._scanned_product(code, pid)
        if error:
            self._flash(error, "err")
            return request.redirect(back)
        if not product and code and not pid:
            choices = self._search_products(code)
            if choices:
                return self._render("stock_terminal_lite.page_inventory", {
                    "location": location, "quants": Line.stl_counted_quants(location),
                    "product_choices": choices, "qty": qty})
        if not product:
            self._flash(_("Unknown code: %s", code), "err")
            return request.redirect(back)

        def action():
            quant = Line.stl_count(product, location, _qty(qty))
            self._flash(_("%(product)s: %(qty)s counted", product=product.display_name,
                          qty=_fmt(quant.inventory_quantity)))

        return self._run(action, back)

    @http.route(f"{BASE}/inventario/imposta", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def inventory_set(self, quant_id=None, qty=None, **kw):
        quant = request.env["stock.quant"].browse(int(quant_id)).exists()
        if not quant:
            raise NotFound()
        back = f"{BASE}/inventario?loc={quant.location_id.id}"

        def action():
            if qty in (None, ""):
                # Clear the count
                quant.with_context(inventory_mode=True).action_clear_inventory_quantity()
                return _("Count cleared")
            # Write on the row shown (it may carry a lot, package or owner).
            quant.with_context(inventory_mode=True).write({
                "inventory_quantity": max(_qty(qty), 0.0), "user_id": request.env.uid,
                "inventory_quantity_set": True})
            return ""

        return self._run(action, back)

    # ------------------------------------------------------------------
    # Picking and receipts
    # ------------------------------------------------------------------
    @http.route(f"{BASE}/documenti/<string:kind>", type="http", auth="public", sitemap=False)
    @_terminal_page
    def documents(self, kind, **kw):
        doc_types = _doc_types()
        if kind not in doc_types:
            raise NotFound()
        code, label = doc_types[kind]
        pickings = request.env["stock.picking"].search(
            self._pending_domain(code), order="scheduled_date, id", limit=80)
        return self._render("stock_terminal_lite.page_documents", {
            "kind": kind, "label": label, "pickings": pickings})

    @http.route(f"{BASE}/documenti/<string:kind>/cerca", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def documents_search(self, kind, code=None, **kw):
        if kind not in _doc_types():
            raise NotFound()
        code = (code or "").strip()
        picking = request.env["stock.picking"].search([
            ("picking_type_code", "=", _doc_types()[kind][0]),
            ("state", "not in", ("done", "cancel")),
            "|", ("name", "=ilike", escape_psql(code)), ("origin", "=ilike", escape_psql(code))],
            limit=1)
        if not picking:
            self._flash(_("Document not found: %s", code), "err")
            return request.redirect(f"{BASE}/documenti/{kind}")
        return request.redirect(self._doc_url(picking))

    # ------------------------------------------------------------------
    # Direct transfers
    # ------------------------------------------------------------------
    @http.route(f"{BASE}/trasferimento", type="http", auth="public", sitemap=False)
    @_terminal_page
    def transfer(self, da=None, **kw):
        src = self._browse("stock.location", da)
        open_transfers = request.env["stock.picking"].search([
            ("stl_direct", "=", True), ("state", "=", "draft"),
            ("create_uid", "=", request.env.uid)], order="id desc")
        return self._render("stock_terminal_lite.page_transfer_start", {
            "src": src, "choices": self._main_locations(),
            "open_transfers": open_transfers})

    @http.route(f"{BASE}/trasferimento/scegli", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def transfer_choose(self, da=None, a=None, code=None, **kw):
        Location = request.env["stock.location"]
        src = self._browse("stock.location", da)
        dst = self._browse("stock.location", a)
        if code:
            found = request.env["stock.terminal.line"]._stl_find_location(code)
            if not found:
                choices = self._search_locations(code.strip())
                found = choices if len(choices) == 1 else Location
            if not found:
                self._flash(_("Location not found: %s", code), "err")
                return request.redirect(f"{BASE}/trasferimento" + (f"?da={src.id}" if src else ""))
            if src:
                dst = found
            else:
                src = found
        if not src:
            return request.redirect(f"{BASE}/trasferimento")
        if not dst:
            return request.redirect(f"{BASE}/trasferimento?da={src.id}")

        picking = None

        def action():
            nonlocal picking
            picking = request.env["stock.picking"].stl_transfer_create(src, dst)

        response = self._run(action, f"{BASE}/trasferimento?da={src.id}")
        if picking:
            return request.redirect(self._doc_url(picking))
        return response

    # ------------------------------------------------------------------
    # Document: reads, check, validation
    # ------------------------------------------------------------------
    @http.route(f"{BASE}/doc/<int:picking_id>", type="http", auth="public", sitemap=False)
    @_terminal_page
    def document(self, picking_id, fase=None, **kw):
        picking = self._picking(picking_id)
        values = {"picking": picking, "fase": fase, "rows": self._rows(picking)}
        if picking.stl_direct:
            values["cur_src"], values["cur_dst"] = self._cursor(picking)
        if fase == "verifica":
            group = picking.stl_next_check()
            if group:
                values["check"] = {
                    "product": group.product_id,
                    "location": group.location_id,
                    "taken": sum(group.mapped("qty")),
                    "expected": picking.stl_expected_after(group.product_id, group.location_id),
                    "line_ids": ",".join(str(i) for i in group.ids),
                }
            else:
                values["fase"] = None
        elif fase == "mancanti":
            values["missing"] = picking.stl_missing()
        elif fase == "scegli":
            values["product_choices"] = self._search_products(kw.get("code") or "")
            values["qty"] = kw.get("qty")
        return self._render("stock_terminal_lite.page_document", values)

    def _rows(self, picking):
        """Rows to show: for picking/receipts, one per move line."""
        rows = []
        if picking.stl_direct:
            for tl in picking.stl_line_ids:
                rows.append({"line": tl, "product": tl.product_id, "src": tl.location_id,
                             "dst": tl.location_dest_id, "read": tl.qty, "todo": None})
            return rows
        internal_src = picking.picking_type_code != "incoming"
        mls = picking.move_line_ids.sorted(
            lambda ml: (ml.location_id.complete_name or "", ml.product_id.default_code or "")
            if internal_src else (ml.product_id.default_code or "", ml.id))
        for ml in mls:
            tl = picking._stl_lines_for(ml)[:1]
            rows.append({"line": tl, "product": ml.product_id, "src": ml.location_id,
                         "dst": ml.location_dest_id, "read": tl.qty if tl else 0.0,
                         "todo": ml.quantity})
        for move in picking.move_ids.filtered(lambda m: m.state not in ("done", "cancel")):
            short = move.product_uom_qty - move.quantity
            if float_compare(short, 0, precision_rounding=move.product_uom.rounding) > 0:
                rows.append({"line": None, "product": move.product_id, "src": None,
                             "dst": None, "read": 0.0, "todo": short, "unavailable": True})
        return rows

    @http.route(f"{BASE}/doc/<int:picking_id>/leggi", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def document_scan(self, picking_id, code=None, qty=None, pid=None, **kw):
        picking = self._picking(picking_id)
        back = self._doc_url(picking)
        Line = request.env["stock.terminal.line"]
        code = (code or "").strip()
        if picking.stl_direct and code and not pid:
            location = Line._stl_find_location(code)
            if location:
                return self._move_cursor(picking, location, back)
        product, error = self._scanned_product(code, pid)
        if error:
            self._flash(error, "err")
            return request.redirect(back)
        if not product and code and not pid and picking.stl_direct:
            if self._search_products(code):
                return request.redirect(
                    f"{back}?" + urlencode({"fase": "scegli", "code": code, "qty": qty or ""}))
        if not product:
            self._flash(_("Unknown code: %s", code), "err")
            return request.redirect(back)
        if picking.stl_direct:
            src, dst = self._cursor(picking)

            def action():
                line = picking.stl_transfer_add(product, src, dst, _qty(qty))
                if line:
                    self._flash(_("%(product)s: %(qty)s from %(src)s", product=product.display_name,
                                  qty=_fmt(line.qty), src=_short(src)))
                return ""
        else:
            def action():
                return picking.stl_scan_product(product, _qty(qty))

        return self._run(action, back)

    def _move_cursor(self, picking, location, back):
        """A location scanned in a transfer changes the source or the destination."""
        src, dst = self._cursor(picking)
        roots = [root for root in (picking.location_id, picking.location_dest_id)
                 if location._child_of(root)]
        if not roots:
            self._flash(_("%s is not part of this transfer.",
                          location.complete_name), "err")
            return request.redirect(back)
        root = max(roots, key=lambda r: len(r.parent_path or ""))
        if root == picking.location_id:
            src = location
            self._flash(_("Taking from: %s", location.complete_name))
        else:
            dst = location
            self._flash(_("Putting into: %s", location.complete_name))
        self._set_cursor(picking, src, dst)
        return request.redirect(back)

    @http.route(f"{BASE}/doc/<int:picking_id>/riga", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def document_line(self, picking_id, line_id=None, qty=None, **kw):
        picking = self._picking(picking_id)
        line = self._browse("stock.terminal.line", line_id)
        return self._run(lambda: picking.stl_set_line_qty(line, _qty(qty, 0.0)),
                         self._doc_url(picking))

    @http.route(f"{BASE}/doc/<int:picking_id>/riserva", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def document_reserve(self, picking_id, **kw):
        picking = self._picking(picking_id)
        return self._run(picking.action_assign, self._doc_url(picking))

    @http.route(f"{BASE}/doc/<int:picking_id>/annulla", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def document_cancel(self, picking_id, **kw):
        picking = self._picking(picking_id)
        if not picking.stl_direct or picking.state != "draft":
            raise NotFound()

        def action():
            picking.unlink()
            self._flash(_("Transfer cancelled"))

        return self._run(action, f"{BASE}/trasferimento")

    @http.route(f"{BASE}/doc/<int:picking_id>/valida", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def document_validate(self, picking_id, backorder=None, **kw):
        picking = self._picking(picking_id)
        return self._validate_flow(picking, backorder)

    @http.route(f"{BASE}/doc/<int:picking_id>/verifica", type="http", auth="public",
                methods=["POST"], sitemap=False)
    @_terminal_page
    def document_check(self, picking_id, line_ids=None, counted=None, confirm=None, **kw):
        picking = self._picking(picking_id)
        ids = [int(i) for i in (line_ids or "").split(",") if i.isdigit()]
        lines = request.env["stock.terminal.line"].browse(ids).exists().filtered(
            lambda tl: tl.picking_id == picking)
        back = self._doc_url(picking, "verifica")
        if not confirm and counted in (None, ""):
            self._flash(_("Enter how many units you counted."), "err")
            return request.redirect(back)
        ok, _result = self._try(
            lambda: picking.stl_confirm_check(lines, None if confirm else _qty(counted)))
        if not ok:
            return request.redirect(back)
        return self._validate_flow(picking, kw.get("backorder"))

    def _validate_flow(self, picking, backorder):
        back = self._doc_url(picking)
        unlinked = picking._stl_unlinked_lines()
        if unlinked:
            # Their units can no longer be matched to the document: clear them,
            # the operator reads the units again.
            unlinked.unlink()
            self._flash(picking._stl_unlinked_message(), "err")
            return request.redirect(back)
        if picking.stl_next_check():
            return request.redirect(self._doc_url(picking, "verifica"))
        if backorder in (None, "") and picking.stl_missing():
            return request.redirect(self._doc_url(picking, "mancanti"))
        ok, _result = self._try(lambda: picking.stl_validate(backorder=backorder != "0"))
        if not ok:
            return request.redirect(back)
        self._flash(_("%s validated", picking.name))
        self._clear_cursor(picking)
        if picking.stl_direct:
            return request.redirect(f"{BASE}/trasferimento")
        return request.redirect(f"{BASE}/documenti/{self._doc_kind(picking)}")
