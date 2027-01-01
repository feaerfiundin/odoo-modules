"""Helpers shared by the models and the controller of the terminal."""


def _fmt(qty):
    """
    Summary: Format a quantity without trailing zeros, with at most 3 decimals
    Parameters: qty - number, or None/False for 0
    Return: String, e.g. 2.500 -> "2.5", 3.0 -> "3"
    """
    return ("%.3f" % (qty or 0.0)).rstrip("0").rstrip(".")
