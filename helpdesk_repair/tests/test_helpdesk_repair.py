from markupsafe import Markup

from odoo.tests import TransactionCase

from odoo.addons.helpdesk_repair.hooks import post_init_hook


class TestHelpdeskRepair(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Shared data: a customer with email, a machine (goods) and a ticket for
                 it
        """
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create(
            {"name": "HR Customer", "email": "c@example.com"}
        )
        cls.machine = cls.env["product.product"].create(
            {"name": "HR Machine", "type": "consu"}
        )
        cls.ticket = cls.env["helpdesk.ticket"].create(
            {
                "name": "HR broken machine",
                "description": Markup("<p>It stops</p>"),
                "partner_id": cls.partner.id,
                "product_id": cls.machine.id,
            }
        )

    def _repair_from_ticket(self, ticket):
        """
        Summary: Create a repair as the "Crea riparazione" button does: defaults from
                 the ticket context, then create
        Parameters: ticket - helpdesk.ticket to start from
        Return: The repair.order
        """
        Repair = self.env["repair.order"].with_context(
            **ticket.action_create_repair()["context"]
        )
        vals = Repair.default_get(list(Repair._fields))
        return Repair.create(vals)

    def test_repair_from_ticket(self):
        """
        Summary: A repair from a ticket gets ticket, customer, product, notes and the
                 ticket number in the name, without creating parts
        """
        repair = self._repair_from_ticket(self.ticket)
        self.assertEqual(repair.ticket_id, self.ticket)
        self.assertEqual(repair.partner_id, self.partner)
        self.assertEqual(repair.product_id, self.machine)
        self.assertIn("HR broken machine", repair.internal_notes)
        self.assertTrue(repair.name.endswith("/" + self.ticket.number))
        self.assertEqual(self.ticket.repair_count, 1)
        self.assertFalse(repair.move_ids, "No parts created from the context")

    def test_service_product_not_copied(self):
        """
        Summary: A service product of the ticket is not copied to the repair
        """
        service = self.env["product.product"].create(
            {"name": "HR Service", "type": "service"}
        )
        self.ticket.product_id = service
        repair = self._repair_from_ticket(self.ticket)
        self.assertFalse(repair.product_id)

    def test_ticket_from_repair(self):
        """
        Summary: A ticket from a repair gets the customer, is linked to the repair and
                 puts its number in the name; a copy of the ticket is not linked
        """
        repair = self.env["repair.order"].create(
            {"partner_id": self.partner.id, "product_id": self.machine.id}
        )
        Ticket = self.env["helpdesk.ticket"].with_context(
            **repair.action_create_ticket()["context"]
        )
        vals = Ticket.default_get(list(Ticket._fields))
        self.assertEqual(vals["partner_id"], self.partner.id)
        self.assertEqual(vals["partner_email"], "c@example.com")
        ticket = Ticket.create(
            dict(vals, name="HR from repair", description="<p>x</p>")
        )
        self.assertEqual(repair.ticket_id, ticket)
        self.assertIn(ticket.number, repair.name)
        copy = ticket.copy()
        self.assertEqual(repair.ticket_id, ticket, "A copy is not linked again")
        self.assertNotEqual(copy, ticket)

    def test_copy_repair_not_linked(self):
        """
        Summary: A repair copied from the form opened by the button is not linked again
        """
        repair = self._repair_from_ticket(self.ticket)
        Repair = self.env["repair.order"].with_context(
            **self.ticket.action_create_repair()["context"]
        )
        copy = Repair.browse(repair.id).copy()
        self.assertFalse(copy.ticket_id)

    def test_write_ticket(self):
        """
        Summary: Choosing a ticket clears "Ticket da controllare" and adds the number to
                 the name only once
        """
        repair = self.env["repair.order"].create(
            {
                "partner_id": self.partner.id,
                "ticket_check": "HT00999: ticket non trovato",
            }
        )
        name = repair.name
        repair.ticket_id = self.ticket
        self.assertFalse(repair.ticket_check)
        self.assertEqual(repair.name, f"{name}/{self.ticket.number}")
        repair.ticket_id = self.ticket
        self.assertEqual(
            repair.name.count("HT"), 1, "Name with a ticket not changed again"
        )

    def test_other_ticket_prefix(self):
        """
        Summary: With a ticket prefix other than HT the number is added only once
        """
        ticket = self.env["helpdesk.ticket"].create(
            {
                "name": "HR prefix",
                "description": "<p>x</p>",
                "partner_id": self.partner.id,
                "number": "TK00001",
            }
        )
        repair = self.env["repair.order"].create({"partner_id": self.partner.id})
        repair.ticket_id = ticket
        repair.ticket_id = ticket
        self.assertEqual(repair.name.count("TK00001"), 1)

    def test_post_init_hook_duplicate_number(self):
        """
        Summary: With two tickets with the same number the hook links the same
                 customer's one
        """
        other = self.env["res.partner"].create({"name": "HR Other"})
        self.env["helpdesk.ticket"].create(
            {
                "name": "HR same number",
                "description": "<p>x</p>",
                "partner_id": other.id,
                "number": self.ticket.number,
            }
        )
        repair = self.env["repair.order"].create({"partner_id": self.partner.id})
        repair.name = f"RMA/X/4/{self.ticket.number}"
        post_init_hook(self.env)
        self.assertEqual(
            repair.ticket_id, self.ticket, "The same customer's ticket wins"
        )
        self.assertFalse(repair.ticket_check)

    def test_view_repairs(self):
        """
        Summary: The repairs button opens the form for one repair, the list for more;
                 the ticket button opens the ticket
        """
        first = self._repair_from_ticket(self.ticket)
        action = self.ticket.action_view_repairs()
        self.assertEqual(action["res_id"], first.id)
        self._repair_from_ticket(self.ticket)
        action = self.ticket.action_view_repairs()
        self.assertEqual(action["domain"], [("ticket_id", "=", self.ticket.id)])
        self.assertEqual(first.action_view_ticket()["res_id"], self.ticket.id)

    def test_create_buttons_title_is_translatable(self):
        """
        Summary: The windows opened by "Create Repair" and "Create Ticket" have an
                 English title, translated in the user's language
        """
        ticket = self.ticket.with_context(lang="en_US")
        self.assertEqual(ticket.action_create_repair()["name"], "New Repair")
        repair = self._repair_from_ticket(self.ticket).with_context(lang="en_US")
        self.assertEqual(repair.action_create_ticket()["name"], "New Ticket")

    def test_post_init_hook(self):
        """
        Summary: The installation hook links repairs by the number in the name
                 (normalized to 5 digits) when the customer matches, flags the others
                 and keeps the names
        """
        other = self.env["res.partner"].create({"name": "HR Other"})
        digits = self.ticket.number[2:].lstrip("0")
        Repair = self.env["repair.order"]
        ok = Repair.create({"partner_id": self.partner.id})
        ok.name = f"RMA/X/1/HT0{digits}"
        wrong = Repair.create({"partner_id": other.id})
        wrong.name = f"RMA/X/2/HT{digits}"
        missing = Repair.create({"partner_id": self.partner.id})
        missing.name = "RMA/X/3/HT99999"
        post_init_hook(self.env)
        self.assertEqual(ok.ticket_id, self.ticket)
        self.assertFalse(wrong.ticket_id)
        self.assertIn("cliente diverso", wrong.ticket_check)
        self.assertIn("non trovato", missing.ticket_check)
        self.assertEqual(ok.name, f"RMA/X/1/HT0{digits}", "Names are not changed")
