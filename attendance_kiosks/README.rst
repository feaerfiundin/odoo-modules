=================
Attendance Kiosks
=================

Several sign in kiosks for the Attendances app, one per entrance (for example
production, office, management), each with its own URL, its own list of
employees who may sign in there, sign in rules, questionnaires and automatic
sign out.

The kiosk page is a stand-alone web app (PWA): it does not load the Odoo web
client, it is fast on tablets and it can be installed on the home screen.

Origin of the fork
==================

This module is an Odoo 18 fork of ``attendance_kiosks`` 19.0.1.1.0 by
Cliff's Country Crafts, published in https://github.com/dan-cliff/system
(commit ``3ea4379``) under the LGPL-3 license. The original author and license
are kept (see ``__manifest__.py``).

Changes from the original:

* ported to Odoo 18 (``_sql_constraints``, ``groups_id``, menus of the 18
  Attendances app, no ``in_location`` on attendances);
* removed the dependency on the Learning module: no required courses on
  kiosks and rules, no expiry warnings;
* PIN and employee screens in two columns on a landscape tablet (who is
  signing in next to the keypad or the buttons), stacked in portrait, always
  without scrolling;
* home screen with pages of at most 21 names (three rows of seven), turned
  with the arrows or a swipe, and a search pop up opened by the lens; no
  "scan your badge" bar (badge scanners still work);
* offline use turned off by default (see *Security*);
* each kiosk has a language: the page, the texts of its script and the server
  messages follow it; Italian translation included;
* CSS and JS links carry a version taken from the files, so tablets reload
  them after an update.

Features
========

Kiosks
  *Attendances > Kiosks > Kiosks*. Each kiosk belongs to a company and a work
  location and has a unique URL (``/kiosk/<token>``), shown on the form with
  the *Open Kiosk* button. *Regenerate URL* invalidates the old one.

Who can sign in
  A filter on employees (for example the departments of that entrance) plus
  rules applied in order: a rule either refuses the employees it matches or
  requires them to match a further filter.

Identification
  By badge (USB or Bluetooth scanner, or the camera where the browser supports
  it) and/or by selecting the name, optionally followed by the employee PIN.
  Five wrong PINs in five minutes lock the employee out at that kiosk, and ten
  unknown badges in five minutes lock badge reading at that kiosk, for the rest
  of the window. After identifying, the worker has ten minutes for one sign in
  or sign out.

Sign in and sign out
  Automatic sign out after a number of hours or at a time of day; per kiosk
  choice of what happens when a worker signed in here signs in or out at
  another kiosk.

Questionnaires
  Shown on sign in, every time or only on the first sign in of the day, of
  the day at the location, or ever at the location. An answer can refuse the
  sign in; answers are kept with the attendance.

Alerts
  A Discuss message, or a post in channels, when chosen employees sign in or
  out, limited to sites, dates, days and times if needed. Attendance
  administrators can watch any site and post to any channel; attendance
  officers only the sites of the kiosks where they are among the *Managers*,
  and only to channels they are a member of.

Visitors
  People from outside the company who enter the production area alone (a
  technician, a sales representative...) touch *Visitors* on the kiosk, type
  their company, name and contact email, choose who they are visiting and
  confirm the privacy notice, then pass one of the reusable visitor badges kept
  next to the kiosk. The host receives a Discuss message from OdooBot. When
  they leave they pass the badge again on the home screen and put it back.
  Visits still open at the kiosk's closing time are closed as *Exit Not
  Recorded*, the badge becomes free and the host is told. A visitor still
  inside can always leave, also when visitors are turned off or their badge
  is archived during the visit. *Attendances >
  Kiosks > Visitors* lists who is on site (for example for an evacuation).
  Visitors need the kiosk online.

Configuration
=============

#. Create the work locations (*Employees > Configuration > Work Locations*).
#. Create a kiosk per entrance, choose its work location, timezone and
   language, its *Managers*, how workers identify themselves and who may sign
   in.
#. Open the kiosk URL on the tablet and install it as an app from the
   browser menu (*Install* or *Add to Home screen*).
#. The scheduled action *Attendance Kiosks: Automatic Sign Out* must be
   active for the automatic sign out.
#. Visitors: on the kiosk, tab *Visitors*, turn on *Visitors*, choose the
   *Hosts*, the *Visitor Closing Time*, how long to keep visits and the
   *Privacy Notice*, add the *Visitor Badges* and print them with *Print
   Visitor Badges* (or type the codes of pre-printed cards). The scheduled
   action *Attendance Kiosks: Close and Delete Visits* closes the visits left
   open and deletes the old ones.

The camera needs a secure page (HTTPS, or ``localhost``) and a browser with
the ``BarcodeDetector`` API (Chrome on Android; not available in Chrome on
Windows or Linux, nor on iPhone and iPad). Without it the camera button is
hidden and badges are read with a scanner.

Security
========

* The kiosk URL is the only key: anyone who has it can use the kiosk. Keep it
  private and regenerate it if it gets out.
* With *Allow Offline Use* the device keeps a copy of the employees who may
  sign in, with their badge IDs and PINs hashed with a salt. The copy and the
  salt are downloaded with the kiosk URL, so short PINs can be recovered from
  it by trying every combination. This is why offline use is off by default:
  turn it on only on a trusted network and where badges and PINs are not used
  for anything else.
* Badges are looked up only among the employees the kiosk lists and only in
  the kiosk's company; offline sync accepts only events of those employees.
* Kiosk pages run as the public user and read the data with ``sudo``, limited
  to the kiosk of the token; the backend menus need the Attendances officer or
  manager groups. Officers read kiosks, rules and questionnaires and manage
  their own alerts; managers change everything.
* Wrong PINs, unknown badges and used tickets are recorded in the database
  (*attendance.kiosk.attempt*, rows kept 15 minutes), so the limits hold with
  several Odoo workers and after a restart. A ticket is used once.
* Only attendance administrators can regenerate the kiosk URL, also by RPC.
* Questionnaire answers may be health data: administrators see all of them,
  attendance officers only those given at the kiosks where they are among the
  *Managers*.
* Without offline use the device keeps neither the list of names nor the
  photos (no localStorage copy, no service worker or browser cache).
* Serve the kiosk over HTTPS: the URL carries the kiosk token.
* Visits hold personal data of people from outside the company: attendance
  administrators see and correct all of them, attendance officers only read
  those of the kiosks where they are among the *Managers* and can use *Record
  Exit*. They are deleted after *Keep Visits
  For (Months)* (12 by default). The kiosk page shows the names of the hosts
  only.
* Visitor badge codes are random (ten digits) and cannot be the badge of an
  employee, nor an employee badge the code of a visitor badge; unknown visitor
  badges count towards the badge lock. Only attendance administrators see the
  codes and print the badges.
* A kiosk takes at most 12 visitor registrations an hour.
* Kiosk requests longer than 2 MB are refused.

Translations
============

Italian is included (``i18n/it.po``; machine-made, to be reviewed by a native
speaker). The texts of the kiosk script
(``static/src/kiosk/kiosk_*.js``) are declared in ``controllers/kiosk_i18n.py``
and sent to the page in the kiosk's language; a test checks that the list
matches the ``T('...')`` calls of the script. After updating the module,
reload the translations with ``-u attendance_kiosks --i18n-overwrite`` or from
*Settings > Translations > Languages*.

Development
===========

* One file per part of the module, none over about 500 lines; code used by
  several parts is in helpers (``models/kiosk_tools.py``,
  ``controllers/kiosk_http.py``, ``static/src/kiosk/kiosk_core.js``).
* Kiosk model ``attendance.kiosk`` in ``attendance_kiosk.py`` (settings,
  statistics, checks, buttons); the rest comes from abstract mixins
  (``attendance.kiosk.*.mixin``), one file each, imported before the model:
  ``attendance_kiosk_eligibility.py`` (who can sign in),
  ``attendance_kiosk_time.py`` (dates in the kiosk's timezone),
  ``attendance_kiosk_signing.py`` (tickets, sign in, sign out, automatic sign
  out), ``attendance_kiosk_payload.py`` (questionnaires due, data for the
  kiosk script), ``attendance_kiosk_visitor_settings.py`` (visitors).
* ``models/kiosk_tools.py``: administrators check, tokens, UTC dates, the
  OdooBot chat.
* Routes: ``controllers/kiosk_app.py`` (page, manifest, service worker),
  ``controllers/attendance_kiosk_main.py`` (settings, workers,
  identification, sign in and out, offline sync),
  ``controllers/kiosk_visitor.py`` (visitors); ``controllers/kiosk_http.py``:
  their helpers; ``controllers/kiosk_i18n.py``: texts of the kiosk script, for
  translation.
* Kiosk page: ``views/attendance_kiosk_templates.xml``, ``kiosk.css`` and the
  script, split in files that share one scope and are loaded in the order of
  ``KIOSK_SCRIPTS`` (``controllers/kiosk_app.py``): ``kiosk_core.js``,
  ``kiosk_data.js``, ``kiosk_home.js``, ``kiosk_identify.js``,
  ``kiosk_signing.js``, ``kiosk_scanner.js``, ``kiosk_visitor.js``, then
  ``kiosk.js`` that starts the kiosk; ``kiosk_sw.js`` is the service worker.
  A new script file goes in ``KIOSK_SCRIPTS`` and in the ``SHELL`` list of the
  service worker.
* ``models/attendance_kiosk_visitor_settings.py``: visitor settings of the
  kiosk; ``models/attendance_kiosk_visit.py`` and
  ``models/attendance_kiosk_visitor_badge.py``: visits and visitor badges;
  ``models/hr_employee.py``: an employee badge cannot be a visitor badge
  code.
* ``models/attendance_kiosk_attempt.py``: wrong PINs, unknown badges and used
  tickets.
* Tests: ``odoo-bin -u attendance_kiosks --test-tags /attendance_kiosks``. The
  language tests load the Italian translation.
* Changes: ``CHANGELOG.md``.

Limitations
===========

* Offline sign ins are trusted when synced, up to 14 days back.
* Kiosk texts are translated in the kiosk's language, not in each
  employee's language.
* Offline, dates and the automatic sign out at a time of day use the device's
  clock and timezone.
* Visitors do not work offline. The visit keeps when the privacy notice was
  accepted, not its text: keep the old versions of the notice elsewhere.
* Hosts without a user receive no message.
