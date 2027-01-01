def post_init_hook(env):
    """
    Summary: After installation, open the app icons screen after login for the
             existing internal users without a home action, archived ones included
    Parameters: env - Odoo environment of the installation
    """
    env["res.users"].with_context(active_test=False).search(
        [
            ("share", "=", False),
            ("action_id", "=", False),
        ]
    ).write({"is_redirect_home": True})
