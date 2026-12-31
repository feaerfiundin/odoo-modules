"""Window actions shared by the models and the wizard (pure Python)."""


def form_action(res_model, res_id):
    """
    Summary: Window action opening one record in its form view
    Parameters: res_model - technical name of the model
                res_id    - id of the record
    Return: Dict of the act_window action
    """
    return {
        "type": "ir.actions.act_window",
        "res_model": res_model,
        "res_id": res_id,
        "view_mode": "form",
        "views": [(False, "form")],
        "target": "current",
    }
