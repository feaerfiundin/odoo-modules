"""Window actions shared by the models and the wizard (pure Python)."""


def form_action(res_model, res_id):
    return {
        "type": "ir.actions.act_window",
        "res_model": res_model,
        "res_id": res_id,
        "view_mode": "form",
        "views": [(False, "form")],
        "target": "current",
    }
