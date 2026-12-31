from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts import security
from accounts.models import LoginAttempt, User
from accounts.permissions import Role
from core.models import AuditLog

PASSWORD = "uma-senha-Longa-42"
Action = AuditLog.Action


class LoginProtectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("chefe", password=PASSWORD, role=Role.ADMIN)
        cls.seller = User.objects.create_user("vend", password=PASSWORD, first_name="Vend")

    def enter(self, username="vend", password="errada", ip="10.0.0.1"):
        return self.client.post(
            reverse("accounts:login"),
            {"username": username, "password": password},
            REMOTE_ADDR=ip,
        )

    def actions(self):
        return list(AuditLog.objects.order_by("pk").values_list("action", flat=True))

    def test_blocks_even_the_right_password_after_too_many_errors(self):
        for _ in range(security.MAX_PER_USER):
            self.assertNotContains(self.enter(), "Muitas tentativas")
        self.assertContains(self.enter(password=PASSWORD), "Muitas tentativas")
        self.assertNotIn("_auth_user_id", self.client.session)
        # Tentativas durante o bloqueio não enchem a auditoria.
        failed = [Action.LOGIN_FAILED] * security.MAX_PER_USER
        self.assertEqual(self.actions(), [*failed, Action.LOGIN_BLOCKED])

    def test_changing_letter_case_does_not_escape_the_limit(self):
        for name in ("vend", "VEND", "Vend", "vENd", "venD"):
            self.enter(name)
        self.assertContains(self.enter("VeNd"), "Muitas tentativas")

    def test_block_does_not_reach_other_users_or_addresses(self):
        for _ in range(security.MAX_PER_USER):
            self.enter()
        self.assertEqual(self.enter(password=PASSWORD, ip="10.0.0.2").status_code, 302)
        self.client.logout()
        self.assertEqual(self.enter("chefe", PASSWORD).status_code, 302)

    def test_address_trying_many_users_is_blocked(self):
        with patch.object(security, "MAX_PER_ADDRESS", 4):
            for number in range(4):
                self.enter(f"alvo{number}")
            self.assertContains(self.enter(password=PASSWORD), "Muitas tentativas")

    def attack_from_many_addresses(self):
        for number in range(security.MAX_PER_ACCOUNT):
            self.client.cookies.clear()
            self.enter(ip=f"10.1.0.{number}")

    def test_attack_from_many_addresses_blocks_the_account(self):
        self.attack_from_many_addresses()
        self.assertContains(self.enter(password=PASSWORD, ip="10.2.0.1"), "Muitas tentativas")
        self.assertEqual(self.actions()[-1], Action.LOGIN_BLOCKED)
        self.assertEqual(self.enter("chefe", PASSWORD, ip="10.2.0.1").status_code, 302)

    def test_known_device_still_enters_during_the_attack(self):
        self.enter(password=PASSWORD)
        cookie = self.client.cookies[f"device_{self.seller.pk}"]
        self.assertTrue(cookie["httponly"])
        self.attack_from_many_addresses()
        self.client.cookies[cookie.key] = cookie.value
        self.assertEqual(self.enter(password=PASSWORD).status_code, 302)

    def test_device_of_another_user_or_old_password_is_unknown(self):
        name = f"device_{self.seller.pk}"
        old = security._device_token(self.seller)
        self.attack_from_many_addresses()
        self.client.cookies[name] = security._device_token(self.admin)
        self.assertContains(self.enter(password=PASSWORD), "Muitas tentativas")
        new_password = "outra-senha-Longa-7"
        self.seller.set_password(new_password)
        self.seller.save()
        self.client.cookies[name] = old
        self.assertContains(self.enter(password=new_password), "Muitas tentativas")

    def test_block_ends_after_the_window(self):
        for _ in range(security.MAX_PER_USER):
            self.enter()
        LoginAttempt.objects.update(created_at=timezone.now() - security.WINDOW - timedelta(seconds=1))
        self.assertEqual(self.enter(password=PASSWORD).status_code, 302)
        self.assertFalse(LoginAttempt.objects.exists())

    def test_success_resets_the_count(self):
        for _ in range(3):
            for _ in range(security.MAX_PER_USER - 1):
                self.enter()
            self.assertEqual(self.enter(password=PASSWORD).status_code, 302)
            self.client.logout()

    def test_admin_password_reset_releases_the_user(self):
        for _ in range(security.MAX_PER_USER):
            self.enter()
        self.client.force_login(self.admin)
        new_password = "outra-senha-Longa-7"
        self.client.post(
            reverse("accounts:user_update", args=[self.seller.pk]),
            {
                "first_name": "Vend",
                "username": "vend",
                "role": "seller",
                "new_password": new_password,
            },
        )
        self.client.logout()
        self.assertEqual(self.enter(password=new_password).status_code, 302)

    def test_access_is_audited_with_address(self):
        self.enter(password=PASSWORD)
        self.client.post(reverse("accounts:logout"), REMOTE_ADDR="10.0.0.1")
        self.assertEqual(self.actions(), [Action.LOGIN, Action.LOGOUT])
        for log in AuditLog.objects.all():
            self.assertEqual((log.user, log.ip), (self.seller, "10.0.0.1"))

    def test_typed_values_are_never_stored(self):
        self.enter("segredo-no-campo-errado", "outro-segredo")
        stored = str([*AuditLog.objects.values(), *LoginAttempt.objects.values()])
        self.assertNotIn("segredo", stored)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("core:audit_list"))
        self.assertContains(page, "Nome de usuário não cadastrado")
        self.assertContains(page, "Não identificado")
        # O acesso não toma o lugar das operações na tela inicial.
        self.assertNotContains(self.client.get("/"), "não cadastrado")


class SessionTests(TestCase):
    def test_expired_session_reloads_the_whole_page_in_htmx(self):
        response = self.client.get(
            reverse("catalog:product_list"),
            headers={
                "HX-Request": "true",
                "HX-Current-URL": "http://testserver/catalogo/produtos/?q=fone",
            },
        )
        login = reverse("accounts:login")
        self.assertEqual(
            response.headers["HX-Redirect"], f"{login}?next=/catalogo/produtos/%3Fq%3Dfone"
        )
        self.assertEqual(response.content, b"")

    def test_photos_require_login(self):
        response = self.client.get("/media/produtos/foto.jpg")
        self.assertRedirects(
            response, f"{reverse('accounts:login')}?next=/media/produtos/foto.jpg"
        )
