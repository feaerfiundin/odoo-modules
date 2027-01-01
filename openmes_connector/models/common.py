"""Constants and helpers shared by the OpenMES models.

They live outside the model files so that a model file can use them without
importing another model file: the order of the imports in models/__init__.py
is the order in which the models are built.
"""

from odoo.tools import float_round

# Mirrors App\Models\WorkOrder::STATUSES in OpenMES.
MES_STATUSES = [
    ("PENDING", "Pending"),
    ("ACCEPTED", "Accepted"),
    ("IN_PROGRESS", "In progress"),
    ("BLOCKED", "Blocked"),
    ("PAUSED", "Paused"),
    ("CHANGE_HOLD", "Change hold"),
    ("DONE", "Done"),
    ("REJECTED", "Rejected"),
    ("CANCELLED", "Cancelled"),
]
# Statuses after which a work order does not change any more in OpenMES.
MES_TERMINAL_STATUSES = ("DONE", "REJECTED", "CANCELLED")
# Mirrors App\Enums\ChangeRequestStatus in OpenMES.
CHANGE_REQUEST_STATUSES = [
    ("DRAFT", "Draft"),
    ("SUBMITTED", "Waiting for approval"),
    ("APPROVED", "Approved"),
    ("REJECTED", "Rejected"),
    ("APPLIED", "Applied"),
    ("CANCELLED", "Withdrawn"),
]
# Change requests still open (App\Enums\ChangeRequestStatus in OpenMES).
CHANGE_REQUEST_OPEN = ("DRAFT", "SUBMITTED", "APPROVED")
# Give up retrying automatically after this many failed sends; "Send" still works.
MAX_AUTO_ATTEMPTS = 5
TODO_ACTIVITY = "mail.mail_activity_data_todo"
# Set when the cancellation goes through: OpenMES has confirmed it.
CONFIRMED = "openmes_cancel_confirmed"
STEP_NOT_STARTED = ("PENDING", "READY", "SKIPPED")


def in_user_lang(record):
    """
    Summary: The record in the language ``_()`` writes in. Crons and webhooks have none
             in context, which would leave state labels and unit names in English.
    Parameters: record - any record
    Return: The record with the language in its context
    """
    return record.with_context(
        lang=record.env.context.get("lang") or record.env.user.sudo().lang
    )


def _qty_str(qty, rounding):
    """
    Summary: A quantity rounded to its unit, without trailing zeros (10.002, 60)
    Parameters: qty      - quantity
                rounding - rounding of the unit
    Return: String
    """
    text = f"{float_round(qty or 0.0, precision_rounding=rounding or 0.01):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text
