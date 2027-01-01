from odoo.tests import TransactionCase


class TestBaseRepair(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Shared data: a customer, a storable machine, a service product and
                 a customer site under Partners/Customers
        """
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "BR Customer"})
        cls.machine = cls.env["product.product"].create(
            {"name": "BR Machine", "is_storable": True}
        )
        cls.service = cls.env["product.product"].create(
            {"name": "BR Labour", "type": "service", "lst_price": 50}
        )
        cls.customers = cls.env.ref("stock.stock_location_customers")
        cls.site = cls.env["stock.location"].create(
            {"name": "BR Site", "usage": "customer", "location_id": cls.customers.id}
        )

    def _repair(self, **vals):
        """
        Summary: Create a repair for the test customer
        Parameters: vals - other values of the repair
        Return: The repair.order
        """
        return self.env["repair.order"].create(
            dict({"partner_id": self.partner.id}, **vals)
        )

    def _finish(self, repair):
        """
        Summary: Confirm, start and end a repair, and check it is done
        Parameters: repair - repair.order to finish
        """
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_end()
        self.assertEqual(repair.state, "done")

    def test_customer_location_proposed(self):
        """
        Summary: A single customer site of the machine is proposed as source and
                 destination; with two sites the operation type default stays
        """
        repair = self._repair()
        default_src = repair.product_location_src_id

        # One customer site: proposed
        self.env["stock.quant"]._update_available_quantity(self.machine, self.site, 1)
        repair = self._repair(product_id=self.machine.id)
        self.assertEqual(repair.product_location_src_id, self.site)
        self.assertEqual(repair.product_location_dest_id, self.site)

        # Two customer sites: the default stays
        other = self.env["stock.location"].create(
            {"name": "BR Site 2", "usage": "customer", "location_id": self.customers.id}
        )
        self.env["stock.quant"]._update_available_quantity(self.machine, other, 1)
        repair = self._repair(product_id=self.machine.id)
        self.assertEqual(
            repair.product_location_src_id,
            default_src,
            "Two customer locations: the default one",
        )

    def test_generic_customer_location_ignored(self):
        """
        Summary: The generic Partners/Customers location is never proposed; a
                 customer's own site is
        """
        self.env["stock.quant"]._update_available_quantity(
            self.machine, self.customers, 3
        )
        repair = self._repair(product_id=self.machine.id)
        self.assertNotEqual(repair.product_location_src_id, self.customers)
        self.env["stock.quant"]._update_available_quantity(self.machine, self.site, 1)
        repair = self._repair(product_id=self.machine.id)
        self.assertEqual(
            repair.product_location_src_id,
            self.site,
            "The customer's own location wins over the generic one",
        )

    def test_serial_location(self):
        """
        Summary: With a serial the site of that machine is proposed; changing the
                 serial in the form goes back to the default when it has no site
        """
        self.machine.tracking = "serial"
        Lot = self.env["stock.lot"]
        s1 = Lot.create({"name": "BR-S1", "product_id": self.machine.id})
        s2 = Lot.create({"name": "BR-S2", "product_id": self.machine.id})
        other = self.env["stock.location"].create(
            {"name": "BR Site 2", "usage": "customer", "location_id": self.customers.id}
        )
        Quant = self.env["stock.quant"]
        Quant._update_available_quantity(self.machine, self.site, 1, lot_id=s1)
        Quant._update_available_quantity(self.machine, other, 1, lot_id=s2)
        repair = self._repair(product_id=self.machine.id, lot_id=s2.id)
        self.assertEqual(repair.product_location_src_id, other)

        # Serial changed in the form to one in the warehouse: back to the default
        default_src = self._repair().product_location_src_id
        s3 = Lot.create({"name": "BR-S3", "product_id": self.machine.id})
        repair.lot_id = s3
        repair._onchange_lot_id_customer_location()
        self.assertEqual(repair.product_location_src_id, default_src)

    def test_name_editable_and_defaults(self):
        """
        Summary: Repair date set by default, also on copies; the name can be edited
        """
        repair = self._repair()
        self.assertTrue(repair.date_repair)
        repair.name = "RMA/2026/00001/HT00001"
        self.assertEqual(repair.name, "RMA/2026/00001/HT00001")
        self.assertGreaterEqual(
            repair.copy().date_repair, repair.date_repair, "A copy gets a new date"
        )

    def test_services_delivered_when_done(self):
        """
        Summary: Services are linked to their order line and delivered, with the
                 order quantity, when the repair is done
        """
        repair = self._repair(
            repair_service_ids=[
                (0, 0, {"product_id": self.service.id, "product_uom_qty": 2})
            ]
        )
        repair.action_create_sale_order()
        line = repair.repair_service_ids.sale_line_id
        self.assertEqual(line.order_id, repair.sale_order_id)
        self.assertEqual(line.qty_delivered, 0)

        # The order quantity, changed on the quotation, is the delivered one
        line.product_uom_qty = 3
        self._finish(repair)
        self.assertEqual(line.qty_delivered, 3, "The order quantity counts")

    def test_quote_after_done(self):
        """
        Summary: A quotation created after the end of the repair has the services
                 already delivered
        """
        repair = self._repair(
            repair_service_ids=[
                (0, 0, {"product_id": self.service.id, "product_uom_qty": 2})
            ]
        )
        self._finish(repair)
        repair.action_create_sale_order()
        self.assertEqual(repair.repair_service_ids.sale_line_id.qty_delivered, 2)

    def test_report_without_internal_notes(self):
        """
        Summary: The repair report does not print the internal notes
        """
        repair = self._repair(internal_notes="<p>BR secret note</p>")
        html = (
            self.env["ir.actions.report"]
            ._render_qweb_html("repair.action_report_repair_order", repair.ids)[0]
            .decode()
        )
        self.assertNotIn("BR secret note", html)
