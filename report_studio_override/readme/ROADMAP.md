- A document already printed and stored keeps its PDF: e.g. a confirmed
  invoice that has been sent or printed prints the stored PDF, made with the
  report used at that time. Only the new documents get the Report Studio
  report.
- The substitution is chosen per company. A choice per customer (like the
  invoice template of the contact) may follow.
- The standard report is found by its technical name (report_name): two
  print actions with the same technical name are substituted together.
- The "(Odoo)" entry is shown by the current company, while the substitution
  is chosen by the company of the printed records: with several companies
  open, a record of another company can print its substitution while the
  "(Odoo)" entry is hidden.
- The invoice flag given to a Report Studio report stays when its
  substitution is removed.
- An "(Odoo)" entry deleted by hand is created again only when its
  substitution is changed.
