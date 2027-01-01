from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRepairVanStock(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Dati comuni: in WH/Stock uno scaffale e una cartella dei mezzi con due
                 furgoni (il primo con una cassetta); ricambio con 2 pezzi nella
                 cassetta del furgone A, 5 nel furgone B e 3 sullo scaffale; tecnico col
                 furgone A
        """
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.picking_type = cls.warehouse.repair_type_id
        cls.stock = cls.picking_type.default_location_src_id

        # Ubicazioni: scaffale e due furgoni dentro WH/Stock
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
        cls.van1_box = Location.create({"name": "Cassetta", "location_id": cls.van1.id})
        cls.van2 = Location.create(
            {"name": "Furgone B", "location_id": cls.vans.id, "is_van": True}
        )

        # Prodotti e giacenze del ricambio
        cls.machine = cls.env["product.product"].create({"name": "Macchina test"})
        cls.part = cls.env["product.product"].create(
            {"name": "Ricambio test", "is_storable": True}
        )
        Quant = cls.env["stock.quant"]
        Quant._update_available_quantity(cls.part, cls.van1_box, 2)
        Quant._update_available_quantity(cls.part, cls.van2, 5)
        Quant._update_available_quantity(cls.part, cls.shelf, 3)

        # Tecnico con il furgone A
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
        """
        Summary: Crea una riparazione della macchina con una riga di ricambio, origine
                 componenti WH/Stock
        Parameters: qty  - pezzi di ricambio
                    vals - altri valori della riparazione
        Return: La repair.order
        """
        vals = {
            "product_id": self.machine.id,
            "partner_id": self.partner.id,
            "picking_type_id": self.picking_type.id,
            "move_ids": [
                (
                    0,
                    0,
                    {
                        "product_id": self.part.id,
                        "product_uom_qty": qty,
                        "repair_line_type": "add",
                    },
                )
            ],
            **vals,
        }
        repair = self.env["repair.order"].create(vals)
        repair.location_id = self.stock
        return repair

    def _by_location(self, move_lines):
        """
        Summary: Quantità riservate per ubicazione
        Parameters: move_lines - stock.move.line da sommare
        Return: Dict {stock.location: quantità}
        """
        res = {}
        for ml in move_lines:
            res[ml.location_id] = res.get(ml.location_id, 0) + ml.quantity
        return res

    def _reserved(self, repair):
        """
        Summary: Quantità riservate per ubicazione dai ricambi di una riparazione
        Parameters: repair - repair.order
        Return: Dict {stock.location: quantità}
        """
        return self._by_location(repair.move_ids.move_line_ids)

    def test_default_from_technician(self):
        """
        Summary: Il furgone viene dal tecnico e si svuota togliendo il tecnico
        """
        repair = self._repair(1, user_id=self.tech.id)
        self.assertEqual(repair.van_location_id, self.van1)
        repair.user_id = False
        self.assertFalse(repair.van_location_id)

    def test_van_first_then_warehouse(self):
        """
        Summary: Prima i 2 pezzi del furgone (anche nella cassetta), poi 2 dallo
                 scaffale
        """
        repair = self._repair(4, user_id=self.tech.id)
        repair._action_repair_confirm()
        self.assertEqual(self._reserved(repair), {self.van1_box: 2, self.shelf: 2})
        self.assertEqual(repair.move_ids.state, "assigned")

    def test_other_vans_never_used(self):
        """
        Summary: Il furgone B non viene mai usato, anche se mancano pezzi
        """
        repair = self._repair(9, user_id=self.tech.id)
        repair._action_repair_confirm()
        reserved = self._reserved(repair)
        self.assertNotIn(self.van2, reserved)
        self.assertEqual(reserved, {self.van1_box: 2, self.shelf: 3})
        self.assertEqual(repair.move_ids.state, "partially_available")

    def test_no_van_only_warehouse(self):
        """
        Summary: Senza furgone si usa solo il magazzino, nessun furgone
        """
        repair = self._repair(4, user_id=False)
        repair._action_repair_confirm()
        self.assertEqual(self._reserved(repair), {self.shelf: 3})

    def test_change_van_after_confirm(self):
        """
        Summary: Cambiando furgone dopo la conferma la riserva viene rifatta
        """
        repair = self._repair(4, user_id=self.tech.id)
        repair._action_repair_confirm()
        repair.van_location_id = self.van2
        self.assertEqual(self._reserved(repair), {self.van2: 4})

    def test_change_technician_after_confirm(self):
        """
        Summary: Cambiando tecnico dopo la conferma il furgone segue il tecnico e la
                 riserva viene rifatta
        """
        tech2 = self.tech.copy(
            {"login": "tecnico_van_test_2", "repair_van_location_id": self.van2.id}
        )
        repair = self._repair(4, user_id=self.tech.id)
        repair._action_repair_confirm()
        repair.user_id = tech2
        self.assertEqual(repair.van_location_id, self.van2)
        self.assertEqual(self._reserved(repair), {self.van2: 4})

    def test_change_source_keeps_chosen_van(self):
        """
        Summary: Riscrivendo l'origine componenti resta il furgone scelto a mano
        """
        repair = self._repair(4, user_id=self.tech.id)
        repair._action_repair_confirm()
        repair.van_location_id = self.van2
        repair.location_id = self.stock
        self.assertEqual(repair.van_location_id, self.van2)
        self.assertEqual(self._reserved(repair), {self.van2: 4})

    def test_technician_van_outside_source_ignored(self):
        """
        Summary: Il furgone del tecnico fuori dall'origine componenti non viene proposto
        """
        outside = self.env["stock.location"].create(
            {
                "name": "Furgone fuori",
                "usage": "internal",
                "is_van": True,
                "location_id": self.warehouse.view_location_id.id,
            }
        )
        self.tech.repair_van_location_id = outside
        repair = self._repair(1, user_id=self.tech.id)
        self.assertFalse(repair.van_location_id)

    def test_done_moves_stock_from_van(self):
        """
        Summary: A riparazione chiusa le giacenze scendono nel furgone e sullo scaffale
        """
        repair = self._repair(4, user_id=self.tech.id)
        repair._action_repair_confirm()
        repair.action_repair_start()
        repair.action_repair_end()
        self.assertEqual(repair.state, "done")
        Quant = self.env["stock.quant"]
        self.assertEqual(
            Quant._get_available_quantity(self.part, self.van1, strict=False), 0
        )
        self.assertEqual(Quant._get_available_quantity(self.part, self.van2), 5)
        self.assertEqual(Quant._get_available_quantity(self.part, self.shelf), 1)

    def test_van_must_be_inside_source(self):
        """
        Summary: Un furgone fuori dall'origine componenti, o un'ubicazione che non è un
                 furgone, sono rifiutati
        """
        repair = self._repair(1, user_id=False)
        outside = self.env["stock.location"].create(
            {
                "name": "Furgone fuori",
                "usage": "internal",
                "is_van": True,
                "location_id": self.warehouse.view_location_id.id,
            }
        )
        with self.assertRaises(ValidationError):
            repair.van_location_id = outside
        with self.assertRaises(ValidationError):
            repair.van_location_id = self.shelf

    def test_form_shows_van(self):
        """
        Summary: Nel form il furgone compare scegliendo il tecnico
        """
        admin = self.env.ref("base.user_admin")
        admin.groups_id += self.env.ref("stock.group_stock_multi_locations")
        with Form(self.env["repair.order"].with_user(admin)) as f:
            f.product_id = self.machine
            f.partner_id = self.partner
            f.user_id = self.tech
            self.assertEqual(f.van_location_id, self.van1)

    def _internal_move(self, qty):
        """
        Summary: Crea, conferma e riserva un trasferimento interno del ricambio da
                 WH/Stock
        Parameters: qty - pezzi da trasferire
        Return: Tupla (stock.move, dict {stock.location: quantità riservata})
        """
        dest = self.env["stock.location"].create(
            {"name": "Destinazione test", "location_id": self.stock.id}
        )
        move = self.env["stock.move"].create(
            {
                "name": "Trasferimento test",
                "product_id": self.part.id,
                "product_uom_qty": qty,
                "product_uom": self.part.uom_id.id,
                "location_id": self.stock.id,
                "location_dest_id": dest.id,
            }
        )
        move._action_confirm()
        move._action_assign()
        return move, self._by_location(move.move_line_ids)

    def test_transfer_warehouse_first(self):
        """
        Summary: I trasferimenti prendono prima dal magazzino
        """
        move, reserved = self._internal_move(2)
        self.assertEqual(reserved, {self.shelf: 2})
        self.assertEqual(move.state, "assigned")

    def test_transfer_then_vans(self):
        """
        Summary: Finito il magazzino, i trasferimenti prendono dai furgoni
        """
        move, reserved = self._internal_move(6)
        self.assertEqual(reserved.get(self.shelf), 3)
        self.assertEqual(sum(reserved.values()), 6)
        self.assertTrue(
            all(loc in (self.shelf, self.van1_box, self.van2) for loc in reserved)
        )
        self.assertEqual(move.state, "assigned")
