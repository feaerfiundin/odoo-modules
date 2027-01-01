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
  their own timeout. A session that reaches them, even if opened from
  ``/web/login``, keeps the terminal timeout from then on, in the backend too.
* The server allows 150 seconds more than the timer, because it records the
  activity at most once a minute and the browser pings at most once a minute.

Concurrent sessions
===================

At most *N* active sessions for each user + IP address pair (2 by default).
On a new login the least recently used session is closed; whoever was using it
goes back to the login. From different IP addresses each device has its own
*N* sessions.

Tabs of the same browser share the same session and count as one.

Only interactive logins count: XML-RPC / JSON-RPC authentications are not
recorded. With two-factor authentication (TOTP) the session is recorded after
the second step, so the password alone does not close other sessions.

Exemptions set in any of the user's companies apply.

Closing a session
=================

*Close* in the session list, or deleting the row, logs the user out at their
next request. Sessions that were already open when the module was installed
are recorded at their first request with a token derived from the session id.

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

How it works
============

* ``models/auth_session_guard_session.py``: session record, settings,
  checks; ``ir_http.py`` runs the check before every authenticated request
  and sends the timer parameters to the web client; ``res_users.py`` records
  the login; ``controllers/main.py``: activity ping and logout.
* The check writes with a separate cursor, because the request may be
  read-only; a failure of the check is logged and never blocks Odoo.
* ``static/src/idle_guard.js``: ES5 timer without dependencies, shared
  between tabs through ``localStorage``; in the terminal pages it reads its
  configuration from ``data-config``. ``static/src/session_guard_service.esm.js``
  starts it in the web client.
* Tests: ``odoo-bin -u auth_session_guard --test-tags /auth_session_guard``
  (one browser test checks that the web client loads the timer).

Notes
=====

* Behind a proxy (nginx) enable ``proxy_mode`` so that Odoo sees the real IP.
* A scheduled action runs every hour: it marks idle sessions as expired and
  deletes history older than 90 days.
* On existing databases the scheduled action keeps its previous name (the
  record is ``noupdate``).
