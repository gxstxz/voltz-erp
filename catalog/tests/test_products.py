from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Category, Product
from core.models import AuditLog


class ProductTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user("gerente", role=Role.MANAGER)
        cls.seller = User.objects.create_user("vendedor", role=Role.SELLER)
        cls.category = Category.objects.create(name="Segurança")
        cls.product = Product.objects.create(
            name="Câmera Wi-Fi", sku="CAM-1", category=cls.category, cost=60, price=100
        )

    def setUp(self):
        self.client.force_login(self.manager)

    def payload(self, **changes):
        return {
            "name": "Alarme",
            "sku": "alm-1",
            "category": self.category.pk,
            "cost": "1.234,50",
            "price": "2.000,00",
            "min_stock": "2",
            **changes,
        }

    def test_create_accepts_brazilian_numbers(self):
        response = self.client.post(reverse("catalog:product_create"), self.payload())
        self.assertRedirects(response, reverse("catalog:product_list"))
        product = Product.objects.get(sku="ALM-1")
        self.assertEqual((product.cost, product.price), (Decimal("1234.50"), Decimal("2000.00")))
        self.assertIsNone(product.barcode)
        self.assertEqual(AuditLog.objects.get().action, AuditLog.Action.CREATE)

    def test_two_products_without_barcode(self):
        for sku in ("A1", "A2"):
            self.client.post(reverse("catalog:product_create"), self.payload(sku=sku))
        self.assertEqual(Product.objects.count(), 3)

    def test_invalid_data_is_rejected(self):
        cases = [
            {"sku": "cam-1"},
            {"price": "0"},
            {"cost": "-1"},
            {"barcode": "7891234567890"},
            {"photo": SimpleUploadedFile("x.png", b"nao e imagem", "image/png")},
        ]
        for change in cases:
            with self.subTest(change=change):
                response = self.client.post(
                    reverse("catalog:product_create"), self.payload(**change)
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn(next(iter(change)), response.context["form"].errors)
        self.assertEqual(Product.objects.count(), 1)

    def test_update_records_old_and_new_values(self):
        url = reverse("catalog:product_update", args=[self.product.pk])
        data = self.payload(name="Câmera Wi-Fi", sku="CAM-1", cost="60,00", price="120,00", min_stock="0")
        self.assertRedirects(self.client.post(url, data), self.product.get_absolute_url())
        self.assertEqual(AuditLog.objects.get().changes, {"Preço de venda": ["100.00", "120.00"]})
        self.client.post(url, data)
        self.assertEqual(AuditLog.objects.count(), 1, "salvar sem mudanças não gera auditoria")

    def test_search_ignores_accents_and_case(self):
        url = reverse("catalog:product_list")
        for term in ("camera", "CÂMERA", "wi-fi cam", "cam-1"):
            with self.subTest(term=term):
                self.assertContains(self.client.get(url, {"q": term}), "Câmera Wi-Fi")
        self.assertContains(self.client.get(url, {"q": "geladeira"}), "Nenhum registro")

    def test_htmx_receives_only_results(self):
        url = reverse("catalog:product_list")
        partial = self.client.get(url, headers={"HX-Request": "true"})
        self.assertNotContains(partial, "<html")
        self.assertContains(partial, "Câmera Wi-Fi")
        self.assertIn("HX-Request", partial["Vary"])
        restored = self.client.get(
            url, headers={"HX-Request": "true", "HX-History-Restore-Request": "true"}
        )
        self.assertContains(restored, "<html")
        # "from:find select" ouviria só o primeiro filtro da tela.
        self.assertContains(restored, "change target:select")

    def test_filters_and_pages_tolerate_bad_values(self):
        response = self.client.get(
            reverse("catalog:product_list"), {"categoria": "abc", "situacao": "x", "page": "999"}
        )
        self.assertContains(response, "Câmera Wi-Fi")

    def test_seller_never_sees_cost(self):
        self.client.force_login(self.seller)
        for url in (reverse("catalog:product_list"), self.product.get_absolute_url()):
            response = self.client.get(url)
            self.assertContains(response, "R$ 100,00")
            self.assertNotContains(response, "R$ 60,00")
            self.assertNotContains(response, "Margem")

    def test_toggle_requires_permission_and_post(self):
        url = reverse("catalog:product_toggle", args=[self.product.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.force_login(self.seller)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.manager)
        self.client.post(url)
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_active)
        self.assertNotContains(self.client.get(reverse("catalog:product_list")), "CAM-1")

    def test_database_blocks_invalid_price(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.filter(pk=self.product.pk).update(price=0)

    def test_category_name_is_unique_ignoring_case(self):
        response = self.client.post(reverse("catalog:category_create"), {"name": "segurança"})
        self.assertContains(response, "Já existe uma categoria")

    def test_margin(self):
        self.assertEqual(self.product.margin, 40)
        self.assertIsNone(Product(price=10, cost=0).margin)
