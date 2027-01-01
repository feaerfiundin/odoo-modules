"""Helpers of the kiosk routes: JSON answers and errors, the kiosk of a token and
the JSON body of a request."""

import json

from odoo.http import request

# Longest request body accepted from a kiosk; an offline sync of many days is far
# smaller.
MAX_BODY_BYTES = 2 * 1024 * 1024


def _json(data, status=200, cache="no-store"):
    """
    Summary: JSON response for the kiosk script
    Parameters: data   - value to serialise
                status - HTTP status code
                cache  - Cache-Control header
    Return: HTTP response
    """
    return request.make_response(
        json.dumps(data),
        headers=[("Content-Type", "application/json"), ("Cache-Control", cache)],
        status=status,
    )


def _error(message, status=400, **extra):
    """
    Summary: JSON error response: {'status': 'error', 'message': ..., plus extra keys}
    Parameters: message - text for the worker, already translated
                status  - HTTP status code
                extra   - more keys, e.g. code='bad_pin' for the script
    Return: HTTP response
    """
    return _json({"status": "error", "message": message, **extra}, status=status)


def _get_kiosk(token):
    """
    Summary: Find the kiosk of an access token and switch the request to the kiosk's
             language, so that the page and the server messages use it
    Parameters: token - access token taken from the kiosk URL
    Return: attendance.kiosk record (sudo), or None if the token is not valid
    """
    if not token or len(token) < 16:
        return None
    kiosk = (
        request.env["attendance.kiosk"]
        .sudo()
        .search([("access_token", "=", token)], limit=1)
    )
    if not kiosk:
        return None
    if kiosk.lang:
        request.update_context(lang=kiosk.lang)
        kiosk = kiosk.with_context(lang=kiosk.lang)
    return kiosk


def _body():
    """
    Summary: JSON object posted by the kiosk script, at most MAX_BODY_BYTES long: the
             routes are public, so a huge body must not fill the memory of the server
    Return: Dictionary, or None when the body is too long or not a JSON object
    """
    httprequest = request.httprequest
    if (httprequest.content_length or 0) > MAX_BODY_BYTES:
        return None
    # A body without a declared length (chunked) is read and measured; Odoo itself caps
    # it at its default maximum content length
    raw = httprequest.get_data()
    if len(raw) > MAX_BODY_BYTES:
        return None
    try:
        data = json.loads(raw.decode() or "{}")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
