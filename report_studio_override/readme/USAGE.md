Open **Report Studio → Substitutions** (Report Studio administrators) and press **New**:

1. **Standard Report**: the Odoo report to replace (e.g. _Invoices_). Only PDF reports
   are offered, not the Report Studio reports.
2. **Report Studio Report**: a report of the same document (e.g. a report on _Journal
   Entry_ for the invoice). A disabled or archived Report Studio report is not used: the
   standard report is printed, and the substitution shows a warning.
3. **Company**: the substitution applies to the documents of this company (multi
   company: one substitution per report and company).

The **Where It Is Used** tab lists the Print menu entry and the email templates that
attach the standard report, and the "_Name_ (Odoo)" entry that still prints it.

Archive a substitution (switch in the list, or **Actions → Archive**) to go back to the
standard report.
