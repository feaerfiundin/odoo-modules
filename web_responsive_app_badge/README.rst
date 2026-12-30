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
  for new users.

Translations
============

Italian, French, Spanish and German are included (``i18n/``). After updating
the module, reload them with
``odoo-bin -u web_responsive_app_badge --i18n-overwrite`` or from
*Settings > Translations > Languages*.
