import base64
from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError

from ..lib import module_list
from ..lib.actions import form_action
from ..models.setup_step import is_core_module


class StartupSetupImport(models.TransientModel):
    """Read a module list and create a plan with every module to install, in order."""

    _name = "startup.setup.import"
    _description = "Import a module list"

    file = fields.Binary(
        "Module list", required=True, help="modules.txt: one technical name per line."
    )
    filename = fields.Char()
    name = fields.Char("Plan name", help="Defaults to the file name and the date.")

    def _read_text(self):
        """
        Summary: Text of the uploaded file; raise UserError when it is not UTF-8
        Return: String
        """
        try:
            return base64.b64decode(self.file).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as error:
            raise UserError(_("The file is not a UTF-8 text file.")) from error

    def _resolve(self, listed):
        """
        Summary: Install order of the listed modules and their dependencies: depth first, in
                 list order, every module after its dependencies. A listed module keeps its
                 own area; a dependency takes the area of the first listed module that
                 needs it
        Parameters: listed - list of (name, area) from the file
        Return: Tuple (order, area, required_by, modules): names in install order, dict
                name -> area, dict name -> set of listed modules needing it, dict
                name -> ir.module.module
        """
        modules = {m.name: m for m in self.env["ir.module.module"].search([])}
        order, done, visiting = [], set(), set()
        area, required_by = {}, defaultdict(set)

        def visit(name, root, root_area):
            """
            Summary: Visit a module after its dependencies (cycles are skipped: the step state
                     reports them)
            Parameters: name      - module to visit
                        root      - listed module the visit started from
                        root_area - area of that listed module
            """
            if name != root:
                required_by[name].add(root)
            area.setdefault(name, root_area)
            if name in done or name in visiting:
                return  # visiting: a cycle, reported by the step state
            visiting.add(name)
            module = modules.get(name)
            if module:
                for dep in module.dependencies_id.mapped("name"):
                    visit(dep, root, root_area)
            visiting.discard(name)
            done.add(name)
            order.append(name)

        # A listed module keeps its own area, even when an earlier one needs it.
        for name, list_area in listed:
            area[name] = list_area
        for name, list_area in listed:
            visit(name, name, list_area)
        return order, area, required_by, modules

    def action_import(self):
        """
        Summary: Create a plan from the file: the module list of Odoo is updated, then one
                 step per module in install order, with the guide tasks. Raise UserError
                 when the file lists no module
        Return: Dict of the form action of the plan
        """
        self.ensure_one()
        listed, errors = module_list.parse(self._read_text())
        if not listed:
            raise UserError(_("The file lists no module."))
        self.env["ir.module.module"].sudo().update_list()
        order, area, required_by, modules = self._resolve(listed)
        names = {name for name, _area in listed}
        plan = self.env["startup.setup.plan"].create(
            {
                "name": self.name
                or "%s %s" % (self.filename or "modules.txt", fields.Date.today()),
                "filename": self.filename,
                "import_errors": "\n".join("%d: %s" % e for e in errors) or False,
                "step_ids": [
                    fields.Command.create(
                        {
                            "sequence": index * 10,
                            "module_name": name,
                            "module_id": modules[name].id if name in modules else False,
                            "area": area.get(name) or _("Other"),
                            "origin": "listed" if name in names else "dependency",
                            "required_by": ", ".join(sorted(required_by[name] - {name}))
                            or False,
                            "is_core": is_core_module(name),
                        }
                    )
                    for index, name in enumerate(order, 1)
                ],
            }
        )
        plan.step_ids._sync_checks()
        return form_action("startup.setup.plan", plan.id)
