==================
Auth Session Guard
==================

Session security for Odoo 18.

Close on inactivity
===================

* In the browser, a timer shared between tabs counts the time without user
  activity (mouse, keyboard, touch). Before the timeout a warning appears with
  a *Continue* button. At the timeout the page logs out and goes back to the
  login, even if nobody reloads it.
* On the server, every request checks the last activity of the session:
  closed tabs and switched-off computers expire as well.
* The browser's automatic requests (websocket, notifications, images) do not
  count as activity.
* The terminal pages (``/magazzino`` of ``stock_terminal_lite``) can have
  their own timeout.

Concurrent sessions
===================

At most *N* active sessions for each user + IP address pair (2 by default).
On a new login the least recently used session is closed; whoever was using it
goes back to the login. From different IP addresses each device has its own
*N* sessions.

Tabs of the same browser share the same session and count as one.

Configuration
=============

*Settings > Sessions*:

* idle minutes and warning seconds (0 = never);
* minutes for the terminal pages and their paths;
* sessions per user and IP (0 = no limit);
* users excluded from the timeout and users excluded from the limit;
* prefixes of the automatic requests.

*Settings > Users & Companies > Sessions* lists the sessions, with status, IP,
last activity and closing reason; active ones can be closed.

Translations
============

Italian, French, Spanish and German are included (``i18n/``), also for the
warning shown by the browser timer, whose texts are sent by the server in the
user's language. After updating the module, reload the translations with
``odoo-bin -u auth_session_guard --i18n-overwrite`` or from
*Settings > Translations > Languages*.

Notes
=====

* Behind a proxy (nginx) enable ``proxy_mode`` so that Odoo sees the real IP.
* A scheduled action runs every hour: it marks idle sessions as expired and
  deletes history older than 90 days.
* On existing databases the scheduled action keeps its previous name (the
  record is ``noupdate``).
