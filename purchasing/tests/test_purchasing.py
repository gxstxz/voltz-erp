from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Category, Product
from inventory.models import StockMovement
from partners.models import Supplier
from purchasing.models import PurchaseOrder, Receipt
from purchasing.services import (
    PurchaseError,
    cancel_order,
    receive_order,
    save_order,
    send_order,
)

Status = PurchaseOrder.Status


class PurchasingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("estoque", role=Role.STOCK)
        cls.finance = User.objects.create_user("financeiro", role=Role.FINANCE)
        cls.supplier = Supplier.objects.create(name="Fornecedor A")
        category = Category.objects.create(name="Cabos")
        cls.cable, cls.mouse = (
            Product.objects.create(name=name, sku=name, category=category, cost=9, price=30)
            for name in ("CABO", "MOUSE")
        )

    def setUp(self):
        self.client.force_login(self.user)

    def make_order(self, send=True):
        order = save_order(
            PurchaseOrder(supplier=self.supplier),
            [(self.cable, 10, Decimal("8")), (self.mouse, 4, Decimal("50"))],
            self.user,
        )
        return send_order(order, self.user) if send else order

    def items(self, order):
        return {item.product.name: item for item in order.items.select_related("product")}

    def form_data(self, *rows, **changes):
        data = {
            "supplier": self.supplier.pk,
            "items-TOTAL_FORMS": len(rows),
            "items-INITIAL_FORMS": 0,
            **changes,
        }
        for index, row in enumerate(rows):
            for name, value in row.items():
                data[f"items-{index}-{name}"] = value
        return data

    def test_partial_then_complete_receipt(self):
        order = self.make_order()
        cable, mouse = self.items(order).values()
        receive_order(order, {cable.pk: 6, mouse.pk: 0}, self.user)
        order.refresh_from_db()
        self.assertEqual(order.status, Status.PARTIAL)
        receive_order(order, {cable.pk: 4, mouse.pk: 4}, self.user)
        order.refresh_from_db()
        self.assertEqual(order.status, Status.RECEIVED)
        for product, expected in ((self.cable, (10, 8)), (self.mouse, (4, 50))):
            product.refresh_from_db()
            self.assertEqual((product.stock, product.cost), expected)
        self.assertEqual(StockMovement.objects.count(), 3)
        self.assertEqual(Receipt.objects.count(), 2)

    def test_invalid_receipt_leaves_nothing_behind(self):
        order = self.make_order()
        cable, mouse = self.items(order).values()
        for quantities in ({cable.pk: 1, mouse.pk: 5}, {cable.pk: -1}, {999: 1}, {cable.pk: 0}):
            with self.subTest(quantities=quantities), self.assertRaises(PurchaseError):
                receive_order(order, quantities, self.user)
        self.assertFalse(Receipt.objects.exists())
        self.assertFalse(StockMovement.objects.exists())
        cable.refresh_from_db()
        self.assertEqual(cable.received, 0)

    def test_status_rules(self):
        draft = self.make_order(send=False)
        with self.assertRaises(PurchaseError):
            receive_order(draft, {self.items(draft)["CABO"].pk: 1}, self.user)
        sent = send_order(draft, self.user)
        for action in (
            lambda: send_order(sent, self.user),
            lambda: save_order(sent, [(self.cable, 1, Decimal("1"))], self.user),
        ):
            with self.assertRaises(PurchaseError):
                action()
        canceled = cancel_order(sent, self.user)
        self.assertEqual(canceled.status, Status.CANCELED)
        with self.assertRaises(PurchaseError):
            cancel_order(canceled, self.user)

    def test_closing_partial_order_keeps_stock(self):
        order = self.make_order()
        receive_order(order, {self.items(order)["CABO"].pk: 6}, self.user)
        self.assertEqual(cancel_order(order, self.user).status, Status.CLOSED)
        self.cable.refresh_from_db()
        self.assertEqual(self.cable.stock, 6)

    def test_create_and_edit_through_form(self):
        rows = [
            {"product": self.cable.pk, "quantity": 2, "unit_cost": "1.010,50"},
            {"product": self.mouse.pk, "quantity": 1, "unit_cost": "5,00"},
            {"product": "", "quantity": "", "unit_cost": ""},
            {"product": "", "quantity": "", "unit_cost": "", "DELETE": "on"},
        ]
        response = self.client.post(reverse("purchasing:order_create"), self.form_data(*rows))
        order = PurchaseOrder.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual(order.total, Decimal("2026.00"))
        self.assertContains(self.client.get(reverse("purchasing:order_list")), "R$ 2.026,00")

        url = reverse("purchasing:order_update", args=[order.pk])
        self.assertContains(self.client.get(url), 'value="1.010,50"')
        # Troca os produtos entre as linhas.
        rows = [
            {"product": self.mouse.pk, "quantity": 3, "unit_cost": "2,00"},
            {"product": self.cable.pk, "quantity": 1, "unit_cost": "2,00"},
        ]
        data = self.form_data(*rows, **{"items-INITIAL_FORMS": 2})
        self.assertRedirects(self.client.post(url, data), order.get_absolute_url())
        self.assertEqual(self.items(order)["MOUSE"].quantity, 3)

    def test_form_errors(self):
        row = {"product": self.cable.pk, "quantity": 1, "unit_cost": "5"}
        cases = [
            ([], "Inclua pelo menos um produto"),
            ([{**row, "DELETE": "on"}], "Inclua pelo menos um produto"),
            ([row, row], "mais de uma linha"),
            ([{**row, "quantity": 0}], "Confira os campos"),
        ]
        for rows, message in cases:
            with self.subTest(message=message, rows=len(rows)):
                response = self.client.post(
                    reverse("purchasing:order_create"), self.form_data(*rows)
                )
                self.assertContains(response, message)
        self.assertFalse(PurchaseOrder.objects.exists())

    def test_order_flow_in_the_browser(self):
        order = self.make_order(send=False)
        send, receive, edit = (
            reverse(f"purchasing:order_{name}", args=[order.pk])
            for name in ("send", "receive", "update")
        )
        self.assertRedirects(self.client.get(receive), order.get_absolute_url())
        self.assertEqual(self.client.get(send).status_code, 405)
        self.client.post(send)
        self.assertRedirects(self.client.get(edit), order.get_absolute_url())
        self.assertContains(self.client.get(receive), "Dar entrada")
        items = self.items(order)
        data = {f"item_{items['CABO'].pk}": 11, f"item_{items['MOUSE'].pk}": 4}
        self.assertContains(self.client.post(receive, data), "menor ou igual a 10")
        data[f"item_{items['CABO'].pk}"] = 10
        self.client.post(receive, {**data, "invoice_number": "NF 123"})
        page = self.client.get(order.get_absolute_url())
        self.assertContains(page, "NF 123")
        self.assertContains(page, "10 × CABO")
        self.assertContains(self.client.get(reverse("inventory:movement_list")), "Recebimento")

    def test_search_by_number_and_supplier(self):
        order = self.make_order()
        url = reverse("purchasing:order_list")
        for term in (order.number, str(order.pk), "fornecedor a"):
            self.assertContains(self.client.get(url, {"q": term}), order.number)
        self.assertNotContains(self.client.get(url, {"q": "PC-99999"}), order.number)

    def test_suggested_product(self):
        url = reverse("purchasing:order_create")
        self.assertContains(
            self.client.get(url, {"produto": self.cable.pk}),
            f'<option value="{self.cable.pk}" selected>CABO</option>',
            html=True,
        )
        self.assertEqual(self.client.get(url, {"produto": "abc"}).status_code, 200)

    def test_finance_can_only_view(self):
        order = self.make_order()
        self.client.force_login(self.finance)
        self.assertNotContains(self.client.get(order.get_absolute_url()), "Receber mercadoria")
        for name in ("send", "cancel", "receive"):
            url = reverse(f"purchasing:order_{name}", args=[order.pk])
            self.assertEqual(self.client.post(url).status_code, 403)
