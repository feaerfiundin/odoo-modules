from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged


class TestRedirectHome(TransactionCase):
    def test_new_user_redirect_home(self):
        user = new_test_user(self.env, login="wrab_nuovo", groups="base.group_user")
        self.assertTrue(user.is_redirect_home)
        action = self.env.ref("base.action_res_users")
        other = new_test_user(self.env, login="wrab_azione", groups="base.group_user",
                              action_id=action.id)
        self.assertFalse(other.is_redirect_home)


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
