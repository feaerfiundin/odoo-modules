import base64

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

LIST = """## area: base | Base
base
# ==========
# MAIL
# ==========
mail #apps
not_a_real_module_xyz
Bad Line!
"""


@tagged("post_install", "-at_install")
class TestStartupSetup(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        wizard = cls.env["startup.setup.import"].create({
            "file": base64.b64encode(LIST.encode()),
            "filename": "modules.txt",
            "name": "Test plan",
        })
        action = wizard.action_import()
        cls.plan = cls.env["startup.setup.plan"].browse(action["res_id"])
        cls.steps = {s.module_name: s for s in cls.plan.step_ids}

    def test_import_order_and_origin(self):
        self.assertEqual(self.plan.import_errors, "8: Bad Line!")
        names = self.plan.step_ids.sorted("sequence").mapped("module_name")
        # every module comes after its dependencies
        self.assertLess(names.index("base"), names.index("mail"))
        for dep in self.env["ir.module.module"].search([("name", "=", "mail")]).dependencies_id:
            self.assertLess(names.index(dep.name), names.index("mail"))
            if dep.name != "base":
                # a dependency takes the area of the first listed module needing it
                step = self.steps[dep.name]
                self.assertEqual((step.origin, step.area), ("dependency", "MAIL"))
                self.assertIn("mail", step.required_by)
        self.assertEqual(self.steps["base"].origin, "listed")
        self.assertEqual(self.steps["base"].area, "Base")
        self.assertEqual(self.steps["mail"].area, "MAIL")
        # listed, and also needed by mail
        self.assertEqual(self.steps["base"].required_by, "mail")
        self.assertTrue(self.steps["base"].is_core)

    def test_states_and_counts(self):
        self.assertEqual(self.steps["not_a_real_module_xyz"].state, "missing")
        self.assertIn(self.steps["base"].state, ("done", "configure"))
        mail = self.steps["mail"]
        if mail.module_state not in ("installed", "to upgrade"):
            self.assertIn(mail.state, ("pending", "blocked"))
        self.assertEqual(self.plan.count_total, len(self.plan.step_ids))
        self.assertGreaterEqual(self.plan.count_problem, 1)
        Step = self.env["startup.setup.step"]
        self.assertIn(self.steps["not_a_real_module_xyz"], Step.search([("state", "=", "missing")]))
        self.assertNotIn(self.steps["not_a_real_module_xyz"], Step.search([("state", "!=", "missing")]))
        self.assertNotIn(self.steps["base"], Step.search([("state", "=", False)]))
        with self.assertRaises(UserError):
            Step.search([("state", "like", "miss")])

    def test_guides_and_configuration(self):
        base = self.steps["base"]
        guides = self.env["startup.setup.guide"].search([("module_name", "=", "base")])
        self.assertEqual(base.check_ids.guide_id, guides)
        base._sync_checks()
        self.assertEqual(len(base.check_ids), len(guides), "Checklist lines are not duplicated")
        self.assertTrue(base.has_config)
        self.assertEqual(base.checks_todo, len(guides))
        self.assertEqual(base.state, "configure")
        count_done = self.plan.count_done
        base.action_mark_configured()
        self.assertTrue(base.configured)
        self.assertEqual(base.state, "done")
        self.assertEqual(self.plan.count_done, count_done + 1, "Counters follow the steps")
        base.action_reopen()
        self.assertFalse(base.configured)
        # the guide opens its menu
        menu_guide = guides.filtered(lambda g: g.target_type == "menu")[:1]
        if menu_guide:
            self.assertEqual(menu_guide._target_action(base)["type"], "ir.actions.act_window")

    def test_guide_target_required(self):
        with self.assertRaises(UserError):
            self.env["startup.setup.guide"].create({
                "module_name": "base", "name": "No target", "target_type": "menu"})

    def test_empty_and_invalid_files(self):
        Import = self.env["startup.setup.import"]
        with self.assertRaises(UserError):
            Import.create({"file": base64.b64encode(b"# only comments\n")}).action_import()
        with self.assertRaises(UserError):
            Import.create({"file": base64.b64encode(b"\xff\xfe\x00bad")}).action_import()

    def test_install_next_without_pending(self):
        plan = self.env["startup.setup.plan"].create({"name": "Empty"})
        with self.assertRaises(UserError):
            plan.action_install_next()
        plan.batch_size = 0
        with self.assertRaises(UserError):
            plan.action_install_batch()
