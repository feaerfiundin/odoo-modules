"""Kiosk app shell: the page, the PWA manifest and the service worker.

Routes (``<token>`` is the kiosk's access token, which makes each URL unique):
    GET  /kiosk/<token>                      Kiosk app
    GET  /kiosk/<token>/manifest.webmanifest PWA manifest
    GET  /kiosk/<token>/sw.js                Service worker (offline)
"""

import json
import os

from odoo import _, http
from odoo.http import request
from odoo.tools import file_open, file_path

from .kiosk_http import _get_kiosk, _json
from .kiosk_i18n import kiosk_translations

# Files of the kiosk script, in the order the page loads them: they share one scope, so
# each file can use what the files before it declare
KIOSK_SCRIPTS = tuple(
    f"/static/src/kiosk/{name}.js"
    for name in (
        "kiosk_core",
        "kiosk_data",
        "kiosk_home",
        "kiosk_identify",
        "kiosk_signing",
        "kiosk_scanner",
        "kiosk_visitor",
        "kiosk",
    )
)


def _asset_version():
    """
    Summary: Version tag for the kiosk CSS and JS links, taken from the files' last
             change time: a tablet left on the kiosk page for weeks reloads them after
             an update instead of keeping the copy in the browser cache
    Return: String with the latest modification time, in whole seconds
    """
    files = ["attendance_kiosks/static/src/kiosk/kiosk.css"] + [
        f"attendance_kiosks{path}" for path in KIOSK_SCRIPTS
    ]
    return str(int(max(os.path.getmtime(file_path(f)) for f in files)))


class AttendanceKioskAppController(http.Controller):
    @http.route(
        "/kiosk/<string:token>",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        save_session=False,
    )
    def kiosk_app(self, token, **kw):
        """
        Summary: Kiosk page, in the kiosk's language, with the translated texts of its
                 script
        Parameters: token - access token of the kiosk
        Return: HTML page, or a plain text 404 for an unknown token
        """
        kiosk = _get_kiosk(token)
        if not kiosk:
            return request.make_response(
                _(
                    "This kiosk link is not valid. Ask your administrator for the "
                    "current link."
                ),
                headers=[("Content-Type", "text/plain; charset=utf-8")],
                status=404,
            )
        response = request.render(
            "attendance_kiosks.kiosk_app",
            {
                "kiosk": kiosk,
                "token": token,
                "asset_version": _asset_version(),
                "scripts": KIOSK_SCRIPTS,
                "html_lang": (kiosk.lang or "en_US").replace("_", "-"),
                "i18n_json": json.dumps(kiosk_translations(request.env)),
            },
        )
        response.headers["Cache-Control"] = "no-cache"
        return response

    @http.route(
        "/kiosk/<string:token>/manifest.webmanifest",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        save_session=False,
    )
    def kiosk_manifest(self, token, **kw):
        """
        Summary: Web app manifest, so the kiosk can be installed on the device
        Parameters: token - access token of the kiosk
        Return: JSON manifest, or 404
        """
        kiosk = _get_kiosk(token)
        if not kiosk:
            return _json({}, status=404)
        icon = "/attendance_kiosks/static/src/img/icon-%s.png"
        manifest = {
            "id": f"/kiosk/{token}",
            "name": f"{kiosk.name} - Sign In",
            "short_name": kiosk.name[:12],
            "description": _(
                "Sign in kiosk for %(location)s, %(company)s",
                location=kiosk.work_location_id.name,
                company=kiosk.company_id.name,
            ),
            "start_url": f"/kiosk/{token}",
            "scope": f"/kiosk/{token}",
            "display": "standalone",
            "display_override": ["fullscreen", "standalone"],
            "orientation": "any",
            "background_color": "#0f172a",
            "theme_color": "#0f172a",
            "icons": [
                {
                    "src": icon % 192,
                    "sizes": "192x192",
                    "type": "image/png",
                    "purpose": "any",
                },
                {
                    "src": icon % 512,
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "any",
                },
                {
                    "src": icon % "maskable-512",
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "maskable",
                },
            ],
        }
        return request.make_response(
            json.dumps(manifest),
            headers=[
                ("Content-Type", "application/manifest+json"),
                ("Cache-Control", "no-cache"),
            ],
        )

    @http.route(
        "/kiosk/<string:token>/sw.js",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        save_session=False,
    )
    def kiosk_service_worker(self, token, **kw):
        """
        Summary: Service worker of the kiosk, with its scope set to the kiosk URL
        Parameters: token - access token of the kiosk
        Return: JavaScript, or 404
        """
        kiosk = _get_kiosk(token)
        if not kiosk:
            return request.make_response("", status=404)
        with file_open("attendance_kiosks/static/src/kiosk/kiosk_sw.js") as f:
            script = f.read()
        script = script.replace("__KIOSK_SCOPE__", f"/kiosk/{token}").replace(
            "__KIOSK_OFFLINE__", "true" if kiosk.offline_enabled else "false"
        )
        return request.make_response(
            script,
            headers=[
                ("Content-Type", "application/javascript"),
                ("Service-Worker-Allowed", f"/kiosk/{token}"),
                ("Cache-Control", "no-cache, no-store, must-revalidate"),
            ],
        )
