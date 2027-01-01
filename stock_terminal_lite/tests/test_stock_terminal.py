import re

from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged


class StockTerminalCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Shared data: a warehouse user, three shelves inside Stock (A, B and a
                 van), two storable products with stock (10 Filter on A, 5 Belt on B), a
                 customer
        """
        super().setUpClass()
        cls.user = new_test_user(
            cls.env,
            login="stl_magazziniere",
            name="Test Warehouse Operator",
            groups="stock.group_stock_user",
            password="stl_magazziniere",
        )
        cls.env = cls.env(user=cls.user)

        # Locations: three shelves inside the warehouse stock
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.stock = cls.warehouse.lot_stock_id
        Location = cls.env["stock.location"].sudo()
        cls.shelf_a = Location.create(
            {"name": "STL Shelf A", "location_id": cls.stock.id}
        )
        cls.shelf_b = Location.create(
            {"name": "STL Shelf B", "location_id": cls.stock.id}
        )
        cls.van = Location.create({"name": "STL Van", "location_id": cls.stock.id})

        # Products, with stock on shelves A and B
        Product = cls.env["product.product"].sudo()
        cls.product = Product.create(
            {"name": "STL Filter", "default_code": "STL-FILTRO", "is_storable": True}
        )
        cls.product_bc = Product.create(
            {
                "name": "STL Belt",
                "default_code": "STL-CINGHIA",
                "barcode": "8000000000017",
                "is_storable": True,
            }
        )
        Quant = cls.env["stock.quant"].sudo()
        Quant._update_available_quantity(cls.product, cls.shelf_a, 10)
        Quant._update_available_quantity(cls.product_bc, cls.shelf_b, 5)
        cls.Line = cls.env["stock.terminal.line"]
        cls.customer = cls.env["res.partner"].sudo().create({"name": "STL Customer"})

    def _qty(self, product, location):
        """
        Summary: On-hand quantity of a product in a location
        Parameters: product  - product.product record
                    location - stock.location record
        Return: Float, sum of the quants
        """
        return sum(
            self.env["stock.quant"]
            .sudo()
            .search(
                [("product_id", "=", product.id), ("location_id", "=", location.id)]
            )
            .mapped("quantity")
        )

    def _delivery(self, product, qty):
        """
        Summary: Create a delivery of one product from Stock, confirmed and reserved
        Parameters: product - product.product to deliver
                    qty     - units requested
        Return: The stock.picking
        """
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.warehouse.out_type_id.id,
                "partner_id": self.customer.id,
                "location_id": self.stock.id,
                "location_dest_id": self.env.ref("stock.stock_location_customers").id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "name": product.name,
                            "product_id": product.id,
                            "product_uom_qty": qty,
                            "product_uom": product.uom_id.id,
                            "location_id": self.stock.id,
                            "location_dest_id": self.env.ref(
                                "stock.stock_location_customers"
                            ).id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()
        return picking

    def _last_note(self, product):
        """
        Summary: Last note posted on a product (where the stock checks are written)
        Parameters: product - product.product record
        Return: mail.message record, empty if none
        """
        return (
            self.env["mail.message"]
            .sudo()
            .search(
                [
                    ("model", "=", "product.template"),
                    ("res_id", "=", product.product_tmpl_id.id),
                    ("message_type", "=", "comment"),
                ],
                order="id desc",
                limit=1,
            )
        )


class TestStockTerminal(StockTerminalCommon):
    def test_find_codes(self):
        """
        Summary: Product by internal reference (any case) and barcode (with spaces),
                 unknown code with and without error, generated location barcode,
                 location by barcode and by full name
        """
        self.assertEqual(self.Line._stl_find_product("stl-filtro"), self.product)
        self.assertEqual(
            self.Line._stl_find_product(" 8000000000017 "), self.product_bc
        )
        with self.assertRaises(UserError):
            self.Line._stl_find_product("NON-ESISTE")
        self.assertFalse(
            self.Line._stl_find_product("NON-ESISTE", raise_if_missing=False)
        )

        # Locations: generated barcode and full name
        self.shelf_a.sudo().action_stl_generate_barcodes()
        self.assertEqual(self.shelf_a.barcode, "LOC%05d" % self.shelf_a.id)
        self.assertEqual(
            self.Line._stl_find_location(self.shelf_a.barcode), self.shelf_a
        )
        self.assertEqual(
            self.Line._stl_find_location(self.shelf_b.complete_name), self.shelf_b
        )

    def test_find_codes_literal(self):
        """
        Summary: '_' and '%' in a scanned code are characters, not LIKE wildcards
        """
        Product = self.env["product.product"].sudo()
        exact = Product.create(
            {"name": "STL U", "default_code": "STL_U1", "is_storable": True}
        )
        Product.create({"name": "STL X", "default_code": "STLXU1", "is_storable": True})
        self.assertEqual(self.Line._stl_find_product("stl_u1"), exact)
        self.assertFalse(self.Line._stl_find_product("STL%", raise_if_missing=False))
        self.assertFalse(self.Line._stl_find_location("%"))

    def test_inventory_count(self):
        """
        Summary: Counts add up, replace with absolute=True, do not change the stock and
                 appear among the counted quants
        """
        self.Line.stl_count(self.product, self.shelf_a, 1)
        quant = self.Line.stl_count(self.product, self.shelf_a, 2)
        self.assertEqual(quant.inventory_quantity, 3)
        self.assertTrue(quant.inventory_quantity_set)
        self.assertEqual(quant.user_id, self.user)
        self.assertEqual(
            self._qty(self.product, self.shelf_a), 10, "Count only, not applied"
        )

        # absolute=True replaces the count
        quant = self.Line.stl_count(self.product, self.shelf_a, 9, absolute=True)
        self.assertEqual(quant.inventory_quantity, 9)

        # First count of a product never stored there
        new = self.Line.stl_count(self.product_bc, self.shelf_a, 2)
        self.assertEqual(new.location_id, self.shelf_a)
        self.assertEqual(new.inventory_quantity, 2)
        self.assertIn(new, self.Line.stl_counted_quants(self.shelf_a))

    def test_delivery_with_check_ok(self):
        """
        Summary: Delivery read in full with the check confirmed: reading limits,
                 validation refused before the check, stock taken and note by the
                 operator
        """
        picking = self._delivery(self.product, 3)
        self.assertEqual(picking.state, "assigned")

        # Reads: all 3 units, then more of them or another product are refused
        picking.stl_scan_product(self.product, 2)
        picking.stl_scan_product(self.product)
        with self.assertRaises(UserError):
            picking.stl_scan_product(self.product)
        with self.assertRaises(UserError):
            picking.stl_scan_product(self.product_bc)

        # Validation needs the check first: 10 on the shelf - 3 taken = 7
        with self.assertRaises(UserError):
            picking.stl_validate()
        group = picking.stl_next_check()
        self.assertEqual(group.location_id, self.shelf_a)
        self.assertEqual(picking.stl_expected_after(self.product, self.shelf_a), 7)
        picking.stl_confirm_check(group)
        self.assertFalse(picking.stl_next_check())
        self.assertFalse(picking.stl_missing())

        # Validation: stock taken and note by the operator
        picking.stl_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self._qty(self.product, self.shelf_a), 7)
        note = self._last_note(self.product)
        self.assertEqual(note.author_id, self.user.partner_id)
        self.assertIn("Stock checked", note.body)
        self.assertIn(picking.name, note.body)

    def test_delivery_with_difference(self):
        """
        Summary: A count different from the expected one goes to the physical inventory
                 and to the product note
        """
        picking = self._delivery(self.product, 4)
        picking.stl_scan_product(self.product, 4)
        picking.stl_confirm_check(picking.stl_next_check(), counted=5)
        picking.stl_validate()
        quant = self.env["stock.quant"].search(
            [
                ("product_id", "=", self.product.id),
                ("location_id", "=", self.shelf_a.id),
            ]
        )
        self.assertEqual(quant.quantity, 6)
        self.assertTrue(quant.inventory_quantity_set)
        self.assertEqual(quant.inventory_quantity, 5)
        self.assertEqual(quant.inventory_diff_quantity, -1)
        self.assertIn("Stock difference", self._last_note(self.product).body)

    def test_delivery_backorder(self):
        """
        Summary: Units missing with backorder: the rest stays open in a new document
        """
        picking = self._delivery(self.product, 5)
        picking.stl_scan_product(self.product, 3)
        self.assertEqual(picking.stl_missing().product_id, self.product)
        picking.stl_confirm_check(picking.stl_next_check())
        picking.stl_validate(backorder=True)
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.move_ids.quantity, 3)
        backorder = self.env["stock.picking"].search(
            [("backorder_id", "=", picking.id)]
        )
        self.assertEqual(backorder.move_ids.product_uom_qty, 2)

    def test_delivery_no_backorder(self):
        """
        Summary: Units missing without backorder: no new document
        """
        picking = self._delivery(self.product, 5)
        picking.stl_scan_product(self.product, 1)
        picking.stl_confirm_check(picking.stl_next_check())
        picking.stl_validate(backorder=False)
        self.assertEqual(picking.state, "done")
        self.assertFalse(
            self.env["stock.picking"].search([("backorder_id", "=", picking.id)])
        )
        self.assertEqual(self._qty(self.product, self.shelf_a), 9)

    def test_validate_after_reservation_redone(self):
        """
        Summary: Reservation redone after the reads: validation is refused
        """
        picking = self._delivery(self.product, 3)
        picking.stl_scan_product(self.product, 2)
        picking.do_unreserve()
        picking.action_assign()
        self.assertTrue(picking._stl_unlinked_lines())
        with self.assertRaisesRegex(UserError, "read the units again"):
            picking.stl_validate()

    def test_set_line_qty(self):
        """
        Summary: Fixing a read line: not above the reserved quantity, 0 deletes it
        """
        picking = self._delivery(self.product, 3)
        picking.stl_scan_product(self.product, 3)
        line = picking.stl_line_ids
        with self.assertRaises(UserError):
            picking.stl_set_line_qty(line, 4)
        picking.stl_set_line_qty(line, 2)
        self.assertEqual(line.qty, 2)
        picking.stl_set_line_qty(line, 0)
        self.assertFalse(picking.stl_line_ids)

    def test_receipt_over_quantity(self):
        """
        Summary: Receipt: more units than expected are accepted with a warning, and
                 nothing is checked because the units come from the supplier
        """
        receipt = self.env["stock.picking"].create(
            {
                "picking_type_id": self.warehouse.in_type_id.id,
                "location_id": self.env.ref("stock.stock_location_suppliers").id,
                "location_dest_id": self.stock.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "name": self.product.name,
                            "product_id": self.product.id,
                            "product_uom_qty": 5,
                            "product_uom": self.product.uom_id.id,
                            "location_id": self.env.ref(
                                "stock.stock_location_suppliers"
                            ).id,
                            "location_dest_id": self.stock.id,
                        },
                    )
                ],
            }
        )

        # 5 expected, 6 read
        receipt.action_confirm()
        receipt.stl_scan_product(self.product, 5)
        warning = receipt.stl_scan_product(self.product, 1)
        self.assertTrue(warning)
        self.assertFalse(receipt.stl_next_check(), "No check on external locations")
        receipt.stl_validate()
        self.assertEqual(receipt.state, "done")
        self.assertEqual(receipt.move_ids.quantity, 6)

    def test_direct_transfer_to_van(self):
        """
        Summary: Transfer from two shelves to the van: lines grouped by product and
                 locations, destination outside the document refused, checks, stock
                 moved
        """
        Picking = self.env["stock.picking"]
        with self.assertRaises(UserError):
            Picking.stl_transfer_create(self.van, self.van)
        picking = Picking.stl_transfer_create(self.stock, self.van)
        self.assertTrue(picking.stl_direct)

        # Reads: 3 + 1 Filter from A (one line), 2 Belt from B; shelf B is not in the
        # destination
        picking.stl_transfer_add(self.product, self.shelf_a, self.van, 3)
        picking.stl_transfer_add(self.product, self.shelf_a, self.van, 1)
        picking.stl_transfer_add(self.product_bc, self.shelf_b, self.van, 2)
        with self.assertRaises(UserError):
            picking.stl_transfer_add(self.product, self.shelf_a, self.shelf_b, 1)
        self.assertEqual(len(picking.stl_line_ids), 2)
        self.assertEqual(picking.stl_expected_after(self.product, self.shelf_a), 6)

        # Confirm every check, then validate
        while picking.stl_next_check():
            picking.stl_confirm_check(picking.stl_next_check())
        picking.stl_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self._qty(self.product, self.shelf_a), 6)
        self.assertEqual(self._qty(self.product, self.van), 4)
        self.assertEqual(self._qty(self.product_bc, self.shelf_b), 3)
        self.assertEqual(self._qty(self.product_bc, self.van), 2)
        self.assertIn("Stock checked", self._last_note(self.product_bc).body)

    def test_transfer_add_down_to_zero(self):
        """
        Summary: A transfer line brought down to zero is deleted
        """
        picking = self.env["stock.picking"].stl_transfer_create(
            self.shelf_a, self.stock
        )
        picking.stl_transfer_add(self.product, self.shelf_a, self.van, 2)
        self.assertFalse(
            picking.stl_transfer_add(self.product, self.shelf_a, self.van, -2)
        )
        self.assertFalse(picking.stl_line_ids)

    def test_check_covers_earlier_lines(self):
        """
        Summary: A later check of the same product and location replaces the earlier
                 result
        """
        picking = self.env["stock.picking"].stl_transfer_create(
            self.shelf_a, self.stock
        )
        first = picking.stl_transfer_add(self.product, self.shelf_a, self.van, 1)
        picking.stl_confirm_check(picking.stl_next_check())
        self.assertEqual(first.check_state, "ok")

        # Same product and source, another destination, counted with a difference
        second = picking.stl_transfer_add(self.product, self.shelf_a, self.shelf_b, 1)
        picking.stl_confirm_check(picking.stl_next_check(), counted=5)
        self.assertEqual((first | second).mapped("check_state"), ["diff", "diff"])
        self.assertEqual(first.counted_qty, 5)

    def test_direct_transfer_back_to_shelf(self):
        """
        Summary: Transfer from the van back to a shelf, with a difference counted in the
                 van
        """
        self.env["stock.quant"].sudo()._update_available_quantity(
            self.product, self.van, 2
        )
        picking = self.env["stock.picking"].stl_transfer_create(self.van, self.stock)
        picking.stl_transfer_add(self.product, self.van, self.shelf_b, 2)
        group = picking.stl_next_check()
        self.assertEqual(group.location_id, self.van)
        self.assertEqual(picking.stl_expected_after(self.product, self.van), 0)
        picking.stl_confirm_check(group, counted=1)

        # 1 counted instead of 0: the count goes to the van's inventory
        picking.stl_validate()
        self.assertEqual(self._qty(self.product, self.shelf_b), 2)
        self.assertEqual(self._qty(self.product, self.van), 0)
        quant = self.env["stock.quant"].search(
            [("product_id", "=", self.product.id), ("location_id", "=", self.van.id)]
        )
        self.assertEqual(quant.inventory_quantity, 1)


@tagged("post_install", "-at_install")
class TestStockTerminalHttp(HttpCase):
    def test_pages(self):
        """
        Summary: Not logged in: redirect to the lightweight login, which loads no Odoo
                 assets; logged in: every menu page opens without Odoo assets
        """
        new_test_user(
            self.env,
            login="stl_web",
            groups="stock.group_stock_user",
            password="stl_web_pwd",
        )

        # Not logged in: the login page, under 15 KB and without Odoo assets
        res = self.url_open("/magazzino", allow_redirects=False)
        self.assertIn("/magazzino/login", res.headers.get("Location", ""))
        res = self.url_open("/magazzino/login")
        self.assertEqual(res.status_code, 200)
        self.assertLess(len(res.content), 15000)
        self.assertNotIn("/web/assets/", res.text)

        # Logged in: the menu pages
        self.authenticate("stl_web", "stl_web_pwd")
        for url in (
            "/magazzino",
            "/magazzino/inventario",
            "/magazzino/documenti/consegne",
            "/magazzino/documenti/ricevimenti",
            "/magazzino/trasferimento",
        ):
            res = self.url_open(url)
            self.assertEqual(res.status_code, 200, url)
            self.assertNotIn("/web/assets/", res.text, url)


@tagged("post_install", "-at_install")
class TestStockTerminalFlows(HttpCase):
    """Terminal pages with real form submissions (scanner, check, validation)."""

    def setUp(self):
        """
        Summary: Data of each test: a warehouse user logged in, a shelf and a van with
                 barcodes, a product with 10 units on the shelf
        """
        super().setUp()
        new_test_user(
            self.env,
            login="stl_flow",
            groups="stock.group_stock_user",
            password="stl_flow_pwd",
        )
        self.warehouse = self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], limit=1
        )
        self.stock = self.warehouse.lot_stock_id
        Location = self.env["stock.location"]
        self.shelf = Location.create(
            {"name": "STLF Shelf", "location_id": self.stock.id, "barcode": "STLF-SCAF"}
        )
        self.van = Location.create(
            {"name": "STLF Van", "location_id": self.stock.id, "barcode": "STLF-FURG"}
        )
        self.product = self.env["product.product"].create(
            {"name": "STLF Filter", "default_code": "STLF-FILTRO", "is_storable": True}
        )
        self.env["stock.quant"]._update_available_quantity(self.product, self.shelf, 10)
        self.authenticate("stl_flow", "stl_flow_pwd")

    def _get(self, url):
        """
        Summary: Open a page and check it answers 200
        Parameters: url - page URL
        Return: String, the HTML of the page
        """
        res = self.url_open(url)
        self.assertEqual(res.status_code, 200, url)
        return res.text

    def _post(self, url, data, csrf_from="/magazzino/inventario"):
        """
        Summary: Send a form like the terminal does, with a CSRF token read from a page,
                 and check the answer is a redirect
        Parameters: url       - form action
                    data      - form fields
                    csrf_from - page to read the CSRF token from
        Return: String, the URL of the redirect
        """
        token = re.search(
            r'name="csrf_token" value="([^"]+)"', self._get(csrf_from)
        ).group(1)

        # Send the form without following the redirect
        res = self.url_open(
            url, data=dict(data, csrf_token=token), allow_redirects=False
        )
        self.assertIn(res.status_code, (302, 303), url)
        return res.headers["Location"]

    def _flashes(self, url, kind):
        """
        Summary: Messages of a kind shown on a page
        Parameters: url  - page URL
                    kind - "ok", "warn" or "err"
        Return: List of the message texts
        """
        return re.findall(rf'class="flash {kind}">([^<]*)<', self._get(url))

    def _quant(self, location):
        """
        Summary: Quants of the test product in a location
        Parameters: location - stock.location record
        Return: stock.quant recordset
        """
        return self.env["stock.quant"].search(
            [("product_id", "=", self.product.id), ("location_id", "=", location.id)]
        )

    def test_inventory_flow(self):
        """
        Summary: Inventory from the pages: open the location, count by code and from the
                 list, unknown code, invalid quantity, fix and clear a count
        """
        loc_url = self._post("/magazzino/inventario/leggi", {"code": "STLF-SCAF"})
        self.assertTrue(loc_url.endswith(f"/magazzino/inventario?loc={self.shelf.id}"))

        # Count by code (any case) and from the list (decimal comma)
        back = self._post(
            "/magazzino/inventario/leggi",
            {"loc": self.shelf.id, "code": "stlf-filtro", "qty": "2"},
        )
        self.assertEqual(back, loc_url)
        self.assertEqual(self._quant(self.shelf).inventory_quantity, 2)
        self.assertTrue(self._flashes(back, "ok"))
        self._post(
            "/magazzino/inventario/leggi",
            {"loc": self.shelf.id, "pid": self.product.id, "qty": "1,5"},
        )
        self.assertEqual(self._quant(self.shelf).inventory_quantity, 3.5)

        # Unknown code and invalid quantity
        self._post(
            "/magazzino/inventario/leggi", {"loc": self.shelf.id, "code": "STLF-NULLA"}
        )
        self.assertIn("STLF-NULLA", self._flashes(back, "err")[0])
        self._post(
            "/magazzino/inventario/leggi",
            {"loc": self.shelf.id, "code": "STLF-FILTRO", "qty": "x"},
        )
        self.assertTrue(self._flashes(back, "err"), "Invalid quantity")

        # Fix, then clear the count
        self._post(
            "/magazzino/inventario/imposta",
            {"quant_id": self._quant(self.shelf).id, "qty": "5"},
        )
        self.assertEqual(self._quant(self.shelf).inventory_quantity, 5)
        self._post(
            "/magazzino/inventario/imposta",
            {"quant_id": self._quant(self.shelf).id, "qty": ""},
        )
        self.assertFalse(self._quant(self.shelf).inventory_quantity_set)

    def test_inventory_fix_with_a_bad_row_id(self):
        """
        Summary: "Fix" with a row id that is missing or not a number answers 404,
                 not a server error
        """
        token = re.search(
            r'name="csrf_token" value="([^"]+)"', self._get("/magazzino/inventario")
        ).group(1)
        for quant_id in ("abc", ""):
            res = self.url_open(
                "/magazzino/inventario/imposta",
                data={"quant_id": quant_id, "qty": "1", "csrf_token": token},
                allow_redirects=False,
            )
            self.assertEqual(res.status_code, 404, quant_id)

    def test_inventory_invalid_numbers(self):
        """
        Summary: "nan" and "inf" are refused as quantities
        """
        back = self._post("/magazzino/inventario/leggi", {"code": "STLF-SCAF"})
        for qty in ("nan", "inf"):
            self._post(
                "/magazzino/inventario/leggi",
                {"loc": self.shelf.id, "code": "STLF-FILTRO", "qty": qty},
            )
            self.assertTrue(self._flashes(back, "err"), qty)
        self.assertFalse(self._quant(self.shelf).inventory_quantity_set)

    def test_inventory_fix_row_with_owner(self):
        """
        Summary: 'Fix' writes on the row shown, even when it has an owner
        """
        owner = self.env["res.partner"].create({"name": "STLF Owner"})
        self.env["stock.quant"]._update_available_quantity(
            self.product, self.shelf, 4, owner_id=owner
        )
        quants = self._quant(self.shelf)
        owned = quants.filtered("owner_id")

        # Fix the owner's row: the row without owner stays as it is
        self._post("/magazzino/inventario/imposta", {"quant_id": owned.id, "qty": "6"})
        self.assertEqual(owned.inventory_quantity, 6)
        self.assertTrue(owned.inventory_quantity_set)
        self.assertFalse((quants - owned).inventory_quantity_set)
        self.assertEqual(self._quant(self.shelf), quants, "No new row")

    def test_transfer_start_bad_input(self):
        """
        Summary: Empty scan on the new transfer page and ids that are not numbers give
                 no server error
        """
        self.assertEqual(
            self._post("/magazzino/trasferimento/scegli", {"code": ""}),
            "/magazzino/trasferimento",
        )
        self._get("/magazzino/trasferimento?da=False")
        self._get("/magazzino/inventario?loc=abc")

    def test_transfer_choose_product_url(self):
        """
        Summary: A code with "&" and "#" reaches the product list encoded
        """
        self.env["product.product"].create({"name": "STLF A&B #1", "is_storable": True})
        self._post(
            "/magazzino/trasferimento/scegli", {"da": self.stock.id, "a": self.van.id}
        )
        picking = self.env["stock.picking"].search([("stl_direct", "=", True)])

        # Code with "&" and "#": encoded in the URL, product shown in the list
        url = self._post(
            f"/magazzino/doc/{picking.id}/leggi", {"code": "A&B #1", "qty": "2"}
        )
        self.assertIn("code=A%26B+%231", url)
        self.assertIn("STLF A&amp;B #1", self._get(url))

    def test_delivery_flow(self):
        """
        Summary: Delivery from the pages: search, reads, unknown code, stock check,
                 missing units dialog, validation with backorder
        """
        customers = self.env.ref("stock.stock_location_customers")
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.warehouse.out_type_id.id,
                "location_id": self.stock.id,
                "location_dest_id": customers.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "STLF",
                            "product_id": self.product.id,
                            "product_uom_qty": 3,
                            "product_uom": self.product.uom_id.id,
                            "location_id": self.stock.id,
                            "location_dest_id": customers.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()

        # Search the document and read 2 of the 3 units
        self.assertEqual(
            self._post("/magazzino/documenti/consegne/cerca", {"code": picking.name}),
            f"/magazzino/doc/{picking.id}",
        )
        doc = f"/magazzino/doc/{picking.id}"
        self._post(doc + "/leggi", {"code": "STLF-FILTRO", "qty": "2"})
        self._post(doc + "/leggi", {"code": "STLF-NULLA"})
        self.assertIn("STLF-NULLA", self._flashes(doc, "err")[0])

        # Validate: first the check (a count or a confirmation is needed)
        self.assertTrue(self._post(doc + "/valida", {}).endswith("?fase=verifica"))
        page = self._get(doc + "?fase=verifica")
        line_ids = re.search(r'name="line_ids" value="([^"]+)"', page).group(1)
        self.assertTrue(
            self._post(doc + "/verifica", {"line_ids": line_ids}).endswith(
                "?fase=verifica"
            ),
            "Without a count it stays on the check",
        )

        # Then the missing units dialog: keep the rest open
        missing = self._post(doc + "/verifica", {"line_ids": line_ids, "confirm": "1"})
        self.assertTrue(missing.endswith("?fase=mancanti"))
        self.assertEqual(
            self._post(doc + "/valida", {"backorder": "1"}),
            "/magazzino/documenti/consegne",
        )
        self.assertEqual(picking.state, "done")
        self.assertTrue(
            self.env["stock.picking"].search([("backorder_id", "=", picking.id)])
        )

    def test_delivery_reservation_redone(self):
        """
        Summary: Reservation redone from a computer after the reads: validation blocked,
                 reads cleared, document still open
        """
        customers = self.env.ref("stock.stock_location_customers")
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.warehouse.out_type_id.id,
                "location_id": self.stock.id,
                "location_dest_id": customers.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "STLF",
                            "product_id": self.product.id,
                            "product_uom_qty": 3,
                            "product_uom": self.product.uom_id.id,
                            "location_id": self.stock.id,
                            "location_dest_id": customers.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()

        # Read 2 units, then the office redoes the reservation
        doc = f"/magazzino/doc/{picking.id}"
        self._post(doc + "/leggi", {"code": "STLF-FILTRO", "qty": "2"})
        picking.do_unreserve()
        picking.action_assign()

        # Validate: refused, reads cleared
        self.assertEqual(self._post(doc + "/valida", {}), doc)
        self.assertIn("read the units again", self._flashes(doc, "err")[0])
        self.assertFalse(picking.stl_line_ids)
        self.assertEqual(picking.state, "assigned")

    def test_transfer_flow(self):
        """
        Summary: Transfer from the pages: choose the van, change the source shelf, read,
                 fix the line, stock check, validation
        """
        doc_url = self._post(
            "/magazzino/trasferimento/scegli",
            {"da": self.stock.id, "code": "STLF-FURG"},
        )
        picking = self.env["stock.picking"].search(
            [("stl_direct", "=", True), ("location_dest_id", "=", self.van.id)]
        )
        self.assertEqual(doc_url, f"/magazzino/doc/{picking.id}")

        # Take from the shelf, read 4 units, fix them to 3
        doc = f"/magazzino/doc/{picking.id}"
        self._post(doc + "/leggi", {"code": "STLF-SCAF"})
        self.assertIn("STLF Shelf", self._flashes(doc, "ok")[0])
        self._post(doc + "/leggi", {"code": "STLF-FILTRO", "qty": "4"})
        line = picking.stl_line_ids
        self.assertEqual(
            (line.location_id, line.location_dest_id, line.qty),
            (self.shelf, self.van, 4),
        )
        self._post(doc + "/riga", {"line_id": line.id, "qty": "3"})
        self.assertEqual(line.qty, 3)

        # Validate: the check counts 7 left on the shelf (10 - 3), as expected
        self.assertTrue(self._post(doc + "/valida", {}).endswith("?fase=verifica"))
        line_ids = re.search(
            r'name="line_ids" value="([^"]+)"', self._get(doc + "?fase=verifica")
        ).group(1)
        self.assertEqual(
            self._post(doc + "/verifica", {"line_ids": line_ids, "counted": "7"}),
            "/magazzino/trasferimento",
        )
        self.assertEqual(picking.state, "done")
        self.assertEqual(sum(self._quant(self.van).mapped("quantity")), 3)
        self.assertTrue(self._flashes("/magazzino/trasferimento", "ok"))

    def test_transfer_cancel(self):
        """
        Summary: A transfer not validated can be cancelled, and is deleted
        """
        self._post(
            "/magazzino/trasferimento/scegli", {"da": self.stock.id, "a": self.van.id}
        )
        picking = self.env["stock.picking"].search([("stl_direct", "=", True)])
        self.assertEqual(
            self._post(f"/magazzino/doc/{picking.id}/annulla", {}),
            "/magazzino/trasferimento",
        )
        self.assertFalse(picking.exists())
