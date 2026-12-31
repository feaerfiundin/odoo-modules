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
