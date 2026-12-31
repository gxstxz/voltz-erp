from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from accounts.permissions import Role
from core.models import AuditLog

PASSWORD = "uma-senha-Longa-42"

# Páginas e os perfis que podem abri-las.
ACCESS = {
    "core:dashboard": set(Role),
    "core:store_settings": {Role.ADMIN},
    "core:audit_list": {Role.ADMIN},
    "reports:sales": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "reports:margin": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "reports:stock": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "reports:income": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "reports:sellers": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "accounts:user_list": {Role.ADMIN},
    "accounts:user_create": {Role.ADMIN},
    "catalog:product_list": set(Role),
    "catalog:product_create": {Role.ADMIN, Role.MANAGER, Role.STOCK},
    "catalog:category_list": {Role.ADMIN, Role.MANAGER, Role.STOCK},
    "catalog:brand_create": {Role.ADMIN, Role.MANAGER, Role.STOCK},
    "inventory:stock_list": {Role.ADMIN, Role.MANAGER, Role.STOCK},
    "inventory:movement_list": {Role.ADMIN, Role.MANAGER, Role.STOCK},
    "purchasing:order_list": {Role.ADMIN, Role.MANAGER, Role.STOCK, Role.FINANCE},
    "purchasing:order_create": {Role.ADMIN, Role.MANAGER, Role.STOCK},
    "sales:sale_list": {Role.ADMIN, Role.MANAGER, Role.SELLER, Role.FINANCE},
    "sales:session_list": {Role.ADMIN, Role.MANAGER, Role.SELLER, Role.FINANCE},
    "sales:session_open": {Role.ADMIN, Role.MANAGER, Role.SELLER},
    "finance:payable_list": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "finance:receivable_create": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "finance:cashflow": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "hr:employee_list": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "hr:employee_create": {Role.ADMIN, Role.MANAGER},
    "hr:payroll": {Role.ADMIN, Role.MANAGER, Role.FINANCE},
    "hr:commission_list": {Role.ADMIN, Role.MANAGER, Role.SELLER, Role.FINANCE},
    "hr:commission_goals": {Role.ADMIN, Role.MANAGER},
    "partners:customer_list": {Role.ADMIN, Role.MANAGER, Role.SELLER, Role.FINANCE},
    "partners:customer_create": {Role.ADMIN, Role.MANAGER, Role.SELLER},
    "partners:supplier_list": {Role.ADMIN, Role.MANAGER, Role.STOCK, Role.FINANCE},
    "partners:supplier_create": {Role.ADMIN, Role.MANAGER, Role.STOCK},
}


class AccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = {
            role: User.objects.create_user(f"u-{role}", password=PASSWORD, role=role)
            for role in Role
        }

    def test_each_role_opens_only_its_pages(self):
        for role, user in self.users.items():
            self.client.force_login(user)
            for name, allowed in ACCESS.items():
                with self.subTest(role=role, page=name):
                    expected = 200 if role in allowed else 403
                    self.assertEqual(self.client.get(reverse(name)).status_code, expected)

    def test_anonymous_goes_to_login(self):
        for name in ACCESS:
            with self.subTest(page=name):
                url = reverse(name)
                self.assertRedirects(
                    self.client.get(url), f"{reverse('accounts:login')}?next={url}"
                )

    def test_login_and_logout(self):
        login = reverse("accounts:login")
        self.assertContains(self.client.get(login), "Entrar")
        response = self.client.post(login, {"username": "u-seller", "password": "errada"})
        self.assertEqual(response.status_code, 200)
        response = self.client.post(login, {"username": "u-seller", "password": PASSWORD})
        self.assertRedirects(response, reverse("core:dashboard"))
        self.assertRedirects(self.client.post(reverse("accounts:logout")), login)


class UserManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            "chefe", password=PASSWORD, role=Role.ADMIN, first_name="Chefe"
        )
        cls.seller = User.objects.create_user("vend", password=PASSWORD, first_name="Vend")

    def setUp(self):
        self.client.force_login(self.admin)

    def test_create_user_without_leaking_password_to_audit(self):
        response = self.client.post(
            reverse("accounts:user_create"),
            {
                "first_name": "Nova",
                "username": "nova",
                "role": "stock",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        self.assertRedirects(response, reverse("accounts:user_list"))
        self.assertTrue(User.objects.get(username="nova").check_password(PASSWORD))
        self.assertNotIn(PASSWORD, str(list(AuditLog.objects.values())))

    def test_reset_password(self):
        data = {"first_name": "Vend", "username": "vend", "role": "seller"}
        url = reverse("accounts:user_update", args=[self.seller.pk])
        self.client.post(url, {**data, "new_password": "outra-senha-Longa-7"})
        self.seller.refresh_from_db()
        self.assertTrue(self.seller.check_password("outra-senha-Longa-7"))
        self.assertNotIn("outra-senha", str(list(AuditLog.objects.values())))
        self.client.post(url, {**data, "new_password": ""})
        self.seller.refresh_from_db()
        self.assertTrue(self.seller.check_password("outra-senha-Longa-7"))

    def test_last_admin_keeps_role_and_access(self):
        response = self.client.post(
            reverse("accounts:user_update", args=[self.admin.pk]),
            {"first_name": "Chefe", "username": "chefe", "role": "seller"},
        )
        self.assertContains(response, "único administrador")
        self.client.post(reverse("accounts:user_toggle", args=[self.admin.pk]))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.role, Role.ADMIN)

    def test_deactivated_user_loses_access(self):
        self.client.post(reverse("accounts:user_toggle", args=[self.seller.pk]))
        self.assertFalse(self.client.login(username="vend", password=PASSWORD))
