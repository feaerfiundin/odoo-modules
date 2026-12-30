from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestBalanceAdjustment(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = date(2026, 12, 31)
        cls.officer = new_test_user(cls.env, "hrba_officer",
                                    groups="base.group_user,hr_holidays.group_hr_holidays_user")
        cls.boss = new_test_user(cls.env, "hrba_boss", groups="base.group_user")
        cls.worker = new_test_user(cls.env, "hrba_worker", groups="base.group_user")
        cls.other = new_test_user(cls.env, "hrba_other", groups="base.group_user")
        Employee = cls.env["hr.employee"]
        cls.boss_emp = Employee.create({"name": "Capo", "user_id": cls.boss.id})
        cls.emp = Employee.create({"name": "Operaio", "user_id": cls.worker.id,
                                   "parent_id": cls.boss_emp.id, "leave_manager_id": cls.boss.id})
        cls.other_emp = Employee.create({"name": "Altro", "user_id": cls.other.id})
        LeaveType = cls.env["hr.leave.type"]
        cls.ferie = LeaveType.create({"name": "Ferie T", "requires_allocation": "yes",
                                      "request_unit": "day", "leave_validation_type": "hr"})
        cls.rol = LeaveType.create({"name": "ROL T", "requires_allocation": "yes",
                                    "request_unit": "hour", "leave_validation_type": "hr"})
        cls.Adj = cls.env["hr.leave.balance.adjustment"]

    def _balance(self, leave_type, employee=None):
        return self.Adj._current_balance(employee or self.emp, "leave", leave_type, self.today)

    def _reg(self, user, *args, **kw):
        kw.setdefault("date", self.today)
        return self.Adj.with_user(user)._apply_adjustment(
            self.env["hr.employee"].with_user(user).browse((kw.pop("employee", None) or self.emp).id),
            *args, **kw)

    def test_set_add_and_history(self):
        rec = self._reg(self.officer, "leave", 10, "saldo iniziale", mode="set", leave_type=self.ferie)
        self.assertEqual(self._balance(self.ferie), 10)
        self.assertEqual((rec.balance_before, rec.quantity, rec.balance_after), (0, 10, 10))
        alloc = rec.allocation_ids
        self.assertEqual(alloc.state, "validate")
        self.assertTrue(alloc.balance_managed)
        self._reg(self.officer, "leave", -2.5, "rettifica", leave_type=self.ferie)
        self.assertEqual(self._balance(self.ferie), 7.5)
        self._reg(self.officer, "leave", 20, "ROL iniziali", mode="set", leave_type=self.rol)
        self._reg(self.officer, "leave", -4, "ROL usati prima", leave_type=self.rol)
        self.assertAlmostEqual(self._balance(self.rol), 16)
        with self.assertRaises(UserError):
            self._reg(self.officer, "leave", 16, "nessuna variazione", mode="set", leave_type=self.rol)
        with self.assertRaises(UserError):
            self._reg(self.officer, "leave", -50, "troppo", leave_type=self.rol)
        self.assertEqual(len(self.Adj.search([("employee_id", "=", self.emp.id)])), 4)

    def test_expiring_quota_consumed_first(self):
        self._reg(self.officer, "leave", 5, "anno in corso", leave_type=self.ferie)
        exp = self._reg(self.officer, "leave", 3, "anni precedenti", leave_type=self.ferie,
                        date_to=date(2027, 6, 30))
        self.assertEqual(self._balance(self.ferie), 8)
        red = self._reg(self.officer, "leave", -2, "rettifica", leave_type=self.ferie)
        self.assertEqual(red.allocation_ids, exp.allocation_ids)
        self.assertEqual(exp.allocation_ids.number_of_days, 1)

    def test_reduce_with_taken_leaves(self):
        self._reg(self.officer, "leave", 10, "saldo", mode="set", leave_type=self.ferie)
        leave = self.env["hr.leave"].create({
            "employee_id": self.emp.id, "holiday_status_id": self.ferie.id,
            "request_date_from": date(2027, 1, 4), "request_date_to": date(2027, 1, 5)})
        leave.sudo().action_validate()
        self.assertEqual(self._balance(self.ferie), 8)
        self._reg(self.officer, "leave", 5, "allineamento cedolino", mode="set", leave_type=self.ferie)
        self.assertEqual(self._balance(self.ferie), 5)
        with self.assertRaises(UserError):
            self._reg(self.officer, "leave", -6, "troppo", leave_type=self.ferie)

    def test_overtime_bank(self):
        rec = self._reg(self.officer, "overtime", 14, "banca ore iniziale", mode="set")
        self.assertEqual(self.emp.sudo().total_overtime, 14)
        self.assertTrue(rec.overtime_id.adjustment)
        self._reg(self.officer, "overtime", -6, "ore pagate")
        self.assertEqual(self.emp.sudo().total_overtime, 8)

    def test_access_rights(self):
        self._reg(self.officer, "leave", 10, "saldo", mode="set", leave_type=self.ferie)
        # il dipendente vede i propri saldi ma non li modifica
        mine = self.env["hr.employee.public"].with_user(self.worker).browse(self.emp.id)
        self.assertTrue(mine.leave_balance_visible)
        self.assertFalse(mine.leave_balance_can_edit)
        self.assertIn("Ferie T", mine.leave_balance_html)
        self.assertEqual(len(mine.leave_balance_adjustment_ids), 1)
        with self.assertRaises(AccessError):
            self._reg(self.worker, "leave", 5, "furbo", leave_type=self.ferie)
        with self.assertRaises(AccessError):
            mine.action_leave_balance_adjust()
        # non vede quelli dei colleghi
        theirs = self.env["hr.employee.public"].with_user(self.other).browse(self.emp.id)
        self.assertFalse(theirs.leave_balance_visible)
        self.assertFalse(self.Adj.with_user(self.other).search([("employee_id", "=", self.emp.id)]))
        # il responsabile (senza diritti sul personale) modifica dalla scheda pubblica
        boss_view = self.env["hr.employee.public"].with_user(self.boss).browse(self.emp.id)
        self.assertTrue(boss_view.leave_balance_can_edit)
        action = boss_view.action_leave_balance_adjust()
        wiz_form = Form(self.env[action["res_model"]].with_user(self.boss).with_context(action["context"]))
        wiz_form.leave_type_id = self.ferie
        wiz_form.mode = "add"
        wiz_form.quantity = 2
        wiz_form.date = self.today
        wiz_form.reason = "accordo"
        self.assertEqual(wiz_form.current_balance, 10)
        self.assertEqual(wiz_form.new_balance, 12)
        wiz_form.save().action_confirm()
        self.assertEqual(self._balance(self.ferie), 12)
        # unità diversa da quella del saldo: 1 giorno di ROL = ore giornaliere
        hpd = self.emp._get_hours_per_day(self.today)
        wiz_form = Form(self.env[action["res_model"]].with_user(self.boss).with_context(action["context"]))
        wiz_form.leave_type_id = self.rol
        self.assertEqual(wiz_form.input_unit, "hour")
        wiz_form.mode = "add"
        wiz_form.input_unit = "day"
        wiz_form.quantity = 1
        wiz_form.date = self.today
        wiz_form.reason = "giornata di permesso"
        self.assertAlmostEqual(wiz_form.new_balance, hpd)
        wiz_form.save().action_confirm()
        self.assertAlmostEqual(self._balance(self.rol), hpd)
        last = self.Adj.search([("leave_type_id", "=", self.rol.id)], limit=1)
        self.assertEqual(last.entered, "1 giorno")
        # ore su un saldo in giorni
        wiz_form = Form(self.env[action["res_model"]].with_user(self.boss).with_context(action["context"]))
        wiz_form.leave_type_id = self.ferie
        self.assertEqual(wiz_form.input_unit, "day")
        wiz_form.mode = "add"
        wiz_form.input_unit = "hour"
        wiz_form.quantity = hpd / 2
        wiz_form.date = self.today
        wiz_form.reason = "mezza giornata"
        wiz_form.save().action_confirm()
        self.assertAlmostEqual(self._balance(self.ferie), 12.5)
        # 1 ora su un saldo in giorni: nessun arrotondamento a 2 decimali
        wiz_form = Form(self.env[action["res_model"]].with_user(self.boss).with_context(action["context"]))
        wiz_form.leave_type_id = self.ferie
        wiz_form.mode = "add"
        wiz_form.input_unit = "hour"
        wiz_form.quantity = 1
        wiz_form.date = self.today
        wiz_form.reason = "un'ora"
        wiz_form.save().action_confirm()
        # (Odoo mostra i saldi a 2 decimali: si verifica l'allocazione salvata)
        allocations = self.env["hr.leave.allocation"].search([
            ("employee_id", "=", self.emp.id), ("holiday_status_id", "=", self.ferie.id),
            ("state", "=", "validate")])
        self.assertAlmostEqual(sum(allocations.mapped("number_of_days")), 12.5 + 1 / hpd, places=6)
        # ma non quelli di chi non gestisce
        with self.assertRaises(AccessError):
            self._reg(self.boss, "leave", 1, "no", leave_type=self.ferie, employee=self.other_emp)


@tagged("post_install", "-at_install")
class TestDeductionFactorAndOvertimeBank(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = date(2026, 12, 31)
        cls.emp = cls.env["hr.employee"].create({"name": "Coeff"})
        cls.paid = cls.env["hr.employee"].create({"name": "Pagato", "overtime_bank": False})
        LeaveType = cls.env["hr.leave.type"]
        cls.ferie = LeaveType.create({"name": "Ferie 1,2", "requires_allocation": "yes",
                                      "request_unit": "day", "leave_validation_type": "hr",
                                      "deduction_factor": 1.2})
        cls.recupero = LeaveType.create({"name": "Recupero 0,87", "requires_allocation": "no",
                                         "request_unit": "hour", "leave_validation_type": "hr",
                                         "overtime_deductible": True, "deduction_factor": 0.87})
        cls.Adj = cls.env["hr.leave.balance.adjustment"]

    def _leave(self, leave_type, d_from, d_to, employee=None):
        leave = self.env["hr.leave"].create({
            "employee_id": (employee or self.emp).id, "holiday_status_id": leave_type.id,
            "request_date_from": d_from, "request_date_to": d_to})
        leave.action_validate()
        return leave

    def test_factor_on_days(self):
        self.Adj._apply_adjustment(self.emp, "leave", 10, "saldo", mode="set",
                                   leave_type=self.ferie, date=self.today)
        one = self._leave(self.ferie, date(2027, 1, 4), date(2027, 1, 4))
        self.assertAlmostEqual(one.number_of_days, 1.2)
        self.assertIn("× 1,2", one.deduction_note)
        week = self._leave(self.ferie, date(2027, 1, 11), date(2027, 1, 15))
        self.assertAlmostEqual(week.number_of_days, 6.0)
        balance = self.Adj._current_balance(self.emp, "leave", self.ferie, self.today)
        self.assertAlmostEqual(balance, 2.8)

    def test_factor_on_overtime_recovery(self):
        self.Adj._apply_adjustment(self.emp, "overtime", 10, "banca ore", mode="set", date=self.today)
        leave = self._leave(self.recupero, date(2027, 1, 4), date(2027, 1, 4))
        hours = self.emp._get_hours_per_day(date(2027, 1, 4))
        self.assertAlmostEqual(leave.number_of_hours, hours * 0.87, places=2)
        self.assertAlmostEqual(self.emp.total_overtime, 10 - hours * 0.87, places=2)

    def test_paid_overtime_not_banked(self):
        for employee in (self.emp, self.paid):
            self.env["hr.attendance"].create({
                "employee_id": employee.id,
                "check_in": "2026-12-28 06:00:00", "check_out": "2026-12-28 19:00:00"})
        self.assertGreater(self.emp.total_overtime, 0)
        self.assertEqual(self.paid.total_overtime, 0)
        self.Adj._apply_adjustment(self.paid, "overtime", 3, "accordo", date=self.today)
        self.assertEqual(self.paid.total_overtime, 3)
        self.assertIn("straordinari pagati", self.Adj._summary_html(self.paid))
        # attivando l'accumulo gli straordinari tornano nel saldo
        self.paid.overtime_bank = True
        self.assertGreater(self.paid.total_overtime, 3)
