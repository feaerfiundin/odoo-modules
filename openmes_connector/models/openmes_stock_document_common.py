"""Constants and unit matching of the OpenMES stock documents, shared by the
model and its mixins."""

import re

MAX_AUTO_ATTEMPTS = 5
MAX_BLOCKING_LISTED = 20
# Advisory lock key shared by every run that books documents (crons, buttons),
# so two overlapping runs never book the same backlog at once.
BOOKING_LOCK_KEY = 0x6F6D5344  # "omSD"
# References sent to OpenMES are data, not UI text: never translated.
MOVE_REFERENCE = "OpenMES %s"
NOT_BOOKED_REFERENCE = "Not booked in Odoo"
MANAGER_GROUPS = (
    "stock.group_stock_manager",
    "mrp.group_mrp_manager",
    "base.group_system",
)

DOCUMENT_TYPES = [
    ("material_issue", "Material Issue"),
    ("material_receipt", "Material Return"),
    ("product_receipt", "Product Receipt"),
    ("product_issue", "Product Issue"),
]
# Types that take goods out of the warehouse (into production).
OUTGOING_TYPES = ("material_issue", "product_issue")

# Documents that are not in Odoo's stock yet: they block the stock snapshot of
# their warehouse, because the snapshot would overwrite what OpenMES consumed.
UNBOOKED_STATES = ("pending", "waiting_production", "error")

# Unit names OpenMES and Odoo use for the same unit. No conversion happens:
# a document line must be in the product's own unit, only spelled differently.
UNIT_ALIASES = [
    {
        "pcs",
        "pc",
        "piece",
        "pieces",
        "unit",
        "units",
        "szt",
        "c62",
        "ea",
        "each",
        "h87",
        "pz",
        "pezzo",
        "pezzi",
        "unità",
    },
    {"kg", "kgm", "kilogram", "kilograms", "kilogramy"},
    {"g", "grm", "gram", "grams", "gramy"},
    {"mg", "mgm", "milligram", "milligrams"},
    {"t", "tne", "ton", "tonne", "tonnes"},
    {"l", "ltr", "liter", "liters", "litre", "litres", "litry"},
    {"ml", "mlt", "milliliter", "milliliters", "millilitre", "millilitres"},
    {"m", "mtr", "meter", "meters", "metre", "metres"},
    {"cm", "cmt", "centimeter", "centimeters"},
    {"mm", "mmt", "millimeter", "millimeters"},
    {"m2", "m²", "mtk"},
    {"m3", "m³", "mtq"},
    {"dozen", "dozens", "dzn"},
]


def normalize_unit(name):
    """
    Summary: Normalise a unit name the way OpenMES does (trim, lower case, single
             spaces, no trailing dot).
    Parameters: name - unit name
    Return: String
    """
    unit = re.sub(r"\s+", " ", (name or "").strip().lower())
    return unit[:-1] if unit.endswith(".") else unit


def uom_names(uom):
    """
    Summary: The unit's name in every installed language, and in English. OpenMES stores
             the unit name it was sent, in whatever language the sender used, while
             bookings run as different users (the scheduler in English, an administrator
             in Italian): matching only the current language refused a document one run
             would have accepted.
    Parameters: uom - uom.uom
    Return: Set of names
    """
    names = {uom.name, uom.with_context(lang="en_US").name}
    for code, _name in uom.env["res.lang"].get_installed():
        names.add(uom.with_context(lang=code).name)
    return names


def units_match(document_unit, candidates):
    """
    Summary: Whether a document unit is one of the candidate names, directly or through
             the unit aliases
    Parameters: document_unit - unit name of the OpenMES line
                candidates    - names of the Odoo unit (see uom_names)
    Return: Boolean
    """
    unit = normalize_unit(document_unit)
    names = {normalize_unit(n) for n in candidates if n}
    if unit in names:
        return True
    return any(unit in group and names & group for group in UNIT_ALIASES)
