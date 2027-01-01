import re

from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.web_responsive_app_badge.hooks import post_init_hook


class TestRedirectHome(TransactionCase):
    def test_new_user_redirect_home(self):
        """
        Summary: New users get the app icons screen, unless a home action comes from
                 the values, the context defaults or ir.default
        """
        user = new_test_user(self.env, login="wrab_new", groups="base.group_user")
        self.assertTrue(user.is_redirect_home)
        action = self.env.ref("base.action_res_users")
        other = new_test_user(
            self.env, login="wrab_action", groups="base.group_user", action_id=action.id
        )
        self.assertFalse(other.is_redirect_home)

        # Home action from the context defaults, then from ir.default
        env = self.env(context=dict(self.env.context, default_action_id=action.id))
        by_default = new_test_user(
            env, login="wrab_default_action", groups="base.group_user"
        )
        self.assertFalse(
            by_default.is_redirect_home, "Home action from context defaults"
        )
        self.env["ir.default"].set("res.users", "action_id", action.id)
        by_ir_default = new_test_user(
            self.env, login="wrab_ir_default", groups="base.group_user"
        )
        self.assertEqual(by_ir_default.action_id.id, action.id)
        self.assertFalse(by_ir_default.is_redirect_home, "Home action from ir.default")

    def test_post_init_hook(self):
        """
        Summary: The installation hook sets the icons screen for internal users without
                 a home action, archived ones included
        """
        action = self.env.ref("base.action_res_users")
        internal = new_test_user(
            self.env,
            login="wrab_internal",
            groups="base.group_user",
            is_redirect_home=False,
        )
        archived = new_test_user(
            self.env,
            login="wrab_archived",
            groups="base.group_user",
            is_redirect_home=False,
        )
        archived.active = False
        with_action = new_test_user(
            self.env,
            login="wrab_with_action",
            groups="base.group_user",
            is_redirect_home=False,
            action_id=action.id,
        )
        portal = new_test_user(
            self.env,
            login="wrab_portal",
            groups="base.group_portal",
            is_redirect_home=False,
        )

        # Run the hook as at installation
        post_init_hook(self.env)
        self.assertTrue(internal.is_redirect_home)
        self.assertTrue(archived.is_redirect_home, "Archived users too")
        self.assertFalse(
            with_action.is_redirect_home, "Users with a home action keep it"
        )
        self.assertFalse(portal.is_redirect_home, "Internal users only")


@tagged("post_install", "-at_install")
class TestAppBadgeAssets(HttpCase):
    def test_assets(self):
        """
        Summary: The backend JavaScript bundle contains the badge template, the Discuss
                 menu id and the translatable tooltip
        """
        self.authenticate("admin", "admin")
        page = self.url_open("/odoo").text
        urls = re.findall(r'/web/assets/[^"]+web\.assets_web[^"]*\.js', page)
        self.assertTrue(urls)

        # Read the bundle the page loads
        js = self.url_open(urls[0]).text
        self.assertIn("o-app-menu-item__badge", js)
        self.assertIn("mail.menu_root_discuss", js)
        self.assertIn("%s to read", js)
