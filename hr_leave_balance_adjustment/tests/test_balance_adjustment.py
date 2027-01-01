from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestBalanceAdjustment(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Shared data: an officer, a manager (direct manager and approver of the
                 worker), the worker, a colleague, a type in days and one in hours
        """
        super().setUpClass()
        cls.today = date(2026, 12, 31)
        cls.officer = new_test_user(
            cls.env,
            "hrba_officer",
            groups="base.group_user,hr_holidays.group_hr_holidays_user",
        )
        cls.boss = new_test_user(cls.env, "hrba_boss", groups="base.group_user")
        cls.worker = new_test_user(cls.env, "hrba_worker", groups="base.group_user")
        cls.other = new_test_user(cls.env, "hrba_other", groups="base.group_user")
        Employee = cls.env["hr.employee"]
        cls.boss_emp = Employee.create({"name": "Capo", "user_id": cls.boss.id})
        cls.emp = Employee.create(
            {
                "name": "Operaio",
                "user_id": cls.worker.id,
                "parent_id": cls.boss_emp.id,
                "leave_manager_id": cls.boss.id,
            }
        )
        cls.other_emp = Employee.create({"name": "Altro", "user_id": cls.other.id})
        LeaveType = cls.env["hr.leave.type"]
        cls.ferie = LeaveType.create(
            {
                "name": "Leave T",
                "requires_allocation": "yes",
                "request_unit": "day",
                "leave_validation_type": "hr",
            }
        )
        cls.rol = LeaveType.create(
            {
                "name": "ROL T",
                "requires_allocation": "yes",
                "request_unit": "hour",
                "leave_validation_type": "hr",
            }
        )
        cls.Adj = cls.env["hr.leave.balance.adjustment"]

    def _balance(self, leave_type, employee=None):
        """
        Summary: Balance of a type at the test date
        Parameters: leave_type - hr.leave.type
                    employee   - hr.employee, default the worker
        Return: Float
        """
        return self.Adj._current_balance(
            employee or self.emp, "leave", leave_type, self.today
        )

    def _wizard_form(self, user, context=None, **values):
        """
        Summary: Update Balance wizard, filled in as the user would. Values are set in
                 the given order; the date is the test date
        Parameters: user    - res.users filling in the wizard
                    context - wizard context, default the worker
                    values  - field values
        Return: Form
        """
        Wizard = self.env["hr.leave.balance.adjust.wizard"].with_user(user)
        form = Form(
            Wizard.with_context(**(context or {"default_employee_id": self.emp.id}))
        )
        form.date = self.today
        for name, value in values.items():
            setattr(form, name, value)
        return form

    def _reg(self, user, *args, **kw):
        """
        Summary: Record an entry as the user, at the test date by default
        Parameters: user - res.users recording it
                    args - arguments of _apply_adjustment after the employee
                    kw   - keyword arguments; employee defaults to the worker
        Return: The hr.leave.balance.adjustment
        """
        kw.setdefault("date", self.today)
        return self.Adj.with_user(user)._apply_adjustment(
            self.env["hr.employee"]
            .with_user(user)
            .browse((kw.pop("employee", None) or self.emp).id),
            *args,
            **kw,
        )

    def test_set_add_and_history(self):
        """
        Summary: "Set" and "add" entries change the balance and are kept in the history
                 with before and after
        """
        rec = self._reg(
            self.officer,
            "leave",
            10,
            "initial balance",
            mode="set",
            leave_type=self.ferie,
        )
        self.assertEqual(self._balance(self.ferie), 10)
        self.assertEqual(
            (rec.balance_before, rec.quantity, rec.balance_after), (0, 10, 10)
        )
        alloc = rec.allocation_ids
        self.assertEqual(alloc.state, "validate")
        self.assertTrue(alloc.balance_managed)
        self._reg(self.officer, "leave", -2.5, "rettifica", leave_type=self.ferie)
        self.assertEqual(self._balance(self.ferie), 7.5)
        self._reg(
            self.officer, "leave", 20, "ROL iniziali", mode="set", leave_type=self.rol
        )
        self._reg(self.officer, "leave", -4, "ROL used before", leave_type=self.rol)
        self.assertAlmostEqual(self._balance(self.rol), 16)
        with self.assertRaises(UserError):
            self._reg(
                self.officer, "leave", 16, "no change", mode="set", leave_type=self.rol
            )
        # beyond the balance: the rest goes into the negative balance
        neg = self._reg(self.officer, "leave", -50, "anticipo", leave_type=self.rol)
        self.assertAlmostEqual(self._balance(self.rol), -34)
        self.assertEqual(neg.balance_after, -34)
        negative = neg.allocation_ids.filtered(lambda a: a.number_of_days < 0)
        self.assertEqual(negative.name, "Negative balance")
        # an addition first brings the negative back to zero
        self._reg(self.officer, "leave", 40, "ROL maturati", leave_type=self.rol)
        self.assertAlmostEqual(self._balance(self.rol), 6)
        self.assertEqual(negative.state, "refuse")
        self.assertEqual(len(self.Adj.search([("employee_id", "=", self.emp.id)])), 6)

    def test_expiring_quota_consumed_first(self):
        """
        Summary: A reduction takes first from the allocation expiring first
        """
        self._reg(self.officer, "leave", 5, "current year", leave_type=self.ferie)
        exp = self._reg(
            self.officer,
            "leave",
            3,
            "previous years",
            leave_type=self.ferie,
            date_to=date(2027, 6, 30),
        )
        self.assertEqual(self._balance(self.ferie), 8)
        red = self._reg(self.officer, "leave", -2, "rettifica", leave_type=self.ferie)
        self.assertEqual(red.allocation_ids, exp.allocation_ids)
        self.assertEqual(exp.allocation_ids.number_of_days, 1)

    def test_summary_with_expiring_allocation(self):
        """
        Summary: The balance table is shown also with an allocation that expires
        """
        self._reg(
            self.officer,
            "leave",
            3,
            "previous years",
            leave_type=self.ferie,
            date_to=date(2027, 6, 30),
        )
        html = self.Adj._summary_html(self.emp)
        self.assertIn("Leave T", html)

    def test_own_balance_not_editable(self):
        """
        Summary: Neither a user who approves their own time off nor an officer can
                 change their own balances
        """
        # a user who approves their own time off cannot change their own balances
        self.boss_emp.leave_manager_id = self.boss
        with self.assertRaises(AccessError):
            self._reg(
                self.boss,
                "leave",
                5,
                "self",
                leave_type=self.ferie,
                employee=self.boss_emp,
            )
        self.officer.employee_id = self.env["hr.employee"].create(
            {"name": "Officer", "user_id": self.officer.id}
        )
        with self.assertRaises(AccessError):
            self._reg(
                self.officer,
                "leave",
                5,
                "self",
                leave_type=self.ferie,
                employee=self.officer.employee_id,
            )

    def test_officer_rule_other_company(self):
        """
        Summary: An officer does not see the entries of another company's employees
        """
        other_company = self.env["res.company"].create({"name": "LBA Rule Company"})
        foreign_emp = self.env["hr.employee"].create(
            {"name": "Foreign employee", "company_id": other_company.id}
        )
        self.Adj.sudo().create(
            {
                "employee_id": foreign_emp.id,
                "kind": "overtime",
                "date": self.today,
                "quantity": 1,
                "balance_before": 0,
                "reason": "x",
                "unit": "hour",
                "user_id": self.env.uid,
            }
        )
        self.assertFalse(
            self.Adj.with_user(self.officer).search(
                [("employee_id", "=", foreign_emp.id)]
            )
        )

    def test_reduce_with_taken_leaves(self):
        """
        Summary: A reduction never takes what has already been taken: the shortfall goes
                 into the negative balance
        """
        self._reg(
            self.officer, "leave", 10, "balance", mode="set", leave_type=self.ferie
        )
        leave = self.env["hr.leave"].create(
            {
                "employee_id": self.emp.id,
                "holiday_status_id": self.ferie.id,
                "request_date_from": date(2027, 1, 4),
                "request_date_to": date(2027, 1, 5),
            }
        )
        leave.sudo().action_validate()
        self.assertEqual(self._balance(self.ferie), 8)
        self._reg(
            self.officer,
            "leave",
            5,
            "payslip alignment",
            mode="set",
            leave_type=self.ferie,
        )
        self.assertEqual(self._balance(self.ferie), 5)
        # below zero with time off already taken: positive allocations stay above what
        # was taken
        self._reg(
            self.officer, "leave", -1.5, "negativo", mode="set", leave_type=self.ferie
        )
        self.assertEqual(self._balance(self.ferie), -1.5)
        positive = self.env["hr.leave.allocation"].search(
            [
                ("employee_id", "=", self.emp.id),
                ("holiday_status_id", "=", self.ferie.id),
                ("state", "=", "validate"),
                ("number_of_days", ">", 0),
            ]
        )
        self.assertEqual(sum(positive.mapped("number_of_days")), 2)

    def test_negative_initial_and_transfer(self):
        """
        Summary: Negative initial balance, then a transfer from the overtime bank that
                 clears it
        """
        # negative initial balance of compensatory time off, positive overtime bank
        self._reg(
            self.officer,
            "leave",
            -10,
            "initial balance",
            mode="set",
            leave_type=self.rol,
        )
        self.assertAlmostEqual(self._balance(self.rol), -10)
        self._reg(self.officer, "overtime", 12, "initial overtime bank", mode="set")
        # transfer "enough to clear the negative balance"
        wiz_form = self._wizard_form(
            self.officer,
            mode="transfer",
            kind="overtime",
            dest_kind="leave",
            dest_leave_type_id=self.rol,
            transfer_amount="cover",
            reason="cover compensatory time off",
        )
        self.assertAlmostEqual(wiz_form.quantity, 10)
        self.assertAlmostEqual(wiz_form.new_balance, 2)
        self.assertAlmostEqual(wiz_form.dest_new_balance, 0)
        wiz_form.save().action_confirm()
        self.assertAlmostEqual(self.emp.sudo().total_overtime, 2)
        self.assertAlmostEqual(self._balance(self.rol), 0)
        moves = self.Adj.search([("transfer_id", "!=", False)])
        self.assertEqual(len(moves), 2)
        self.assertEqual(moves[0].transfer_id, moves[1])
        self.assertEqual(set(moves.mapped("balance_name")), {"Overtime Bank", "ROL T"})
        # transfer of the whole balance, with a factor, to a balance in days
        wiz_form = self._wizard_form(
            self.officer,
            mode="transfer",
            kind="overtime",
            dest_kind="leave",
            dest_leave_type_id=self.ferie,
            transfer_amount="all",
            transfer_factor=0.5,
            reason="conversione",
        )
        self.assertAlmostEqual(wiz_form.quantity, 2)
        wiz_form.save().action_confirm()
        hpd = self.emp._get_hours_per_day(self.today)
        self.assertAlmostEqual(self.emp.sudo().total_overtime, 0)
        allocations = self.env["hr.leave.allocation"].search(
            [
                ("employee_id", "=", self.emp.id),
                ("holiday_status_id", "=", self.ferie.id),
                ("state", "=", "validate"),
            ]
        )
        self.assertAlmostEqual(
            sum(allocations.mapped("number_of_days")), 1 / hpd, places=6
        )
        # the overtime bank can go negative
        self._reg(self.officer, "overtime", -3, "anticipo")
        self.assertAlmostEqual(self.emp.sudo().total_overtime, -3)
        with self.assertRaises(UserError):
            self.Adj._apply_transfer(
                self.emp, ("leave", self.rol), ("leave", self.rol), 1, 1, "x"
            )

    def test_overtime_bank(self):
        """
        Summary: Entries on the overtime bank are extra hours adjustments
        """
        rec = self._reg(
            self.officer, "overtime", 14, "initial overtime bank", mode="set"
        )
        self.assertEqual(self.emp.sudo().total_overtime, 14)
        self.assertTrue(rec.overtime_id.adjustment)
        self._reg(self.officer, "overtime", -6, "paid hours")
        self.assertEqual(self.emp.sudo().total_overtime, 8)

    def test_employee_sees_only_own(self):
        """
        Summary: The employee sees their own balances but cannot change them, nor see
                 those of colleagues
        """
        self._reg(
            self.officer, "leave", 10, "balance", mode="set", leave_type=self.ferie
        )
        # the employee sees their own balances but cannot change them
        mine = self.env["hr.employee.public"].with_user(self.worker).browse(self.emp.id)
        self.assertTrue(mine.leave_balance_visible)
        self.assertFalse(mine.leave_balance_can_edit)
        self.assertIn("Leave T", mine.leave_balance_html)
        self.assertEqual(len(mine.leave_balance_adjustment_ids), 1)
        with self.assertRaises(AccessError):
            self._reg(self.worker, "leave", 5, "furbo", leave_type=self.ferie)
        with self.assertRaises(AccessError):
            mine.action_leave_balance_adjust()
        # nor see those of colleagues
        theirs = (
            self.env["hr.employee.public"].with_user(self.other).browse(self.emp.id)
        )
        self.assertFalse(theirs.leave_balance_visible)
        self.assertFalse(
            self.Adj.with_user(self.other).search([("employee_id", "=", self.emp.id)])
        )

    def _boss_action(self):
        """
        Summary: Update Balance action opened by the manager on the public employee form
        Return: Dict of the action
        """
        boss_view = (
            self.env["hr.employee.public"].with_user(self.boss).browse(self.emp.id)
        )
        self.assertTrue(boss_view.leave_balance_can_edit)
        action = boss_view.action_leave_balance_adjust()
        self.assertEqual(action["res_model"], "hr.leave.balance.adjust.wizard")
        return action

    def test_manager_edits_collaborator(self):
        """
        Summary: The manager, without HR rights, changes the balances of the employees
                 they manage and only those
        """
        self._reg(
            self.officer, "leave", 10, "balance", mode="set", leave_type=self.ferie
        )
        # the manager (without HR access rights) edits from the public employee form
        action = self._boss_action()
        wiz_form = self._wizard_form(
            self.boss,
            action["context"],
            leave_type_id=self.ferie,
            mode="add",
            quantity=2,
            reason="accordo",
        )
        self.assertEqual(wiz_form.current_balance, 10)
        self.assertEqual(wiz_form.new_balance, 12)
        wiz_form.save().action_confirm()
        self.assertEqual(self._balance(self.ferie), 12)
        # but not those of employees they do not manage
        with self.assertRaises(AccessError):
            self._reg(
                self.boss,
                "leave",
                1,
                "no",
                leave_type=self.ferie,
                employee=self.other_emp,
            )

    def test_type_and_company_checked(self):
        """
        Summary: Types of another company or without allocation are refused, and an
                 officer cannot change another company's employees
        """
        other_company = self.env["res.company"].create({"name": "LBA Other Company"})
        foreign_type = self.env["hr.leave.type"].create(
            {
                "name": "Foreign type",
                "requires_allocation": "yes",
                "company_id": other_company.id,
            }
        )
        with self.assertRaises(UserError):
            self._reg(self.officer, "leave", 1, "wrong type", leave_type=foreign_type)
        no_alloc = self.env["hr.leave.type"].create(
            {"name": "No allocation", "requires_allocation": "no"}
        )
        with self.assertRaises(UserError):
            self._reg(self.officer, "leave", 1, "wrong type", leave_type=no_alloc)
        # an officer cannot change the balances of another company's employees
        foreign_emp = self.env["hr.employee"].create(
            {"name": "Foreign employee", "company_id": other_company.id}
        )
        with self.assertRaises(AccessError):
            self._reg(
                self.officer,
                "leave",
                1,
                "other company",
                leave_type=self.ferie,
                employee=foreign_emp,
            )

    def test_wizard_unit_conversion(self):
        """
        Summary: The wizard converts between days and hours with the daily hours,
                 without rounding
        """
        self._reg(
            self.officer, "leave", 12, "balance", mode="set", leave_type=self.ferie
        )
        action = self._boss_action()
        # unit different from the balance unit: 1 day of ROL = daily hours
        hpd = self.emp._get_hours_per_day(self.today)
        wiz_form = self._wizard_form(
            self.boss, action["context"], leave_type_id=self.rol
        )
        self.assertEqual(wiz_form.input_unit, "hour")
        wiz_form.mode = "add"
        wiz_form.input_unit = "day"
        wiz_form.quantity = 1
        wiz_form.reason = "day of leave"
        self.assertAlmostEqual(wiz_form.new_balance, hpd)
        wiz_form.save().action_confirm()
        self.assertAlmostEqual(self._balance(self.rol), hpd)
        last = self.Adj.search([("leave_type_id", "=", self.rol.id)], limit=1)
        self.assertEqual(last.entered, "1 day")
        # hours on a balance in days
        wiz_form = self._wizard_form(
            self.boss, action["context"], leave_type_id=self.ferie
        )
        self.assertEqual(wiz_form.input_unit, "day")
        wiz_form.mode = "add"
        wiz_form.input_unit = "hour"
        wiz_form.quantity = hpd / 2
        wiz_form.reason = "half day"
        wiz_form.save().action_confirm()
        self.assertAlmostEqual(self._balance(self.ferie), 12.5)
        # 1 hour on a balance in days: no rounding to 2 decimals
        wiz_form = self._wizard_form(
            self.boss,
            action["context"],
            leave_type_id=self.ferie,
            mode="add",
            input_unit="hour",
            quantity=1,
            reason="un'ora",
        )
        wiz_form.save().action_confirm()
        # (Odoo shows balances with 2 decimals: check the stored allocation)
        allocations = self.env["hr.leave.allocation"].search(
            [
                ("employee_id", "=", self.emp.id),
                ("holiday_status_id", "=", self.ferie.id),
                ("state", "=", "validate"),
            ]
        )
        self.assertAlmostEqual(
            sum(allocations.mapped("number_of_days")), 12.5 + 1 / hpd, places=6
        )


@tagged("post_install", "-at_install")
class TestDeductionFactorAndOvertimeBank(TransactionCase):
    @classmethod
    def setUpClass(cls):
        """
        Summary: Shared data: an employee, one with paid overtime, a type in days with
                 factor 1.2 and an overtime recovery type with factor 0.87
        """
        super().setUpClass()
        cls.today = date(2026, 12, 31)
        cls.emp = cls.env["hr.employee"].create({"name": "Coeff"})
        cls.paid = cls.env["hr.employee"].create(
            {"name": "Pagato", "overtime_bank": False}
        )
        LeaveType = cls.env["hr.leave.type"]
        cls.ferie = LeaveType.create(
            {
                "name": "Leave 1.2",
                "requires_allocation": "yes",
                "request_unit": "day",
                "leave_validation_type": "hr",
                "deduction_factor": 1.2,
            }
        )
        cls.recupero = LeaveType.create(
            {
                "name": "Recovery 0.87",
                "requires_allocation": "no",
                "request_unit": "hour",
                "leave_validation_type": "hr",
                "overtime_deductible": True,
                "deduction_factor": 0.87,
            }
        )
        cls.Adj = cls.env["hr.leave.balance.adjustment"]

    def _leave(self, leave_type, d_from, d_to, employee=None):
        """
        Summary: Create and approve a time off
        Parameters: leave_type - hr.leave.type
                    d_from     - first day
                    d_to       - last day
                    employee   - hr.employee, default the test employee
        Return: The hr.leave
        """
        leave = self.env["hr.leave"].create(
            {
                "employee_id": (employee or self.emp).id,
                "holiday_status_id": leave_type.id,
                "request_date_from": d_from,
                "request_date_to": d_to,
            }
        )
        leave.action_validate()
        return leave

    def test_factor_on_days(self):
        """
        Summary: The deduction factor multiplies the days deducted from the balance
        """
        self.Adj._apply_adjustment(
            self.emp,
            "leave",
            10,
            "balance",
            mode="set",
            leave_type=self.ferie,
            date=self.today,
        )
        one = self._leave(self.ferie, date(2027, 1, 4), date(2027, 1, 4))
        self.assertAlmostEqual(one.number_of_days, 1.2)
        self.assertIn("× 1,2", one.deduction_note)
        week = self._leave(self.ferie, date(2027, 1, 11), date(2027, 1, 15))
        self.assertAlmostEqual(week.number_of_days, 6.0)
        balance = self.Adj._current_balance(self.emp, "leave", self.ferie, self.today)
        self.assertAlmostEqual(balance, 2.8)

    def test_factor_on_overtime_recovery(self):
        """
        Summary: The deduction factor applies to the hours taken from the overtime bank
        """
        self.Adj._apply_adjustment(
            self.emp, "overtime", 10, "overtime bank", mode="set", date=self.today
        )
        leave = self._leave(self.recupero, date(2027, 1, 4), date(2027, 1, 4))
        hours = self.emp._get_hours_per_day(date(2027, 1, 4))
        self.assertAlmostEqual(leave.number_of_hours, hours * 0.87, places=2)
        self.assertAlmostEqual(self.emp.total_overtime, 10 - hours * 0.87, places=2)

    def test_paid_overtime_not_banked(self):
        """
        Summary: With paid overtime only adjustments count in the bank; enabling banking
                 puts the overtime back
        """
        for employee in (self.emp, self.paid):
            self.env["hr.attendance"].create(
                {
                    "employee_id": employee.id,
                    "check_in": "2026-12-28 06:00:00",
                    "check_out": "2026-12-28 19:00:00",
                }
            )
        self.assertGreater(self.emp.total_overtime, 0)
        self.assertEqual(self.paid.total_overtime, 0)
        self.Adj._apply_adjustment(self.paid, "overtime", 3, "accordo", date=self.today)
        self.assertEqual(self.paid.total_overtime, 3)
        self.assertIn("paid overtime", self.Adj._summary_html(self.paid))
        # when banking is enabled, overtime goes back into the balance
        self.paid.overtime_bank = True
        self.assertGreater(self.paid.total_overtime, 3)
