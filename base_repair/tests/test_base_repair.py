from odoo.tests import TransactionCase


class TestBaseRepair(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "BR Customer"})
        cls.machine = cls.env["product.product"].create(
            {"name": "BR Machine", "is_storable": True})
        cls.service = cls.env["product.product"].create(
            {"name": "BR Labour", "type": "service", "lst_price": 50})
        cls.customers = cls.env.ref("stock.stock_location_customers")
        cls.site = cls.env["stock.location"].create(
            {"name": "BR Site", "usage": "customer", "location_id": cls.customers.id})

    def _repair(self, **vals):
        return self.env["repair.order"].create(dict({"partner_id": self.partner.id}, **vals))

    def _finish(self, repair):
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_end()
        self.assertEqual(repair.state, "done")

    def test_customer_location_proposed(self):
        repair = self._repair()
        default_src = repair.product_location_src_id
        self.env["stock.quant"]._update_available_quantity(self.machine, self.site, 1)
        repair = self._repair(product_id=self.machine.id)
        self.assertEqual(repair.product_location_src_id, self.site)
        self.assertEqual(repair.product_location_dest_id, self.site)
        other = self.env["stock.location"].create(
            {"name": "BR Site 2", "usage": "customer", "location_id": self.customers.id})
        self.env["stock.quant"]._update_available_quantity(self.machine, other, 1)
        repair = self._repair(product_id=self.machine.id)
        self.assertEqual(repair.product_location_src_id, default_src,
                         "Two customer locations: the default one")

    def test_name_editable_and_defaults(self):
        repair = self._repair()
        self.assertTrue(repair.date_repair)
        repair.name = "RMA/2026/00001/HT00001"
        self.assertEqual(repair.name, "RMA/2026/00001/HT00001")
        self.assertGreaterEqual(repair.copy().date_repair, repair.date_repair, "A copy gets a new date")

    def test_services_delivered_when_done(self):
        repair = self._repair(repair_service_ids=[(0, 0, {
            "product_id": self.service.id, "product_uom_qty": 2})])
        repair.action_create_sale_order()
        line = repair.repair_service_ids.sale_line_id
        self.assertEqual(line.order_id, repair.sale_order_id)
        self.assertEqual(line.qty_delivered, 0)
        line.product_uom_qty = 3
        self._finish(repair)
        self.assertEqual(line.qty_delivered, 3, "The order quantity counts")

    def test_quote_after_done(self):
        repair = self._repair(repair_service_ids=[(0, 0, {
            "product_id": self.service.id, "product_uom_qty": 2})])
        self._finish(repair)
        repair.action_create_sale_order()
        self.assertEqual(repair.repair_service_ids.sale_line_id.qty_delivered, 2)

    def test_report_without_internal_notes(self):
        repair = self._repair(internal_notes="<p>BR secret note</p>")
        html = self.env["ir.actions.report"]._render_qweb_html(
            "repair.action_report_repair_order", repair.ids)[0].decode()
        self.assertNotIn("BR secret note", html)
