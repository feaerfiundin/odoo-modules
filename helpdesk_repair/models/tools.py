def form_action(res_model, name=None, **extra):
    """
    Summary: Azione che apre un record (o un record nuovo) in un form
    Parameters: res_model - modello da aprire
                name      - titolo della finestra, facoltativo
                extra     - altre chiavi dell'azione (res_id, context, ...)
    Return: Dict dell'azione ir.actions.act_window
    """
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
    """
    Summary: Record nell'azienda del documento di partenza, se è diversa da quella
             corrente e consentita all'utente
    Parameters: records - recordset (o modello) di partenza
                company - res.company del documento di partenza, anche vuota
    Return: Lo stesso recordset, eventualmente con with_company
    """
    if (
        company
        and company != records.env.company
        and company in records.env.user.company_ids
    ):
        return records.with_company(company)
    return records
