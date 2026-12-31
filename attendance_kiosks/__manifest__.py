{
    'name': 'Attendance Kiosks',
    'version': '18.0.1.2.0',
    'category': 'Human Resources/Attendances',
    'summary': 'Multiple sign in kiosks with their own URL, sign in rules, '
               'auto sign out, questionnaires, visitors and offline PWA support',
    'description': """
Attendance Kiosks
=================
* Create as many kiosks as you need. Each kiosk belongs to a Company and a
  Work Location and has its own unique URL that can be installed as a
  Progressive Web App (PWA).
* Rule builder for who may sign in at each kiosk: a base filter on
  employees, plus any number of conditional rules ("employees matching X
  must also match Y"), or rules that refuse sign in outright.
* Automatic sign out per kiosk, after a number of hours or at a time of
  day, and per-kiosk control of what happens when a worker signs in or out
  at a different kiosk while signed in here.
* Questionnaires that pop up on sign in, every time, on the first sign in
  of the day, on the first sign in of the day at the location, or on the
  first ever sign in at the location. Answers can refuse the sign in and
  are kept against the attendance.
* Sign in / out alerts: ask for a Discuss message when particular
  employees (or everyone) sign in or out - first sign in today, first
  ever or first today at a site, every sign in, first sign out today,
  first sign out from a site today or every sign out - optionally limited
  to sites, dates, days and times. Alerts run once and archive themselves,
  or keep running, and can also post arrivals and departures to Discuss
  channels.
* Optional offline mode (off by default): the kiosk keeps a copy of who
  may sign in and records sign ins, sign outs and questionnaire answers
  locally, then syncs them when the connection returns.
* Visitors: people from outside the company register at the kiosk
  (company, name, contact email, host, privacy notice), take one of the
  reusable visitor badges kept next to the kiosk and pass it again when they
  leave; the host gets a Discuss message, visits left open are closed at the
  kiosk's closing time and old visits are deleted after the retention.
* Tablet friendly home screen: pages of 21 names and a search pop up;
  kiosk language per kiosk.
""",
    # Odoo 18 fork of attendance_kiosks 19.0.1.1.0 (github.com/dan-cliff/system,
    # commit 3ea4379, LGPL-3), without the Learning capabilities
    'author': "Cliff's Country Crafts",
    'depends': ['hr_attendance'],
    'data': [
        'security/attendance_kiosk_security.xml',
        'security/ir.model.access.csv',
        'data/ir_cron_data.xml',
        'data/attendance_kiosk_questionnaire_data.xml',
        'views/attendance_kiosk_rule_views.xml',
        'views/attendance_kiosk_questionnaire_views.xml',
        'views/attendance_kiosk_response_views.xml',
        'views/attendance_kiosk_views.xml',
        'views/hr_attendance_views.xml',
        'views/attendance_alert_views.xml',
        'views/attendance_kiosk_visitor_views.xml',
        'views/attendance_kiosk_menus.xml',
        'views/attendance_kiosk_templates.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
