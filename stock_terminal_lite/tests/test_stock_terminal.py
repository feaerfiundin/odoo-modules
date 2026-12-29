from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged


class StockTerminalCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env, login="stl_magazziniere", name="Magazziniere Test",
            groups="stock.group_stock_user", password="stl_magazziniere")
        cls.env = cls.env(user=cls.user)
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        Location = cls.env["stock.location"].sudo()
        cls.shelf_a = Location.create({"name": "STL Scaffale A", "location_id": cls.stock.id})
        cls.shelf_b = Location.create({"name": "STL Scaffale B", "location_id": cls.stock.id})
        cls.van = Location.create({"name": "STL Furgone", "location_id": cls.stock.id})
        Product = cls.env["product.product"].sudo()
        cls.product = Product.create({
            "name": "STL Filtro", "default_code": "STL-FILTRO", "is_storable": True})
        cls.product_bc = Product.create({
            "name": "STL Cinghia", "default_code": "STL-CINGHIA", "barcode": "8000000000017",
            "is_storable": True})
        Quant = cls.env["stock.quant"].sudo()
        Quant._update_available_quantity(cls.product, cls.shelf_a, 10)
        Quant._update_available_quantity(cls.product_bc, cls.shelf_b, 5)
        cls.Line = cls.env["stock.terminal.line"]
        cls.customer = cls.env["res.partner"].sudo().create({"name": "STL Cliente"})

    def _qty(self, product, location):
        return sum(self.env["stock.quant"].sudo().search([
            ("product_id", "=", product.id), ("location_id", "=", location.id)]).mapped("quantity"))

    def _delivery(self, product, qty):
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.warehouse.out_type_id.id,
            "partner_id": self.customer.id,
            "location_id": self.stock.id,
            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
            "move_ids": [(0, 0, {
                "name": product.name, "product_id": product.id, "product_uom_qty": qty,
                "product_uom": product.uom_id.id, "location_id": self.stock.id,
                "location_dest_id": self.env.ref("stock.stock_location_customers").id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        return picking

    def _last_note(self, product):
        return self.env["mail.message"].sudo().search([
            ("model", "=", "product.template"), ("res_id", "=", product.product_tmpl_id.id),
            ("message_type", "=", "comment")], order="id desc", limit=1)


class TestStockTerminal(StockTerminalCommon):
    def test_find_codes(self):
        self.assertEqual(self.Line._stl_find_product("stl-filtro"), self.product)
        self.assertEqual(self.Line._stl_find_product(" 8000000000017 "), self.product_bc)
        with self.assertRaises(UserError):
            self.Line._stl_find_product("NON-ESISTE")
        self.assertFalse(self.Line._stl_find_product("NON-ESISTE", raise_if_missing=False))
        self.shelf_a.sudo().action_stl_generate_barcodes()
        self.assertEqual(self.shelf_a.barcode, "LOC%05d" % self.shelf_a.id)
        self.assertEqual(self.Line._stl_find_location(self.shelf_a.barcode), self.shelf_a)
        self.assertEqual(self.Line._stl_find_location(self.shelf_b.complete_name), self.shelf_b)

    def test_inventory_count(self):
        self.Line.stl_count(self.product, self.shelf_a, 1)
        quant = self.Line.stl_count(self.product, self.shelf_a, 2)
        self.assertEqual(quant.inventory_quantity, 3)
        self.assertTrue(quant.inventory_quantity_set)
        self.assertEqual(quant.user_id, self.user)
        self.assertEqual(self._qty(self.product, self.shelf_a), 10, "Solo conteggio, non applicato")
        quant = self.Line.stl_count(self.product, self.shelf_a, 9, absolute=True)
        self.assertEqual(quant.inventory_quantity, 9)
        new = self.Line.stl_count(self.product_bc, self.shelf_a, 2)
        self.assertEqual(new.location_id, self.shelf_a)
        self.assertEqual(new.inventory_quantity, 2)
        self.assertIn(new, self.Line.stl_counted_quants(self.shelf_a))

    def test_delivery_with_check_ok(self):
        picking = self._delivery(self.product, 3)
        self.assertEqual(picking.state, "assigned")
        picking.stl_scan_product(self.product, 2)
        picking.stl_scan_product(self.product)
        with self.assertRaises(UserError):
            picking.stl_scan_product(self.product)
        with self.assertRaises(UserError):
            picking.stl_scan_product(self.product_bc)
        with self.assertRaises(UserError):
            picking.stl_validate()
        group = picking.stl_next_check()
        self.assertEqual(group.location_id, self.shelf_a)
        self.assertEqual(picking.stl_expected_after(self.product, self.shelf_a), 7)
        picking.stl_confirm_check(group)
        self.assertFalse(picking.stl_next_check())
        self.assertFalse(picking.stl_missing())
        picking.stl_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self._qty(self.product, self.shelf_a), 7)
        note = self._last_note(self.product)
        self.assertEqual(note.author_id, self.user.partner_id)
        self.assertIn("Giacenza verificata", note.body)
        self.assertIn(picking.name, note.body)

    def test_delivery_with_difference(self):
        picking = self._delivery(self.product, 4)
        picking.stl_scan_product(self.product, 4)
        picking.stl_confirm_check(picking.stl_next_check(), counted=5)
        picking.stl_validate()
        quant = self.env["stock.quant"].search([
            ("product_id", "=", self.product.id), ("location_id", "=", self.shelf_a.id)])
        self.assertEqual(quant.quantity, 6)
        self.assertTrue(quant.inventory_quantity_set)
        self.assertEqual(quant.inventory_quantity, 5)
        self.assertEqual(quant.inventory_diff_quantity, -1)
        self.assertIn("Differenza", self._last_note(self.product).body)

    def test_delivery_backorder(self):
        picking = self._delivery(self.product, 5)
        picking.stl_scan_product(self.product, 3)
        self.assertEqual(picking.stl_missing().product_id, self.product)
        picking.stl_confirm_check(picking.stl_next_check())
        picking.stl_validate(backorder=True)
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.move_ids.quantity, 3)
        backorder = self.env["stock.picking"].search([("backorder_id", "=", picking.id)])
        self.assertEqual(backorder.move_ids.product_uom_qty, 2)

    def test_delivery_no_backorder(self):
        picking = self._delivery(self.product, 5)
        picking.stl_scan_product(self.product, 1)
        picking.stl_confirm_check(picking.stl_next_check())
        picking.stl_validate(backorder=False)
        self.assertEqual(picking.state, "done")
        self.assertFalse(self.env["stock.picking"].search([("backorder_id", "=", picking.id)]))
        self.assertEqual(self._qty(self.product, self.shelf_a), 9)

    def test_set_line_qty(self):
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
        receipt = self.env["stock.picking"].create({
            "picking_type_id": self.warehouse.in_type_id.id,
            "location_id": self.env.ref("stock.stock_location_suppliers").id,
            "location_dest_id": self.stock.id,
            "move_ids": [(0, 0, {
                "name": self.product.name, "product_id": self.product.id, "product_uom_qty": 5,
                "product_uom": self.product.uom_id.id,
                "location_id": self.env.ref("stock.stock_location_suppliers").id,
                "location_dest_id": self.stock.id,
            })],
        })
        receipt.action_confirm()
        receipt.stl_scan_product(self.product, 5)
        warning = receipt.stl_scan_product(self.product, 1)
        self.assertTrue(warning)
        self.assertFalse(receipt.stl_next_check(), "Nessuna verifica su ubicazioni esterne")
        receipt.stl_validate()
        self.assertEqual(receipt.state, "done")
        self.assertEqual(receipt.move_ids.quantity, 6)

    def test_direct_transfer_to_van(self):
        Picking = self.env["stock.picking"]
        with self.assertRaises(UserError):
            Picking.stl_transfer_create(self.van, self.van)
        picking = Picking.stl_transfer_create(self.stock, self.van)
        self.assertTrue(picking.stl_direct)
        picking.stl_transfer_add(self.product, self.shelf_a, self.van, 3)
        picking.stl_transfer_add(self.product, self.shelf_a, self.van, 1)
        picking.stl_transfer_add(self.product_bc, self.shelf_b, self.van, 2)
        with self.assertRaises(UserError):
            picking.stl_transfer_add(self.product, self.shelf_a, self.shelf_b, 1)
        self.assertEqual(len(picking.stl_line_ids), 2)
        self.assertEqual(picking.stl_expected_after(self.product, self.shelf_a), 6)
        while picking.stl_next_check():
            picking.stl_confirm_check(picking.stl_next_check())
        picking.stl_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self._qty(self.product, self.shelf_a), 6)
        self.assertEqual(self._qty(self.product, self.van), 4)
        self.assertEqual(self._qty(self.product_bc, self.shelf_b), 3)
        self.assertEqual(self._qty(self.product_bc, self.van), 2)
        self.assertIn("Giacenza verificata", self._last_note(self.product_bc).body)

    def test_direct_transfer_back_to_shelf(self):
        self.env["stock.quant"].sudo()._update_available_quantity(self.product, self.van, 2)
        picking = self.env["stock.picking"].stl_transfer_create(self.van, self.stock)
        picking.stl_transfer_add(self.product, self.van, self.shelf_b, 2)
        group = picking.stl_next_check()
        self.assertEqual(group.location_id, self.van)
        self.assertEqual(picking.stl_expected_after(self.product, self.van), 0)
        picking.stl_confirm_check(group, counted=1)
        picking.stl_validate()
        self.assertEqual(self._qty(self.product, self.shelf_b), 2)
        self.assertEqual(self._qty(self.product, self.van), 0)
        quant = self.env["stock.quant"].search([
            ("product_id", "=", self.product.id), ("location_id", "=", self.van.id)])
        self.assertEqual(quant.inventory_quantity, 1)


@tagged("post_install", "-at_install")
class TestStockTerminalHttp(HttpCase):
    def test_pages(self):
        new_test_user(self.env, login="stl_web", groups="stock.group_stock_user",
                      password="stl_web_pwd")
        res = self.url_open("/magazzino", allow_redirects=False)
        self.assertIn("/magazzino/login", res.headers.get("Location", ""))
        res = self.url_open("/magazzino/login")
        self.assertEqual(res.status_code, 200)
        self.assertLess(len(res.content), 15000)
        self.assertNotIn("/web/assets/", res.text)
        self.authenticate("stl_web", "stl_web_pwd")
        for url in ("/magazzino", "/magazzino/inventario", "/magazzino/documenti/consegne",
                    "/magazzino/documenti/ricevimenti", "/magazzino/trasferimento"):
            res = self.url_open(url)
            self.assertEqual(res.status_code, 200, url)
            self.assertNotIn("/web/assets/", res.text, url)
