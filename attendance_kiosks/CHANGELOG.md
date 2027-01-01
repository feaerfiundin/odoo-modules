# Changelog

All notable changes to this module. Versions follow the manifest.

## [Unreleased]

First Odoo 18 version, forked from `attendance_kiosks` 19.0.1.1.0
(github.com/dan-cliff/system, commit `3ea4379`, LGPL-3).

### Added

- Visitors (18.0.1.2.0): people from outside the company register at the kiosk (company,
  name, contact email, host, privacy notice) with one of the reusable visitor badges
  kept next to the kiosk, and pass it again when they leave. The host gets a Discuss
  message; visits left open are closed at the kiosk's closing time as _Exit Not
  Recorded_ and the host is told; visits are deleted after the retention (12 months by
  default). New menu _Kiosks > Visitors_, _Visitors_ tab on the kiosk, printable visitor
  badges, new scheduled action _Attendance Kiosks: Close and Delete Visits_. A visitor
  still inside can leave also after visitors are turned off or their badge is archived.
  **Change of behaviour**: an employee _Badge ID_ cannot be the code of a visitor badge
  of the company.
- Visits and visitor badges are two files, one per model (`attendance_kiosk_visit.py`,
  `attendance_kiosk_visitor_badge.py`); the visitor settings of the kiosk are in
  `attendance_kiosk_visitor_settings.py`; sign in and sign out are in
  `attendance_kiosk_signing.py` and the data for the kiosk script in
  `attendance_kiosk_payload.py` (same model, from 1100 to about 550 lines); unused
  imports removed.
- Every file within about 500 lines, one part of the module per file: the kiosk model is
  also split into `attendance_kiosk_eligibility.py` and `attendance_kiosk_time.py`; the
  routes into `kiosk_app.py`, `attendance_kiosk_main.py` and `kiosk_visitor.py`, with
  their helpers in `kiosk_http.py`; the helpers of the models are in `kiosk_tools.py`
  (it replaces `odoobot_chat.py`); the kiosk script into eight files loaded in order
  (`KIOSK_SCRIPTS`), with the service worker cache renamed so tablets fetch them.
- The "attendance administrators only" check is one function (`_check_attendance_admin`)
  and the group one constant; the kiosk script checks the screen shown with one function
  (`isShown`).
- Kiosk language (_Language_ field): the kiosk page, the texts of its script and the
  server messages follow it.
- Italian translation (`i18n/it.po`).
- _Managers_ on the kiosk: the attendance officers responsible for it.
- Questionnaire name, introduction and refusal message are translatable, like questions
  and choices.
- Home screen for tablets: pages of 21 names (three rows of seven) turned with arrows or
  a swipe, and a search pop up opened by the lens.
- PIN and employee screens in two columns on landscape tablets.
- Version tag on the kiosk CSS and JS links, so tablets reload them after an update.
- README and this changelog.

### Changed

- The Discuss chat with OdooBot used by alerts and visitors, and the "next time of day"
  used by the automatic sign out and the visitor closing time, are shared functions.
- Ported to Odoo 18: `_sql_constraints`, `groups_id`, menus of the 18 Attendances app,
  no `in_location` on attendances.
- The "scan your badge" bar is gone from the home screen; scanners and the camera button
  still work.
- The kiosk page is split into two templates (`kiosk_app` and `kiosk_app_content`),
  because Odoo does not translate a template that starts with `<!DOCTYPE>`.
- Refactoring without changes of behaviour: one helper for the kiosk timezone, one for
  the employee data of the identification and action answers; the roster's server time
  uses the same format function as the rest; the "is this employee listed by the kiosk"
  check, the attendance values of a sign in and the offline correction of an automatic
  sign out are methods of their own; the kiosk script builds the welcome and goodbye
  results in one place.

### Removed

- Learning capabilities (required courses on kiosks and rules, expiry warnings) and the
  dependency on `learning_management`; the kiosk script no longer checks the expiry of
  capabilities.
- `_kiosk_format_time`, not used.

### Fixed

- "requirements not met" and the connection indicator of the kiosk page were shown in
  English after the OCA clean up (a term inside an f-string, an attribute reorder); both
  are translated again (c6896d4).

- A sign in or sign out refused by Odoo (e.g. overlapping attendances) came back as a
  server error, which the kiosk script took for a lost connection ("the kiosk is
  offline", or a queued offline event); now the kiosk shows the reason.
- Alert messages showed the event (e.g. "first sign in today") in English whatever the
  language.

### Security

- _Allow Offline Use_ is off by default. With it on, anyone with the kiosk URL can
  download the roster with the badge IDs and PINs hashed with a salt that is downloaded
  too, so short PINs can be recovered. **Change of behaviour**: kiosks that must work
  without a connection need it turned on again.
- Badge identification looks only among the employees the kiosk lists (its "Who Can Sign
  In" filter) and only in the kiosk's company: before, any badge of any company was
  recognised and showed the employee's name. **Change of behaviour**: employees outside
  the filter can no longer sign out at this kiosk with their badge.
- Offline sync accepts only events of the employees the kiosk lists: before, anyone with
  the kiosk URL could record attendances for any employee id.
- Alerts of attendance officers who are not administrators: every condition must name
  sites, all of them work locations of kiosks where the officer is among the _Managers_,
  and the channels must be ones the officer is a member of. Before, an officer could
  watch any site and post to any channel. **Change of behaviour**: officers need to be
  added to the kiosks' Managers.
- Offline sync no longer sends the text of unexpected errors back to the device: it is
  in the server log.
- _Regenerate URL_ is refused to non-administrators also when called by RPC (the button
  was only hidden, and the method writes as superuser).
- Questionnaire answers: administrators see all, attendance officers only those of the
  kiosks where they are among the _Managers_; answer lines get the multi-company rule.
  **Change of behaviour**: officers saw every answer.
- Wrong PINs are counted in the database (`attendance.kiosk.attempt`), not in the memory
  of each worker process; ten unknown badges in five minutes lock badge reading at the
  kiosk for the rest of the window. **Change of behaviour**: after such an attack, real
  badges also wait a few minutes.
- Identification tickets are used once and carry a random nonce. **Change of
  behaviour**: the same identification can no longer sign in and then out.
- Without offline use the device keeps no copy of the names and no photos.
- Visitors: at most 12 registrations an hour per kiosk; visitor badge codes and _Print
  Visitor Badges_ only for attendance administrators; attendance officers only read
  visits and record exits. **Change of behaviour** for officers.
- Kiosk requests longer than 2 MB are refused (they were read whole).

### Upgrade

- 18.0.1.2.1: no functional change; the kiosk model is now built from abstract mixins,
  so the module must be updated (`-u attendance_kiosks`) together with the new code.
