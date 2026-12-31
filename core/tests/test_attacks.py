"""Ataques comuns contra o sistema inteiro. Rotas novas entram nestes testes sozinhas."""

from unittest.mock import patch

from django.http import HttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import URLPattern, get_resolver, reverse

from accounts.mixins import CapabilityRequiredMixin
from accounts.models import User
from accounts.permissions import Role
from catalog.models import Brand, Category, Product
from core.middleware import RequestLimitMiddleware, SecurityHeadersMiddleware
from core.models import AuditLog
from partners.models import Customer

LOGIN = "accounts:login"
# Abertas a qualquer usuário: cada uma só mostra o que o perfil dele permite.
NO_CAPABILITY = {
    LOGIN,
    "accounts:logout",
    "accounts:password_change",
    "core:dashboard",
    "media",
}
PARAMETERS = "q page periodo mes inicio fim de ate situacao usuario acao tipo nivel role categoria"


def routes(resolver=None, namespace=""):
    """(nome, padrão) de todas as rotas do projeto."""
    for item in (resolver or get_resolver()).url_patterns:
        if isinstance(item, URLPattern):
            yield f"{namespace}{item.name}", item
        else:
            yield from routes(item, f"{item.namespace}:" if item.namespace else namespace)


def address(name, pattern):
    values = {"int": 1, "str": "x", "path": "produtos/x.jpg"}
    kwargs = {
        key: values[type(converter).__name__.removesuffix("Converter").lower()]
        for key, converter in pattern.pattern.converters.items()
    }
    return reverse(name, kwargs=kwargs)


class EveryRouteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("chefe", role=Role.ADMIN)

    def test_visitor_is_always_sent_to_login(self):
        found = list(routes())
        self.assertGreater(len(found), 60)
        for name, pattern in found:
            if name == LOGIN:
                continue
            url = address(name, pattern)
            for method in ("get", "post"):
                with self.subTest(url=url, method=method):
                    response = getattr(self.client, method)(url)
                    self.assertEqual(response.status_code, 302)
                    self.assertTrue(response.url.startswith(reverse(LOGIN)))

    def test_every_page_declares_who_can_open_it(self):
        for name, pattern in routes():
            if name in NO_CAPABILITY:
                continue
            with self.subTest(route=name):
                view = getattr(pattern.callback, "view_class", None)
                self.assertTrue(view and issubclass(view, CapabilityRequiredMixin))
                self.assertIsNotNone(view.capability)

    def test_forged_form_from_another_site_is_refused(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        for name, pattern in routes():
            with self.subTest(route=name):
                self.assertEqual(client.post(address(name, pattern)).status_code, 403)


class InjectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("chefe", role=Role.ADMIN, first_name="Chefe")
        category = Category.objects.create(name="Cabos")
        Product.objects.create(name="Cabo discreto", sku="C1", price=1, category=category)
        Customer.objects.create(name="Pessoa discreta")
        Brand.objects.create(name="Marca discreta")

    def setUp(self):
        self.client.force_login(self.admin)

    def test_sql_and_script_in_any_parameter_of_any_page(self):
        script = '"><script>alert(1)</script>'
        for name, pattern in routes():
            if pattern.pattern.converters:
                continue
            self.assertEqual(self.client.get(reverse(name), {"q": "\x00"}).status_code, 400)
            for attack in ("' OR 1=1 --", script):
                with self.subTest(route=name, attack=attack):
                    data = dict.fromkeys(PARAMETERS.split(), attack)
                    response = self.client.get(reverse(name), data)
                    self.assertLess(response.status_code, 500)
                    self.assertNotIn(b"<script>alert(1)", response.content)

    def test_sql_in_search_does_not_reveal_records(self):
        for name in ("catalog:product_list", "partners:customer_list", "catalog:brand_list"):
            for attack in ("' OR 1=1 --", "x') OR ('1'='1", "%", "d_scret"):
                with self.subTest(route=name, attack=attack):
                    response = self.client.get(reverse(name), {"q": attack})
                    self.assertEqual(response.context["paginator"].count, 0)
            self.assertEqual(self.client.get(reverse(name)).context["paginator"].count, 1)

    def test_photo_address_does_not_reach_other_files(self):
        paths = ("../db.sqlite3", "..%2fmanage.py", "..\\manage.py", "%2e%2e/manage.py", "C:/x.ini")
        for path in paths:
            with self.subTest(path=path):
                self.assertIn(self.client.get(f"/media/{path}").status_code, (400, 404))

    def test_login_does_not_forward_to_another_site(self):
        self.admin.set_password("uma-senha-Longa-42")
        self.admin.save()
        for target in ("https://golpe.example", "//golpe.example", "javascript:alert(1)"):
            with self.subTest(target=target):
                self.client.logout()
                data = {"username": "chefe", "password": "uma-senha-Longa-42", "next": target}
                response = self.client.post(reverse(LOGIN), data)
                self.assertEqual((response.status_code, response.url), (302, "/"))


class HeaderTests(TestCase):
    def test_browser_protections_are_sent(self):
        headers = self.client.get(reverse(LOGIN)).headers
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertNotIn("unsafe", headers["Content-Security-Policy"])
        self.assertIn("camera=()", headers["Permissions-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_error_page_keeps_its_style(self):
        response = SecurityHeadersMiddleware(lambda request: HttpResponse(status=500))(None)
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("style-src 'unsafe-inline'", policy)
        self.assertIn("default-src 'self'", policy)


class RequestLimitTests(SimpleTestCase):
    def setUp(self):
        self.limiter = RequestLimitMiddleware(lambda request: HttpResponse())

    def ask(self, ip):
        return self.limiter(RequestFactory().get("/", REMOTE_ADDR=ip)).status_code

    @override_settings(REQUESTS_PER_MINUTE=3)
    def test_excess_is_refused_until_the_next_minute(self):
        with patch("core.middleware.time.monotonic", return_value=600) as clock:
            self.assertEqual([self.ask("10.0.0.1") for _ in range(4)], [200, 200, 200, 429])
            self.assertEqual(self.ask("10.0.0.2"), 200)
            clock.return_value = 660
            self.assertEqual(self.ask("10.0.0.1"), 200)

    @override_settings(REQUESTS_PER_MINUTE=1)
    def test_ipv6_counts_the_whole_home_network(self):
        with patch("core.middleware.time.monotonic", return_value=600):
            self.assertEqual(self.ask("2001:db8::1"), 200)
            self.assertEqual(self.ask("2001:db8::ffff"), 429)
            self.assertEqual(self.ask("2001:db8:0:1::1"), 200)

    @override_settings(REQUESTS_PER_MINUTE=0)
    def test_zero_turns_it_off(self):
        self.assertEqual({self.ask("10.0.0.1") for _ in range(5)}, {200})


class SimultaneousSaveTests(TestCase):
    """Outra pessoa grava o mesmo nome depois da validação e antes do salvamento."""

    def test_repeated_value_shows_the_field_message(self):
        self.client.force_login(User.objects.create_user("chefe", role=Role.ADMIN))
        Brand.objects.create(name="Repetida")
        other = Brand.objects.create(name="Outra")
        urls = [reverse("catalog:brand_create"), reverse("catalog:brand_update", args=[other.pk])]
        validate = Brand.validate_constraints
        for url in urls:
            calls = []

            def late_validation(brand, *args, **kwargs):
                calls.append(brand)
                if len(calls) > 1:
                    validate(brand, *args, **kwargs)

            with (
                self.subTest(url=url),
                patch.object(Brand, "validate_constraints", late_validation),
            ):
                response = self.client.post(url, {"name": "Repetida"})
                self.assertContains(response, "Já existe uma marca com este nome.")
        self.assertEqual(Brand.objects.filter(name="Repetida").count(), 1)
        self.assertFalse(AuditLog.objects.exists())
