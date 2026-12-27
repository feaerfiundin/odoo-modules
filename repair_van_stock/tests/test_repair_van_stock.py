from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRepairVanStock(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.picking_type = cls.warehouse.repair_type_id
        cls.stock = cls.picking_type.default_location_src_id
        Location = cls.env["stock.location"]
        cls.shelf = Location.create(
            {"name": "Scaffale test", "location_id": cls.stock.id, "usage": "internal"}
        )
        cls.vans = Location.create(
            {"name": "Mezzi test", "location_id": cls.stock.id, "usage": "internal"}
        )
        cls.van1 = Location.create(
            {"name": "Furgone A", "location_id": cls.vans.id, "is_van": True}
        )
        cls.van1_box = Location.create(
            {"name": "Cassetta", "location_id": cls.van1.id}
        )
        cls.van2 = Location.create(
            {"name": "Furgone B", "location_id": cls.vans.id, "is_van": True}
        )
        cls.machine = cls.env["product.product"].create({"name": "Macchina test"})
        cls.part = cls.env["product.product"].create(
            {"name": "Ricambio test", "is_storable": True}
        )
        Quant = cls.env["stock.quant"]
        Quant._update_available_quantity(cls.part, cls.van1_box, 2)
        Quant._update_available_quantity(cls.part, cls.van2, 5)
        Quant._update_available_quantity(cls.part, cls.shelf, 3)
        cls.tech = cls.env["res.users"].create(
            {
                "name": "Tecnico test",
                "login": "tecnico_van_test",
                "repair_van_location_id": cls.van1.id,
                "groups_id": [(6, 0, [cls.env.ref("stock.group_stock_user").id])],
            }
        )
        cls.partner = cls.env["res.partner"].create({"name": "Cliente test"})

    def _repair(self, qty, **vals):
        vals = {
            "product_id": self.machine.id,
            "partner_id": self.partner.id,
            "picking_type_id": self.picking_type.id,
            "move_ids": [
                (0, 0, {
                    "product_id": self.part.id,
                    "product_uom_qty": qty,
                    "repair_line_type": "add",
                })
            ],
            **vals,
        }
        repair = self.env["repair.order"].create(vals)
        repair.location_id = self.stock
        return repair

    def _reserved(self, repair):
        res = {}
        for ml in repair.move_ids.move_line_ids:
            res[ml.location_id] = res.get(ml.location_id, 0) + ml.quantity
        return res

    def test_default_from_technician(self):
        repair = self._repair(1, user_id=self.tech.id)
        self.assertEqual(repair.van_location_id, self.van1)
        repair.user_id = False
        self.assertFalse(repair.van_location_id)

    def test_van_first_then_warehouse(self):
        repair = self._repair(4, user_id=self.tech.id)
        repair._action_repair_confirm()
        self.assertEqual(
            self._reserved(repair), {self.van1_box: 2, self.shelf: 2}
        )
        self.assertEqual(repair.move_ids.state, "assigned")

    def test_other_vans_never_used(self):
        repair = self._repair(9, user_id=self.tech.id)
        repair._action_repair_confirm()
        reserved = self._reserved(repair)
        self.assertNotIn(self.van2, reserved)
        self.assertEqual(reserved, {self.van1_box: 2, self.shelf: 3})
        self.assertEqual(repair.move_ids.state, "partially_available")

    def test_no_van_only_warehouse(self):
        repair = self._repair(4, user_id=False)
        repair._action_repair_confirm()
        self.assertEqual(self._reserved(repair), {self.shelf: 3})

    def test_change_van_after_confirm(self):
        repair = self._repair(4, user_id=self.tech.id)
        repair._action_repair_confirm()
        repair.van_location_id = self.van2
        self.assertEqual(self._reserved(repair), {self.van2: 4})

    def test_done_moves_stock_from_van(self):
        repair = self._repair(4, user_id=self.tech.id)
        repair._action_repair_confirm()
        repair.action_repair_start()
        repair.action_repair_end()
        self.assertEqual(repair.state, "done")
        Quant = self.env["stock.quant"]
        self.assertEqual(Quant._get_available_quantity(self.part, self.van1, strict=False), 0)
        self.assertEqual(Quant._get_available_quantity(self.part, self.van2), 5)
        self.assertEqual(Quant._get_available_quantity(self.part, self.shelf), 1)

    def test_van_must_be_inside_source(self):
        repair = self._repair(1, user_id=False)
        outside = self.env["stock.location"].create(
            {"name": "Furgone fuori", "usage": "internal", "is_van": True,
             "location_id": self.warehouse.view_location_id.id}
        )
        with self.assertRaises(ValidationError):
            repair.van_location_id = outside
        with self.assertRaises(ValidationError):
            repair.van_location_id = self.shelf

    def test_form_shows_van(self):
        admin = self.env.ref("base.user_admin")
        admin.groups_id += self.env.ref("stock.group_stock_multi_locations")
        with Form(self.env["repair.order"].with_user(admin)) as f:
            f.product_id = self.machine
            f.partner_id = self.partner
            f.user_id = self.tech
            self.assertEqual(f.van_location_id, self.van1)
