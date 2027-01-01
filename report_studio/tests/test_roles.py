# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Report Studio used by NON administrator users.

Tests usually run as superuser and do not see access right issues: here every
operation goes through with_user() with the real roles.
"""

import json
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

SALES = "sales_team.group_sale_salesman"


@tagged("post_install", "-at_install")
class TestRoles(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Users with the roles Viewer, Editor and Administrator (sales rights
                 too)
        """
        super().setUpClass()
        cls.viewer = new_test_user(
            cls.env,
            login="rs_viewer",
            groups=f"base.group_user,{SALES},report_studio.group_rs_viewer",
        )
        cls.editor = new_test_user(
            cls.env,
            login="rs_editor",
            groups=f"base.group_user,{SALES},report_studio.group_rs_editor",
        )
        cls.manager = new_test_user(
            cls.env,
            login="rs_manager",
            groups=f"base.group_user,{SALES},report_studio.group_rs_manager",
        )
        partner = cls.env["res.partner"].create({"name": "Roles customer"})
        # Salesman "own documents only": the order must belong to the editor.
        cls.order = cls.env["sale.order"].create(
            {"partner_id": partner.id, "user_id": cls.editor.id}
        )

    def _rs(self, user):
        """
        Summary: The rs.report model as a user
        Parameters: user - res.users
        Return: rs.report model with that user
        """
        return self.env["rs.report"].with_user(user)

    def test_editor_full_workflow(self):
        """
        Summary: Check: editor full workflow
        """
        Report = self._rs(self.editor)
        models = {m["model"] for m in Report.get_model_options()}
        self.assertIn("sale.order", models)
        self.assertNotIn("ir.config_parameter", models)  # not readable by the editor
        fields = {f["name"]: f for f in Report.get_model_fields("sale.order")}
        self.assertEqual(fields["order_line"]["relation"], "sale.order.line")

        report = Report.browse(Report.create_new_report("Report editor", "sale.order"))
        self.assertEqual(report.model_name, "sale.order")
        rows = Report.search_read(
            [("id", "=", report.id)], ["name", "model_name", "report_mode"]
        )
        self.assertEqual(rows[0]["model_name"], "sale.order")

        definition = json.dumps(
            {
                "children": [
                    {"type": "text", "content": "Hello"},
                    {"type": "field", "path": "partner_id.name"},
                    {
                        "type": "table",
                        "source": "order_line",
                        "columns": [{"path": "name", "label": ""}],
                    },
                ]
            }
        )
        report.action_save_version(definition, comment="editor")
        self.assertEqual(report.version_count, 2)
        html = report._render_preview_pdf(definition, self.order.id)
        self.assertIn(b"Hello", html)
        report.restore_version_by_id(
            report.version_ids.filtered(lambda v: v.version_no == 1).id
        )
        self.assertEqual(report.version_count, 3)
        copy_id = report.copy_version_by_id(report.current_version_id.id, "Editor copy")
        self.assertEqual(Report.browse(copy_id).version_count, 1)

    def test_preview_is_not_rendered_as_superuser(self):
        """
        Summary: Check: preview is not rendered as superuser
        """
        report = self._rs(self.editor).browse(
            self._rs(self.editor).create_new_report("Preview", "sale.order")
        )
        IrActionsReport = type(self.env["ir.actions.report"])
        original = IrActionsReport._render_qweb_pdf
        seen = []

        def spy(records, *args, **kwargs):
            """
            Summary: Rendering stub recording the user that renders
            Parameters: records - ir.actions.report
                        args    - passed to the original
                        kwargs  - passed to the original
            Return: The result of the original method
            """
            seen.append((records.env.su, records.env.uid))
            return original(records, *args, **kwargs)

        with patch.object(IrActionsReport, "_render_qweb_pdf", spy):
            report._render_preview_pdf(json.dumps({"children": []}), self.order.id)
        self.assertEqual(seen, [(False, self.editor.id)])

    def test_editor_cannot_read_unreadable_model(self):
        """
        Summary: Check: editor cannot read unreadable model
        """
        with self.assertRaises(AccessError):
            self._rs(self.editor).get_model_fields("ir.config_parameter")
        with self.assertRaises(AccessError):
            self._rs(self.editor).create_new_report("No", "ir.config_parameter")

    def test_viewer_is_read_only(self):
        """
        Summary: Check: viewer is read only
        """
        report = self.env["rs.report"].create(
            {
                "name": "Read only",
                "model_id": self.env["ir.model"]._get("sale.order").id,
            }
        )
        as_viewer = report.with_user(self.viewer)
        self.assertEqual(as_viewer.model_name, "sale.order")
        with self.assertRaises(AccessError):
            self._rs(self.viewer).create_new_report("No", "sale.order")
        with self.assertRaises(AccessError):
            as_viewer.action_save_version(json.dumps({"children": []}))

    def test_qweb_only_for_managers(self):
        """
        Summary: Check: qweb only for managers
        """
        action = self.env.ref("sale.action_report_saleorder")
        editor_catalog = self._rs(self.editor).get_source_catalog()
        self.assertFalse([i for i in editor_catalog if i["key"].startswith("action:")])
        with self.assertRaises(UserError):
            self._rs(self.editor).create_from_source("No", f"action:{action.id}")

        # free QWeb runs code on the server: not even the Report Studio Administrator
        manager_catalog = self._rs(self.manager).get_source_catalog()
        self.assertFalse([i for i in manager_catalog if i["key"].startswith("action:")])
        with self.assertRaises(UserError):
            self._rs(self.manager).create_from_source("No", f"action:{action.id}")

        admin = new_test_user(
            self.env,
            login="rs_sysadmin",
            groups=f"base.group_user,base.group_system,{SALES},report_studio.group_rs_manager",
        )
        admin_catalog = self._rs(admin).get_source_catalog()
        self.assertIn(f"action:{action.id}", [i["key"] for i in admin_catalog])
        report_id = self._rs(admin).create_from_source("Order", f"action:{action.id}")
        self.assertEqual(self._rs(admin).browse(report_id).report_mode, "qweb")

    def test_activate_qweb_version_only_for_system(self):
        """
        Summary: Check: activate qweb version only for system
        """
        admin = new_test_user(
            self.env,
            login="rs_sysadmin2",
            groups=f"base.group_user,base.group_system,{SALES},report_studio.group_rs_manager",
        )
        action = self.env.ref("sale.action_report_saleorder")
        report = self._rs(admin).browse(
            self._rs(admin).create_from_source("Order", f"action:{action.id}")
        )
        qweb_version = report.current_version_id
        report.action_save_version(
            json.dumps({"mode": "qweb", "arch": "<div>v2</div>"})
        )
        with self.assertRaises(UserError):
            self._rs(self.editor).browse(report.id).activate_version_by_id(
                qweb_version.id
            )
        report.activate_version_by_id(qweb_version.id)
        self.assertEqual(report.current_version_id, qweb_version)

    def test_role_field(self):
        """
        Summary: Check: role field
        """
        user = new_test_user(self.env, login="rs_role", groups="base.group_user")
        self.assertEqual(user.report_studio_role, "none")
        user.report_studio_role = "editor"
        self.assertTrue(user.has_group("report_studio.group_rs_editor"))
        self.assertTrue(user.has_group("report_studio.group_rs_viewer"))
        self.assertFalse(user.has_group("report_studio.group_rs_manager"))
        self.assertEqual(user.report_studio_role, "editor")
        user.report_studio_role = "none"
        self.assertFalse(user.has_group("report_studio.group_rs_user"))

    def test_only_managers_change_roles(self):
        """
        Summary: Check: only managers change roles
        """
        user = new_test_user(self.env, login="rs_target", groups="base.group_user")
        # "Access rights" without Report Studio role: cannot assign RS roles.
        access_admin = new_test_user(
            self.env,
            login="rs_access_admin",
            groups="base.group_user,base.group_erp_manager",
        )
        with self.assertRaises(AccessError):
            user.with_user(access_admin).report_studio_role = "editor"
        self.assertEqual(user.report_studio_role, "none")
        # With the Report Studio Administrator role too, it can.
        rs_admin = new_test_user(
            self.env,
            login="rs_access_admin_rs",
            groups=(
                "base.group_user,base.group_erp_manager,report_studio.group_rs_manager"
            ),
        )
        user.with_user(rs_admin).report_studio_role = "viewer"
        user.invalidate_recordset()
        self.assertEqual(user.report_studio_role, "viewer")
        self.assertFalse(user.has_group("report_studio.group_rs_editor"))
