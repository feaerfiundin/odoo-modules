"""18.0.1.1.7: the global OpenMES settings (ir.config_parameter) move to the
main company and the parameters are deleted; see
``res.company._openmes_adopt_legacy_params``."""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """
    Summary: See the module docstring; nothing to do on a new install
    Parameters: cr      - database cursor
                version - installed version of the module, None on a new install
    """
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["res.company"]._openmes_adopt_legacy_params()
