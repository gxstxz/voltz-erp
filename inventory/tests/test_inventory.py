from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from accounts.permissions import Role
from catalog.forms import ProductForm
from catalog.models import Category, Product
from inventory.models import StockMovement
from inventory.services import StockError, adjust_to_count, register_movement

Kind = StockMovement.Kind


class InventoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.stock_user = User.objects.create_user("estoque", role=Role.STOCK)
        cls.seller = User.objects.create_user("vendedor", role=Role.SELLER)
        cls.category = Category.objects.create(name="Cabos")

    def setUp(self):
        self.product = Product.objects.create(
            name="Cabo", sku="CAB-1", category=self.category, cost=9, price=30, min_stock=5
        )
        self.url = reverse("inventory:movement_create", args=[self.product.pk])
        self.client.force_login(self.stock_user)

    def entry(self, quantity, cost=None):
        return register_movement(
            self.product, Kind.ENTRY, quantity, self.stock_user, unit_cost=cost
        )

    def test_weighted_average_cost(self):
        self.entry(10, Decimal("9"))
        self.entry(10, Decimal("11"))
        self.product.refresh_from_db()
        self.assertEqual((self.product.stock, self.product.cost), (20, Decimal("10.00")))
        self.entry(-5)
        self.product.refresh_from_db()
        self.assertEqual((self.product.stock, self.product.cost), (15, Decimal("10.00")))

    def test_first_purchase_replaces_cost_when_stock_is_zero(self):
        self.entry(3, Decimal("20"))
        self.assertEqual(self.product.cost, Decimal("20.00"))

    def test_insufficient_stock_changes_nothing(self):
        self.entry(2)
        with self.assertRaisesMessage(StockError, "há 2 em estoque"):
            self.entry(-3)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 2)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_count_sets_balance(self):
        self.entry(10)
        movement = adjust_to_count(self.product, 7, self.stock_user, reason="contagem")
        self.assertEqual((movement.quantity, movement.balance_after), (-3, 7))
        self.assertIsNone(adjust_to_count(self.product, 7, self.stock_user, reason="contagem"))

    def test_movement_form(self):
        data = {"operation": "entry", "quantity": "10", "unit_cost": "12,50", "reason": "Inicial"}
        self.assertRedirects(self.client.post(self.url, data), self.product.get_absolute_url())
        self.product.refresh_from_db()
        self.assertEqual((self.product.stock, self.product.cost), (10, Decimal("12.50")))
        self.client.post(self.url, {"operation": "count", "quantity": "0", "reason": "Perda total"})
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 0)

    def test_movement_form_errors(self):
        cases = [
            ({"operation": "exit", "quantity": "1", "reason": "x"}, "Saldo insuficiente"),
            ({"operation": "entry", "quantity": "0", "reason": "x"}, "maior que zero"),
            ({"operation": "exit", "quantity": "1", "unit_cost": "1", "reason": "x"}, "só pode ser"),
            ({"operation": "entry", "quantity": "1", "reason": ""}, "obrigatório"),
        ]
        for data, message in cases:
            with self.subTest(data=data):
                self.assertContains(self.client.post(self.url, data), message)
        self.assertFalse(StockMovement.objects.exists())

    def test_low_stock_filter_and_dashboard(self):
        Product.objects.create(name="Mouse", sku="MOU-1", category=self.category, price=10)
        response = self.client.get(reverse("inventory:stock_list"), {"nivel": "baixo"})
        self.assertContains(response, "CAB-1")
        self.assertNotContains(response, "MOU-1")
        self.assertContains(self.client.get(reverse("core:dashboard")), "0 em estoque")

    def test_pages_show_movements(self):
        self.entry(4)
        for url in (self.product.get_absolute_url(), reverse("inventory:movement_list")):
            self.assertContains(self.client.get(url), "Entrada manual")

    def test_seller_sees_balance_but_not_movements(self):
        self.entry(4)
        self.client.force_login(self.seller)
        page = self.client.get(self.product.get_absolute_url())
        self.assertContains(page, "Saldo em estoque")
        self.assertNotContains(page, "movimentações")
        self.assertEqual(self.client.post(self.url, {}).status_code, 403)

    def test_product_form_keeps_cost_and_stock_changed_meanwhile(self):
        self.entry(1, Decimal("9"))
        stale = Product.objects.get(pk=self.product.pk)
        self.entry(9, Decimal("19"))
        form = ProductForm(
            {
                "name": "Cabo novo",
                "sku": "CAB-1",
                "category": self.category.pk,
                "cost": "1,00",
                "price": "35,00",
                "min_stock": "5",
            },
            instance=stale,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.product.refresh_from_db()
        self.assertEqual(self.product.name, "Cabo novo")
        self.assertEqual((self.product.stock, self.product.cost), (10, Decimal("18.00")))
