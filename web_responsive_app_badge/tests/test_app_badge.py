from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.web_responsive_app_badge.hooks import post_init_hook


class TestRedirectHome(TransactionCase):
    def test_new_user_redirect_home(self):
        user = new_test_user(self.env, login="wrab_nuovo", groups="base.group_user")
        self.assertTrue(user.is_redirect_home)
        action = self.env.ref("base.action_res_users")
        other = new_test_user(self.env, login="wrab_azione", groups="base.group_user",
                              action_id=action.id)
        self.assertFalse(other.is_redirect_home)

    def test_post_init_hook(self):
        action = self.env.ref("base.action_res_users")
        internal = new_test_user(self.env, login="wrab_interno", groups="base.group_user",
                                 is_redirect_home=False)
        archived = new_test_user(self.env, login="wrab_archiviato", groups="base.group_user",
                                 is_redirect_home=False)
        archived.active = False
        with_action = new_test_user(self.env, login="wrab_con_azione", groups="base.group_user",
                                    is_redirect_home=False, action_id=action.id)
        portal = new_test_user(self.env, login="wrab_portale", groups="base.group_portal",
                               is_redirect_home=False)
        post_init_hook(self.env)
        self.assertTrue(internal.is_redirect_home)
        self.assertTrue(archived.is_redirect_home, "Anche gli utenti archiviati")
        self.assertFalse(with_action.is_redirect_home, "Chi ha un'azione iniziale la mantiene")
        self.assertFalse(portal.is_redirect_home, "Solo gli utenti interni")


@tagged("post_install", "-at_install")
class TestAppBadgeAssets(HttpCase):
    def test_assets(self):
        import re
        self.authenticate("admin", "admin")
        page = self.url_open("/odoo").text
        urls = re.findall(r'/web/assets/[^"]+web\.assets_web[^"]*\.js', page)
        self.assertTrue(urls)
        js = self.url_open(urls[0]).text
        self.assertIn("o-app-menu-item__badge", js)
        self.assertIn("mail.menu_root_discuss", js)
