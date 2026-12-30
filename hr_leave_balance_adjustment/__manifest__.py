# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "HR Leave Balance Adjustment",
    "summary": "Scheda Ferie e permessi sul dipendente: saldi, saldo iniziale e "
    "rettifiche di ferie, permessi e banca ore con storico",
    "version": "18.0.1.0.0",
    "license": "AGPL-3",
    "author": "feaerfiundin",
    "website": "https://github.com/feaerfiundin/odoo-modules",
    "category": "Human Resources/Time Off",
    "depends": ["hr_holidays_attendance"],
    "data": [
        "security/ir.model.access.csv",
        "security/security.xml",
        "wizards/hr_leave_balance_adjust_wizard_views.xml",
        "views/hr_employee_views.xml",
    ],
    "installable": True,
}
