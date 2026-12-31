========================
Web Responsive App Badge
========================

Complements ``web_responsive`` (OCA/web):

* **Counter on the Discuss icon** in the apps screen, like app icons on a
  smartphone: it is the same number as the messaging bell (inbox to process,
  sending failures, conversations with unread messages) and it updates in real
  time.
* **App icons screen after login**: on installation it enables *Redirect to
  Home* for internal users without a home action, and enables it by default
  for new users. Users who get a home action (on the form, from the context
  defaults or from *ir.default*) keep it, and so does an explicit
  *Redirect to Home* value.

How it works
============

* ``static/src/app_badge.esm.js`` patches ``AppMenuItem`` of ``web_responsive``:
  only the Discuss icon reads the ``mail.store`` service. The count mirrors the
  two Odoo files that build the bell counter (``mailCounter`` and
  ``channelsCounter``), so it stays the same number.
* ``models/res_users.py`` and ``hooks.py`` set *Redirect to Home*.

Tests: ``odoo-bin -u web_responsive_app_badge --test-tags /web_responsive_app_badge``.

Translations
============

Italian, French, Spanish and German are included (``i18n/``). After updating
the module, reload them with
``odoo-bin -u web_responsive_app_badge --i18n-overwrite`` or from
*Settings > Translations > Languages*.
