import traceback as _tb
try:
    # Run with: odoo shell -c /etc/odoo/hrtest.conf -d hrtest < generate.py
    # Fictitious data: 20 employees, attendances 2026-09-14 .. 2026-12-11.
    import random
    import secrets
    import time as _time
    from datetime import date, datetime, time, timedelta

    import pytz
    from freezegun import freeze_time

    random.seed(20261212)
    # The real server cron would close simulated attendances with today's date
    REAL_CRON = env.ref("hr_attendance.hr_attendance_check_out_cron")
    REAL_CRON.active = False
    env.cr.commit()
    TZ = pytz.timezone("Europe/Rome")
    START, END = date(2026, 9, 14), date(2026, 12, 11)
    HOLIDAYS = {date(2026, 12, 8): "Immacolata Concezione"}
    CRON_OUTAGE = date(2026, 10, 15)  # night without automatic check-out
    KIOSK = {"mode": "kiosk"}
    LOG = []


    def utc(d, hours):
        """Local Rome date + float hours -> naive UTC datetime."""
        local = TZ.localize(datetime.combine(d, time.min) + timedelta(hours=hours))
        return local.astimezone(pytz.utc).replace(tzinfo=None)


    def jitter(minutes_mu, minutes_sd, lo, hi):
        return max(lo, min(hi, random.gauss(minutes_mu, minutes_sd))) / 60.0


    # -----------------------------------------------------------------------------
    # Company, user, settings
    # -----------------------------------------------------------------------------
    company = env.ref("base.main_company")
    italy = env.ref("base.it")
    company.write({
        "name": "Officine Demo S.r.l.",
        "country_id": italy.id,
        "city": "Bologna",
        "auto_check_out": True,
        "auto_check_out_tolerance": 1,
        "overtime_company_threshold": 5,
        "overtime_employee_threshold": 5,
        "attendance_overtime_validation": "by_manager",
        "hr_attendance_display_overtime": True,
        "attendance_overtime_step": 15,
        "attendance_lateness_step": 10,
    })
    company.partner_id.lang = "it_IT"

    admin = env.ref("base.user_admin")
    admin.write({"password": secrets.token_urlsafe(24), "lang": "it_IT", "tz": "Europe/Rome"})
    env.ref("base.partner_root").lang = "it_IT"

    group_ids = [env.ref(x).id for x in (
        "base.group_user", "base.group_system", "hr.group_hr_manager",
        "hr_attendance.group_hr_attendance_manager", "hr_holidays.group_hr_holidays_manager",
    )]
    hr_user = env["res.users"].create({
        "name": "Responsabile HR",
        "login": "hrodoo",
        "password": "hrodoo",
        "email": "hrodoo@example.com",
        "lang": "it_IT",
        "tz": "Europe/Rome",
        "company_id": company.id,
        "company_ids": [(6, 0, company.ids)],
        "groups_id": [(6, 0, group_ids)],
    })

    # -----------------------------------------------------------------------------
    # Working schedules
    # -----------------------------------------------------------------------------
    def calendar(name, lines, **extra):
        att = []
        for day in "01234":
            for label, hf, ht, period in lines:
                att.append((0, 0, {"name": label, "dayofweek": day, "hour_from": hf,
                                   "hour_to": ht, "day_period": period}))
        return env["resource.calendar"].create(dict(
            name=name, tz="Europe/Rome", company_id=company.id,
            attendance_ids=[(5, 0, 0)] + att, **extra))

    cal_std = calendar("Standard 40 ore (8-12 / 13-17)", [
        ("Mattina", 8, 12, "morning"), ("Pausa pranzo", 12, 13, "lunch"), ("Pomeriggio", 13, 17, "afternoon")])
    cal_pt = calendar("Part-time 20 ore (8:30-12:30)", [("Mattina", 8.5, 12.5, "morning")])
    cal_am = calendar("Turno mattina (6-14)", [("Turno", 6, 14, "morning")])
    cal_pm = calendar("Turno pomeriggio (14-22)", [("Turno", 14, 22, "afternoon")])
    cal_flex = env["resource.calendar"].create({
        "name": "Flessibile 40 ore", "tz": "Europe/Rome", "company_id": company.id,
        "flexible_hours": True, "hours_per_day": 8, "full_time_required_hours": 40,
    })
    company.resource_calendar_id = cal_std
    BLOCKS = {  # local float hours per working day
        cal_std.id: [(8, 12), (13, 17)],
        cal_pt.id: [(8.5, 12.5)],
        cal_am.id: [(6, 14)],
        cal_pm.id: [(14, 22)],
    }
    for d, name in HOLIDAYS.items():
        env["resource.calendar.leaves"].create({
            "name": name, "company_id": company.id, "calendar_id": False, "time_type": "leave",
            "date_from": utc(d, 0), "date_to": utc(d, 23.99),
        })

    # -----------------------------------------------------------------------------
    # Departments and employees (fictitious)
    # -----------------------------------------------------------------------------
    dept = {n: env["hr.department"].create({"name": n, "company_id": company.id})
            for n in ("Produzione", "Magazzino", "Amministrazione", "Commerciale", "Qualità")}

    PEOPLE = [
        # name, department, job, calendar, profile
        ("Marco Bianchi", "Produzione", "Capo reparto", cal_std, "puntuale"),
        ("Luca Rossi", "Produzione", "Operaio specializzato", cal_std, "straordinari"),
        ("Giulia Ferrari", "Produzione", "Operaia", cal_std, "distratto"),
        ("Andrea Esposito", "Produzione", "Operaio", cal_std, "ritardatario"),
        ("Paolo Romano", "Produzione", "Operatore turno mattina", cal_am, "puntuale"),
        ("Sara Colombo", "Produzione", "Operatrice turno mattina", cal_am, "distratto"),
        ("Davide Ricci", "Produzione", "Operatore turno pomeriggio", cal_pm, "straordinari"),
        ("Elena Marino", "Produzione", "Operatrice turno pomeriggio", cal_pm, "puntuale"),
        ("Stefano Greco", "Magazzino", "Responsabile magazzino", cal_std, "straordinari"),
        ("Chiara Bruno", "Magazzino", "Magazziniera", cal_std, "ritardatario"),
        ("Matteo Gallo", "Magazzino", "Carrellista", cal_std, "distratto"),
        ("Francesca Conti", "Magazzino", "Addetta spedizioni", cal_std, "puntuale"),
        ("Roberto De Luca", "Amministrazione", "Responsabile amministrativo", cal_std, "puntuale"),
        ("Valentina Mancini", "Amministrazione", "Contabile", cal_std, "ritardatario"),
        ("Simone Costa", "Amministrazione", "Impiegato part-time", cal_pt, "puntuale"),
        ("Martina Giordano", "Amministrazione", "Impiegata part-time", cal_pt, "distratto"),
        ("Alessandro Rizzo", "Commerciale", "Responsabile commerciale", cal_flex, "flessibile"),
        ("Federica Lombardi", "Commerciale", "Commerciale", cal_std, "straordinari"),
        ("Giorgio Moretti", "Commerciale", "Assistente commerciale", cal_std, "puntuale"),
        ("Laura Barbieri", "Qualità", "Responsabile qualità", cal_std, "ritardatario"),
    ]
    employees, profile, heads = [], {}, {}
    for i, (name, dname, job, cal, prof) in enumerate(PEOPLE, start=1):
        emp = env["hr.employee"].create({
            "name": name,
            "company_id": company.id,
            "department_id": dept[dname].id,
            "job_title": job,
            "resource_calendar_id": cal.id,
            "tz": "Europe/Rome",
            "work_email": name.lower().replace(" ", ".").replace("'", "") + "@example.com",
            "pin": str(1000 + i),
            "barcode": str(2026000 + i),
            "attendance_manager_id": hr_user.id,
            "parent_id": heads.get(dname, env["hr.employee"]).id,
        })
        heads.setdefault(dname, emp)
        if dept[dname].manager_id.id is False or not dept[dname].manager_id:
            dept[dname].manager_id = emp
        employees.append(emp)
        profile[emp.id] = prof
    env.cr.commit()
    print("employees", len(employees))

    # -----------------------------------------------------------------------------
    # Time off: Ferie (days), Permesso ROL (hours), Malattia (days)
    # -----------------------------------------------------------------------------
    LT = env["hr.leave.type"]
    ferie = LT.create({"name": "Ferie", "requires_allocation": "yes", "request_unit": "day",
                       "leave_validation_type": "hr", "allocation_validation_type": "hr",
                       "time_type": "leave", "company_id": company.id, "color": 4})
    rol = LT.create({"name": "Permesso ROL", "requires_allocation": "yes", "request_unit": "hour",
                     "leave_validation_type": "hr", "allocation_validation_type": "hr",
                     "time_type": "leave", "company_id": company.id, "color": 10})
    malattia = env.ref("hr_holidays.holiday_status_sl")
    for emp in employees:
        for ltype, days in ((ferie, 26), (rol, 9)):  # ROL: 72 hours
            alloc = env["hr.leave.allocation"].create({
                "name": f"{ltype.name} 2026", "holiday_status_id": ltype.id, "employee_id": emp.id,
                "number_of_days": days, "allocation_type": "regular", "date_from": date(2026, 1, 1),
            })
            alloc.action_approve()
            if alloc.state != "validate":
                alloc.action_validate()

    workdays = [START + timedelta(days=k) for k in range((END - START).days + 1)]
    workdays = [d for d in workdays if d.weekday() < 5 and d not in HOLIDAYS]
    full_day_off = {emp.id: {} for emp in employees}   # date -> leave type name
    hour_off = {emp.id: {} for emp in employees}       # date -> (from, to)


    def approve(leave):
        leave.action_approve()
        if leave.state != "validate":
            leave.action_validate()


    def add_days(emp, ltype, first, n):
        days = [d for d in workdays if d >= first][:n]
        if not days or any(d in full_day_off[emp.id] or d in hour_off[emp.id] for d in days):
            return
        leave = env["hr.leave"].create({
            "holiday_status_id": ltype.id, "employee_id": emp.id,
            "request_date_from": days[0], "request_date_to": days[-1],
            "name": ltype.name,
        })
        approve(leave)
        cur = days[0]
        while cur <= days[-1]:
            full_day_off[emp.id][cur] = ltype.name
            cur += timedelta(days=1)


    for emp in employees:
        # one week of holidays for some, single days for others
        if random.random() < 0.45:
            add_days(emp, ferie, random.choice(workdays[5:-10]), random.randint(3, 5))
        for _i in range(random.randint(1, 3)):
            add_days(emp, ferie, random.choice(workdays), 1)
        if random.random() < 0.35:
            add_days(emp, malattia, random.choice(workdays), random.randint(1, 3))
        # hourly permits, only on fixed schedules
        if emp.resource_calendar_id.id in BLOCKS:
            blocks = BLOCKS[emp.resource_calendar_id.id]
            for _i in range(random.randint(1, 3)):
                d = random.choice(workdays)
                if d in full_day_off[emp.id] or d in hour_off[emp.id]:
                    continue
                hours = random.choice([1, 2, 2, 3])
                if random.random() < 0.5:  # late arrival
                    hf, ht = blocks[0][0], blocks[0][0] + hours
                else:  # early departure
                    hf, ht = blocks[-1][1] - hours, blocks[-1][1]
                leave = env["hr.leave"].create({
                    "holiday_status_id": rol.id, "employee_id": emp.id,
                    "request_date_from": d, "request_date_to": d,
                    "request_unit_hours": True, "request_hour_from": hf, "request_hour_to": ht,
                    "name": "Permesso",
                })
                approve(leave)
                hour_off[emp.id][d] = (hf, ht)
    env.cr.commit()
    print("leaves", env["hr.leave"].search_count([]))

    # -----------------------------------------------------------------------------
    # Badges
    # -----------------------------------------------------------------------------
    ANOMALY_RATE = {"puntuale": 0.015, "ritardatario": 0.03, "straordinari": 0.025,
                    "distratto": 0.09, "flessibile": 0.02}
    forced = {  # make sure every case shows up at least once
        (date(2026, 10, 15), employees[2].id): "forgot_evening_out",   # cron outage night
        (date(2026, 10, 15), employees[10].id): "forgot_afternoon_in",
        (date(2026, 10, 15), employees[5].id): "forgot_evening_out",
    }


    def day_badges(emp, d):
        """List of local float hours at which the employee badges on day d."""
        prof = profile[emp.id]
        cal_id = emp.resource_calendar_id.id
        if prof == "flessibile":
            start = 8.5 + random.random()
            lunch = start + 3.5 + random.random()
            back = lunch + 0.75 + random.random() * 0.5
            end = back + (8 - (lunch - start)) + random.uniform(-0.3, 0.8)
            return [start, lunch, back, end], None
        blocks = [list(b) for b in BLOCKS[cal_id]]
        if d in hour_off[emp.id]:
            hf, ht = hour_off[emp.id][d]
            if hf <= blocks[0][0]:
                blocks[0][0] = ht
            else:
                blocks[-1][1] = hf
        times = []
        for idx, (bs, be) in enumerate(blocks):
            if idx == 0:
                if prof == "ritardatario" and random.random() < 0.3:
                    t_in = bs + jitter(12, 8, 1, 35)
                else:
                    t_in = bs + jitter(-7, 5, -20, 2)
            else:
                if prof == "ritardatario" and random.random() < 0.25:
                    t_in = bs + jitter(9, 6, 1, 25)
                else:
                    t_in = bs + jitter(-2, 3, -10, 4)
            if idx == len(blocks) - 1:
                if prof == "straordinari" and random.random() < 0.35:
                    t_out = be + jitter(70, 30, 20, 140)
                elif random.random() < 0.08:
                    t_out = be + jitter(-15, 5, -25, -6)  # leaves a bit early
                else:
                    t_out = be + jitter(5, 4, 0, 14)
            else:
                t_out = be + jitter(2, 2, 0, 6)
            times += [t_in, t_out]
        anomaly = forced.get((d, emp.id))
        if not anomaly and random.random() < ANOMALY_RATE[prof]:
            options = ["forgot_evening_out", "forgot_morning_in", "double_badge"]
            if len(times) == 4:
                options += ["forgot_break_out_rebadge"] * 3 + ["forgot_break_out_norebadge",
                                                                "forgot_afternoon_in"]
            anomaly = random.choice(options)
        if anomaly == "forgot_evening_out":
            times = times[:-1]
        elif anomaly == "forgot_morning_in":
            times = times[1:]
        elif anomaly == "double_badge":
            times = [times[0], times[0] + random.uniform(3, 12) / 3600] + times[1:]
        elif anomaly == "forgot_break_out_rebadge":
            times = [times[0], times[2], times[2] + random.uniform(10, 40) / 3600, times[3]]
        elif anomaly == "forgot_break_out_norebadge":
            times = [times[0], times[3]]
        elif anomaly == "forgot_afternoon_in":
            times = [times[0], times[1], times[3]]
        return times, anomaly


    def saturday_badges(emp):
        if profile[emp.id] == "straordinari" and emp.resource_calendar_id == cal_std and random.random() < 0.3:
            return [8 + jitter(-3, 4, -10, 5), 12 + jitter(5, 10, -5, 30)]
        return []


    Attendance = env["hr.attendance"]
    t0 = _time.time()
    d = START
    while d <= END:
        events = []
        for emp in employees:
            if d.weekday() == 5:
                times, anomaly = saturday_badges(emp), None
            elif d.weekday() == 6 or d in HOLIDAYS:
                times, anomaly = [], None
                if d in HOLIDAYS and emp == employees[6]:
                    times = [14 + jitter(-5, 3, -10, 0), 18 + jitter(0, 5, 0, 10)]  # works on the holiday
            elif d in full_day_off[emp.id]:
                times, anomaly = [], None
            else:
                times, anomaly = day_badges(emp, d)
            if anomaly:
                LOG.append((d, emp.name, anomaly))
            for h in times:
                events.append((utc(d, h).replace(microsecond=0), emp))
        # The server cron runs every 4 hours; one night it does not run
        for h in (0.5, 4.5, 8.5, 12.5, 16.5, 20.5):
            outage = (d == CRON_OUTAGE and h == 20.5) or (
                d == CRON_OUTAGE + timedelta(days=1) and h in (0.5, 4.5))
            if not outage:
                events.append((utc(d, h), None))
        events.sort(key=lambda e: (e[0], e[1] is not None))
        for when, emp in events:
            with freeze_time(when):
                if emp is None:
                    Attendance._cron_auto_check_out()
                else:
                    emp._attendance_action_change(KIOSK)
        env.cr.commit()
        print(d, len(events), "badges", round(_time.time() - t0), "s", flush=True)
        d += timedelta(days=1)

    # -----------------------------------------------------------------------------
    # The manager already handled September and most of October
    # -----------------------------------------------------------------------------
    old = Attendance.search([("check_in", "<", utc(date(2026, 10, 25), 0))])
    old.filtered("anomaly_to_check").filtered(lambda a: a.check_in < utc(date(2026, 10, 1), 0)).action_mark_anomaly_checked()
    to_approve = old.filtered(lambda a: a.overtime_status == "to_approve" and a.overtime_hours != 0 and not a.anomaly_to_check)
    refuse = to_approve.filtered(lambda a: 0 < a.overtime_hours < 0.3)[:5]
    refuse.action_refuse_overtime()
    (to_approve - refuse).action_approve_overtime()
    env.cr.commit()

    REAL_CRON.active = True
    env.cr.commit()
    print("SUMMARY attendances", Attendance.search_count([]))
    for key in ("break_fixed", "double_badge", "auto_shift_end", "auto_standard",
                "missing_check_in", "no_shift", "next_day", "late_check_out"):
        print("SUMMARY anomaly", key, Attendance.search_count([("anomaly_type", "=", key)]),
              "to check", Attendance.search_count([("anomaly_type", "=", key), ("anomaly_to_check", "=", True)]))
    print("SUMMARY open", Attendance.search_count([("check_out", "=", False)]))
    print("SUMMARY overtime to approve", Attendance.search_count([("overtime_status", "=", "to_approve"), ("overtime_hours", "!=", 0)]))
    print("SUMMARY activities", env["mail.activity"].search_count([("res_model", "=", "hr.attendance")]))
    print("SUMMARY injected", len(LOG))
    for row in LOG:
        print("INJECTED", row[0], row[1], row[2])
except BaseException:
    print('GENERATOR FAIL', _tb.format_exc(), flush=True)
    env.cr.rollback()
