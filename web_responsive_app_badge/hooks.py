def post_init_hook(env):
    """App icons screen after login for existing internal users."""
    env["res.users"].with_context(active_test=False).search([
        ("share", "=", False), ("action_id", "=", False),
    ]).write({"is_redirect_home": True})
