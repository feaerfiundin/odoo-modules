"""Who can sign in at a kiosk: the employee filters (Who Can Sign In) and the
conditional rules, evaluated for one employee or for many at once."""

from dateutil.relativedelta import relativedelta

from odoo import _, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import datetime as safe_datetime
from odoo.tools.safe_eval import safe_eval
from odoo.tools.safe_eval import time as safe_time


class AttendanceKioskEligibilityMixin(models.AbstractModel):
    _name = "attendance.kiosk.eligibility.mixin"
    _description = "Attendance Kiosk: Who may sign in"

    # ── Domains ────────────────────────────────────────────────────────────
    def _kiosk_eval_domain(self, domain):
        """
        Summary: Evaluate a domain written with the domain widget, with the same names
                 the widget can use (uid, user, context_today, datetime, relativedelta,
                 time)
        Parameters: domain - domain as a string, '[]' or empty for no filter
        Return: Domain as a list
        """
        if not domain or domain.strip() in ("[]", ""):
            return []
        context = {
            "uid": self.env.uid,
            "user": self.env.user,
            "context_today": lambda: fields.Date.context_today(self),
            "datetime": safe_datetime,
            "relativedelta": relativedelta,
            "time": safe_time,
        }
        return safe_eval(domain, context)

    def _kiosk_validate_domain(self, domain):
        """
        Summary: Check that a domain string can be evaluated and searched on employees;
                 raises ValidationError with the reason when it cannot
        Parameters: domain - domain as a string
        """
        try:
            self.env["hr.employee"].sudo().search_count(
                self._kiosk_eval_domain(domain), limit=1
            )
        except Exception as error:  # noqa: BLE001 - surface any domain problem to the user
            raise ValidationError(
                _("The employee filter is not valid: %s", error)
            ) from error

    def _kiosk_base_domain(self):
        """
        Summary: Domain of the employees who pass the kiosk's base filter: active, of
                 the kiosk's company when restrict_to_company is set, and matching
                 employee_domain
        Return: Domain as a list
        """
        self.ensure_one()
        domain = [("active", "=", True)]
        if self.restrict_to_company:
            domain.append(("company_id", "=", self.company_id.id))
        return domain + self._kiosk_eval_domain(self.employee_domain)

    def _kiosk_filter_ids(self, domain, employees):
        """
        Summary: Keep the employees that match a domain, archived ones included
        Parameters: domain    - domain as a list, empty for no filter
                    employees - hr.employee recordset to filter
        Return: Set of employee ids
        """
        if not domain:
            return set(employees.ids)
        if not employees:
            return set()
        return set(
            self.env["hr.employee"]
            .sudo()
            .with_context(active_test=False)
            .search(
                domain + [("id", "in", employees.ids)],
            )
            .ids
        )

    def _kiosk_matching_ids(self, domain, employees):
        """
        Summary: Same as _kiosk_filter_ids, for a domain written as a string
        Parameters: domain    - domain as a string
                    employees - hr.employee recordset to filter
        Return: Set of employee ids
        """
        return self._kiosk_filter_ids(self._kiosk_eval_domain(domain), employees)

    # ── Eligibility ────────────────────────────────────────────────────────
    def _kiosk_lists(self, employee):
        """
        Summary: Whether the kiosk lists the employee, i.e. they pass its base filter
                 (the sign in rules are checked afterwards)
        Parameters: employee - hr.employee record, possibly empty
        Return: Boolean
        """
        self.ensure_one()
        return bool(employee) and bool(
            self._kiosk_filter_ids(self._kiosk_base_domain(), employee)
        )

    def _kiosk_base_employees(self):
        """
        Summary: Employees who pass the kiosk's base filter, sorted by name: the names
                 the kiosk lists (the sign in rules are checked afterwards)
        Return: hr.employee recordset (sudo)
        """
        self.ensure_one()
        return (
            self.env["hr.employee"]
            .sudo()
            .search(self._kiosk_base_domain(), order="name")
        )

    def _kiosk_eligible_employees(self):
        """
        Summary: Employees who pass the base filter and every sign in rule
        Return: hr.employee recordset, empty for a kiosk not saved yet
        """
        self.ensure_one()
        if not self.id:
            return self.env["hr.employee"]
        employees = self._kiosk_base_employees()
        evaluation = self._kiosk_evaluate(employees)
        return employees.filtered(lambda e: evaluation[e.id]["ok"])

    def _kiosk_evaluate(self, employees):
        """
        Summary: Work out whether each employee may sign in at this kiosk: outside the
                 base filter they are refused; inside it, the active rules are applied
                 in sequence, a "deny" rule refuses the employees it applies to and a
                 "require" rule refuses those who do not meet its requirements
        Parameters: employees - hr.employee recordset
        Return: Dictionary {employee_id: {'ok': bool, 'reasons': [str], 'warnings': [],
                'until': None}}. 'warnings' and 'until' stay for the kiosk script: the
                Learning capabilities filled them, and this Odoo 18 fork does not have
                them
        """
        self.ensure_one()
        # Match the base filter and every rule once for all the employees, not per
        # employee
        employees = employees.sudo()
        base_ids = self._kiosk_filter_ids(self._kiosk_base_domain(), employees)
        rules = self.rule_ids.filtered("active").sorted("sequence")
        rule_matches = {
            rule.id: (
                self._kiosk_matching_ids(rule.applies_domain, employees),
                self._kiosk_matching_ids(rule.requirement_domain, employees)
                if rule.rule_type == "require"
                else set(),
            )
            for rule in rules
        }

        # Collect the reasons that refuse each employee: none means they may sign in
        result = {}
        for employee in employees:
            reasons = []
            if employee.id not in base_ids:
                reasons.append(_("You are not permitted to sign in at this kiosk."))
            else:
                for rule in rules:
                    applies, meets = rule_matches[rule.id]
                    if employee.id not in applies:
                        continue
                    if rule.rule_type == "deny":
                        reasons.append(
                            rule.message or _("Sign in refused: %s", rule.name)
                        )
                    elif employee.id not in meets:
                        reasons.append(
                            # Not an f-string: _() inside it would not reach the .pot
                            rule.message
                            or "{} - {}".format(rule.name, _("requirements not met"))  # noqa: UP032
                        )
            result[employee.id] = {
                "ok": not reasons,
                "reasons": reasons,
                "warnings": [],
                "until": None,
            }
        return result
