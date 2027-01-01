"""Buttons of the settings that register and unregister the OpenMES webhook."""

import logging
from urllib.parse import urlparse

from odoo import _, models

from .openmes_client import (
    WEBHOOK_EVENTS,
    OpenmesApiError,
)

_logger = logging.getLogger(__name__)

# Settings fields stored on the company (field name on both models).
OPENMES_COMPANY_FIELDS = (
    "openmes_enabled",
    "openmes_api_url",
    "openmes_api_key",
    "openmes_default_line_id",
    "openmes_order_prefix",
    "openmes_order_source",
    "openmes_mo_extra_cost",
)


class ResConfigSettingsWebhookMixin(models.AbstractModel):
    _name = "openmes.res.config.settings.webhook.mixin"
    _description = "OpenMES Settings - Webhook"

    # ── Webhooks ─────────────────────────────────────────────────────────────

    def _openmes_notify_reload(self, title, message, kind):
        """
        Summary: A notification that reloads the settings form, so the webhook status
                 shown matches what was stored (or not) by the button
        Parameters: title   - title
                    message - text
                    kind    - notification type
        Return: Dict of the client action
        """
        action = self._openmes_notify(title, message, kind)
        action["params"]["next"] = {"type": "ir.actions.client", "tag": "soft_reload"}
        return action

    def _openmes_clear_webhook(self):
        """
        Summary: Forget the webhook of the company (id, secret, URL)
        """
        self._openmes_company().write(
            {
                "openmes_webhook_id": 0,
                "openmes_webhook_secret": False,
                "openmes_webhook_url": False,
            }
        )

    def action_openmes_register_webhook(self):
        """
        Summary: Button: register the webhook of the company in OpenMES and store its id
                 and secret
        Return: Dict of the notification, reloading the form
        """
        self._openmes_check_admin()
        self.ensure_one()
        title = _("OpenMES webhook")
        if self.openmes_webhook_registered:
            return self._openmes_notify_reload(
                title, _("A webhook is already registered."), "info"
            )
        if self.openmes_webhook_incomplete:
            return self._openmes_notify_reload(
                title,
                _(
                    "Odoo has no signing secret for webhook %s: unregister it first, "
                    "then register again.",
                    self.openmes_webhook_id,
                ),
                "info",
            )
        url = self._openmes_webhook_target_url()
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return self._openmes_notify_reload(
                title,
                _("Set web.base.url to the address OpenMES can reach Odoo at."),
                "danger",
            )
        client = self._openmes_client()
        name = f"Odoo ({self.env.cr.dbname}, {self.company_id.name})"
        try:
            answer = client._register_webhook(name, url, WEBHOOK_EVENTS)
        except OpenmesApiError as exc:
            return self._openmes_notify_reload(
                _("OpenMES webhook registration failed"), str(exc), "danger"
            )

        data = answer.get("data") if isinstance(answer.get("data"), dict) else {}
        secret = answer.get("secret")
        webhook_id = data.get("id")
        if (
            not isinstance(webhook_id, int)
            or isinstance(webhook_id, bool)
            or webhook_id <= 0
            or not isinstance(secret, str)
            or len(secret) < 16
        ):
            if (
                isinstance(webhook_id, int)
                and not isinstance(webhook_id, bool)
                and webhook_id > 0
            ):
                # Without its secret the webhook is useless: remove it again.
                try:
                    client._delete_webhook(webhook_id)
                except OpenmesApiError as exc:
                    _logger.warning(
                        "Removing OpenMES webhook %s without a secret failed: %s",
                        webhook_id,
                        exc,
                    )
            return self._openmes_notify_reload(
                _("OpenMES webhook registration failed"),
                _("OpenMES did not return the webhook id and signing secret."),
                "danger",
            )

        self._openmes_company().write(
            {
                "openmes_webhook_id": webhook_id,
                "openmes_webhook_secret": secret,
                "openmes_webhook_url": url,
            }
        )
        if parsed.scheme != "https":
            return self._openmes_notify_reload(
                title,
                _(
                    "Webhook registered (id %(id)s) for %(url)s. The address is not "
                    "https: events "
                    "travel unencrypted. Use https in production.",
                    id=webhook_id,
                    url=url,
                ),
                "warning",
            )
        return self._openmes_notify_reload(
            title,
            _("Webhook registered (id %(id)s) for %(url)s.", id=webhook_id, url=url),
            "success",
        )

    def action_openmes_unregister_webhook(self):
        """
        Summary: Button: delete the webhook of the company in OpenMES and forget it
        Return: Dict of the notification, reloading the form
        """
        self._openmes_check_admin()
        self.ensure_one()
        title = _("OpenMES webhook")
        webhook_id = self._openmes_company().openmes_webhook_id
        if not webhook_id:
            self._openmes_clear_webhook()
            return self._openmes_notify_reload(
                title, _("No webhook is registered."), "info"
            )
        if webhook_id > 0:
            try:
                self._openmes_client()._delete_webhook(webhook_id)
            except OpenmesApiError as exc:
                # 404: already deleted in OpenMES (or by its administrator).
                if exc.status_code != 404:
                    return self._openmes_notify_reload(
                        _("OpenMES webhook removal failed"), str(exc), "danger"
                    )
        self._openmes_clear_webhook()
        return self._openmes_notify_reload(
            title,
            _("Webhook unregistered. Odoo polls OpenMES every 15 minutes again."),
            "success",
        )
