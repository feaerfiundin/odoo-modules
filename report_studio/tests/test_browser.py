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

    def test_add_every_block_type(self):
        """
        Summary: In a real browser, every block of the palette is added to a new report
                 and drawn on the canvas, then each drawn block is selected, which uses
                 the insertion, the canvas refresh and the properties of every block
                 type; any console error fails the test
        """
        report = self.env["rs.report"].create(
            {
                "name": "Browser blocks test",
                "model_id": self.env["ir.model"]._get("res.partner").id,
            }
        )
        code = f"""
            (async () => {{
                const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
                const waitFor = async (test) => {{
                    for (let i = 0; i < 100 && !test(); i++) await sleep(100);
                    return test();
                }};
                const actions = odoo.__WOWL_DEBUG__.root.env.services.action;
                await actions.doAction({{
                    type: "ir.actions.client",
                    tag: "report_studio.editor",
                    params: {{report_id: {report.id}}},
                }});
                const palette = () => document.querySelector(".o_rs_tool");
                if (!(await waitFor(palette))) {{
                    console.error("The block palette did not appear");
                    return;
                }}
                const types = [...document.querySelectorAll(".o_rs_tool")]
                    .map((tool) => tool.dataset.type)
                    .filter((type) => type && type !== "custom");
                for (const type of types) {{
                    document.querySelector(`.o_rs_tool[data-type="${{type}}"]`).click();
                    await sleep(150);
                }}
                const drawn = () => {{
                    const doc = document.querySelector(".o_rs_canvas_frame")
                        ?.contentDocument;
                    return doc ? doc.querySelectorAll("[data-rs-path]").length : 0;
                }};
                if (await waitFor(() => drawn() >= types.length)) {{
                    // Select every drawn block, columns and cells included, so
                    // the properties of each type are shown
                    const doc = document.querySelector(".o_rs_canvas_frame")
                        .contentDocument;
                    const paths = [...doc.querySelectorAll("[data-rs-path]")].map(
                        (el) => el.dataset.rsPath
                    );
                    for (const path of paths) {{
                        doc.querySelector(`[data-rs-path="${{path}}"]`)?.click();
                        await sleep(100);
                    }}
                    console.log("test successful");
                }} else {{
                    const added = types.length;
                    console.error(`${{added}} blocks added, ${{drawn()}} drawn`);
                }}
            }})();
        """
        self.browser_js("/odoo", code, ready="odoo.isReady", login="admin")
