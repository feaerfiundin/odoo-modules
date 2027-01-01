"""Limits and mappings of the OpenMES synchronisation, shared by the model and
its mixins."""

import re

EXTERNAL_SYSTEM = "odoo"
# Per-request row limits of the OpenMES import endpoints.
CHUNK_PRODUCTS = 2000
CHUNK_MATERIALS = 2000
CHUNK_BOMS = 500
CHUNK_ROUTINGS = 500
MAX_ROUTING_STEPS = 200
# steps.*.workstation_code / steps.*.line_code of /process-templates/import.
MAX_STEP_CODE = 50
STEP_FIELD_RE = re.compile(r"^steps\.(\d+)\.(workstation_code|line_code)$")
QUOTED_RE = re.compile(r"'([^']+)'")
CHUNK_STOCK = 5000
CHUNK_LOTS = 5000
# A 0 OpenMES keeps refusing is given up after this many runs.
MAX_ZERO_REFUSALS = 3
MAX_BOM_COMPONENTS = 200
# product.template.tracking → OpenMES materials.tracking_type
TRACKING_MAP = {"none": "none", "lot": "batch", "serial": "serial"}
