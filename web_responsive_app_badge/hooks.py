def post_init_hook(env):
    """Schermata delle icone dopo il login per gli utenti interni esistenti."""
    env["res.users"].with_context(active_test=False).search([
        ("share", "=", False), ("action_id", "=", False),
    ]).write({"is_redirect_home": True})
