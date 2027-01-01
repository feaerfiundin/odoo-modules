# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestEditorInBrowser(HttpCase):
    def test_list_and_editor_load(self):
        """
        Summary: In a real browser, the report list and the editor of a report open
                 and the editor shows its canvas; browser_js fails the test on any
                 console error, so a broken script is caught
        """
        report = self.env["rs.report"].create(
            {
                "name": "Browser test",
                "model_id": self.env["ir.model"]._get("res.partner").id,
            }
        )
        code = f"""
            (async () => {{
                const actions = odoo.__WOWL_DEBUG__.root.env.services.action;
                await actions.doAction("report_studio.action_rs_report_list");
                await actions.doAction({{
                    type: "ir.actions.client",
                    tag: "report_studio.editor",
                    params: {{report_id: {report.id}}},
                }});
                const frame = () => document.querySelector(".o_rs_canvas_frame");
                for (let i = 0; i < 100 && !frame(); i++) {{
                    await new Promise((resolve) => setTimeout(resolve, 100));
                }}
                if (frame()) {{
                    console.log("test successful");
                }} else {{
                    console.error("The editor canvas did not appear");
                }}
            }})();
        """
        self.browser_js("/odoo", code, ready="odoo.isReady", login="admin")
