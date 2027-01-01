# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Helpers shared by rs.report and its mixins."""

import json

EMPTY_DEFINITION = json.dumps({"children": []})


def _is_qweb_definition(definition):
    """
    Summary: Whether the definition is in free QWeb mode
    Parameters: definition - JSON string, possibly invalid or empty
    Return: Boolean
    """
    try:
        parsed = json.loads(definition)
    except (TypeError, ValueError):
        return False
    return isinstance(parsed, dict) and parsed.get("mode") == "qweb"
