def form_action(res_model, name=None, **extra):
    action = {
        "type": "ir.actions.act_window",
        "res_model": res_model,
        "view_mode": "form",
        "views": [(False, "form")],
    }
    if name:
        action["name"] = name
    action.update(extra)
    return action


def with_source_company(records, company):
    if company and company != records.env.company and company in records.env.user.company_ids:
        return records.with_company(company)
    return records
