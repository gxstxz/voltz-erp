import json
import uuid
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Category, Product
from finance.cashflow import cash_balance
from finance.models import Entry
from inventory.models import StockMovement
from inventory.services import register_movement
from partners.models import Customer
from sales.models import CashMovement, CashSession, Payment, Sale, SaleItem
from sales.services import (
    PaymentInput,
    SaleError,
    allocate_discount,
    cancel_sale,
    close_session,
    create_sale,
    move_cash,
    open_session,
)

D = Decimal


class SalesTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user("gerente", role=Role.MANAGER)
        cls.seller = User.objects.create_user("vendedor", role=Role.SELLER)
        cls.other = User.objects.create_user("outra", role=Role.SELLER)
        cls.customer = Customer.objects.create(name="José", document="52998224725")
        category = Category.objects.create(name="Cabos")
        cls.cable = Product.objects.create(
            name="Cabo", sku="CAB-1", category=category, price=D("30.00"), barcode="7891234567895"
        )
        cls.phone = Product.objects.create(
            name="Câmera", sku="CAM-1", category=category, price=D("1000.00")
        )
        for product, quantity, cost in ((cls.cable, 10, D("10")), (cls.phone, 3, D("700"))):
            register_movement(
                product, StockMovement.Kind.INITIAL, quantity, cls.manager, unit_cost=cost
            )

    def setUp(self):
        self.session = open_session(self.seller, D("100"))

    def sell(self, items=None, payments=None, **kwargs):
        items = items or {self.cable.pk: 2}
        payments = payments or [PaymentInput("pix", D("60"))]
        seller = kwargs.pop("seller", self.seller)
        session = kwargs.pop("session", self.session)
        return create_sale(session, items, payments, seller, **kwargs)

    def stock(self, product):
        return Product.objects.get(pk=product.pk).stock

    def assert_nothing_recorded(self):
        for model in (Sale, SaleItem, Payment, Entry):
            self.assertFalse(model.objects.exists(), model)
        self.assertEqual((self.stock(self.cable), self.stock(self.phone)), (10, 3))


class SaleServiceTests(SalesTestCase):
    def test_sale_updates_stock_finance_and_keeps_history(self):
        sale = self.sell(customer=self.customer)
        self.assertEqual(self.stock(self.cable), 8)
        entry = sale.entries.get()
        self.assertEqual((entry.status, entry.paid_amount), ("paid", D("60")))
        self.assertEqual(entry.customer, self.customer)
        # Mudar preço e custo depois não altera a venda feita.
        Product.objects.filter(pk=self.cable.pk).update(price=99, cost=50)
        sale.refresh_from_db()
        self.assertEqual((sale.total, sale.cost, sale.profit), (D("60"), D("20"), D("40")))

    def test_insufficient_stock_records_nothing(self):
        items = {self.cable.pk: 1, self.phone.pk: 4}
        with self.assertRaisesMessage(SaleError, "Saldo insuficiente de Câmera: há 3"):
            self.sell(items, [PaymentInput("pix", D("4030"))])
        self.assert_nothing_recorded()

    def test_split_payment_with_installments_and_change(self):
        sale = self.sell(
            {self.phone.pk: 1, self.cable.pk: 1},
            [
                PaymentInput("cash", D("50")),
                PaymentInput("credit", D("1000"), 3),
            ],
        )
        self.assertEqual(sale.change, D("20"))
        self.assertEqual(sale.payments.get(method="cash").amount, D("30"))
        shares = list(sale.entries.filter(status="open").values_list("amount", flat=True))
        self.assertEqual(shares, [D("333.33"), D("333.33"), D("333.34")])
        self.assertEqual(sale.entries.total(), sale.total)
        due = sale.entries.filter(status="open").first().due_date
        self.assertEqual((due - timezone.localdate()).days, 30)

    def test_invalid_payments(self):
        cases = [
            [],
            [PaymentInput("pix", D("59.99"))],
            [PaymentInput("pix", D("60.01"))],
            [PaymentInput("pix", D("60")), PaymentInput("cash", D("10"))],
            [PaymentInput("credit", D("60"), 13)],
            [PaymentInput("credit", D("60"), 0)],
            [PaymentInput("transfer", D("60"))],
            [PaymentInput("pix", D("70")), PaymentInput("cash", D("-10"))],
            [PaymentInput("pix", D("30")), PaymentInput("pix", D("30"))],
            [PaymentInput("pix", D("59.95")), PaymentInput("credit", D("0.05"), 12)],
        ]
        for payments in cases:
            with self.subTest(payments=payments), self.assertRaises(SaleError):
                create_sale(self.session, {self.cable.pk: 2}, payments, self.seller)
        self.assert_nothing_recorded()

    def test_discount_limit_by_role(self):
        self.sell(payments=[PaymentInput("pix", D("57"))], discount=D("3"))
        with self.assertRaisesMessage(SaleError, "acima do seu limite"):
            self.sell(payments=[PaymentInput("pix", D("56.99"))], discount=D("3.01"))
        manager_session = open_session(self.manager, D("0"))
        sale = self.sell(
            payments=[PaymentInput("pix", D("30"))],
            discount=D("30"),
            seller=self.manager,
            session=manager_session,
        )
        self.assertEqual(sale.total, D("30"))
        for discount in (D("60"), D("-1")):
            with self.assertRaises(SaleError):
                self.sell(discount=discount, seller=self.manager, session=manager_session)

    def test_discount_allocation_never_loses_cents(self):
        for discount, amounts in (
            (D("10"), [D("33.33"), D("33.33"), D("33.34")]),
            (D("0.01"), [D("5"), D("5"), D("5")]),
            (D("99.98"), [D("0.01"), D("99.97"), D("0.01")]),
        ):
            shares = allocate_discount(discount, amounts)
            self.assertEqual(sum(shares), discount)
            for share, amount in zip(shares, amounts, strict=True):
                self.assertTrue(0 <= share <= amount)

    def test_cents_that_floats_cannot_represent(self):
        for price, discount in (("1948.90", "58.47"), ("0.30", "0.01"), ("4128.70", "123.86")):
            Product.objects.filter(pk=self.cable.pk).update(price=D(price))
            total = D(price) - D(discount)
            sale = self.sell(
                {self.cable.pk: 1}, [PaymentInput("cash", total)], discount=D(discount)
            )
            sale.refresh_from_db()
            self.assertEqual(sale.total, total)
        drawer = self.session.cash_in_drawer()
        self.assertEqual(drawer, D("100") + D("1890.43") + D("0.29") + D("4004.84"))
        self.assertEqual(close_session(self.session, drawer, self.seller).difference, 0)

    def test_price_change_is_reported(self):
        with self.assertRaisesMessage(SaleError, "preço"):
            self.sell(expected_total=D("50"))
        self.assert_nothing_recorded()

    def test_same_request_is_registered_once(self):
        request_id = uuid.uuid4()
        first = self.sell(request_id=request_id)
        self.assertEqual(self.sell(request_id=request_id), first)
        self.assertEqual(self.stock(self.cable), 8)
        with self.assertRaisesMessage(SaleError, "já foi registrado"):
            self.sell(
                {self.cable.pk: 1}, [PaymentInput("pix", D("30"))], request_id=request_id
            )

    def test_cancel_restores_stock_finance_and_cash(self):
        balance = cash_balance()
        sale = self.sell(
            {self.phone.pk: 1, self.cable.pk: 1},
            [PaymentInput("cash", D("30")), PaymentInput("credit", D("1000"), 2)],
        )
        self.assertEqual(self.session.cash_in_drawer(), D("130"))
        cancel_sale(sale, self.manager, reason="Desistência")
        self.assertEqual((self.stock(self.cable), self.stock(self.phone)), (10, 3))
        self.assertEqual(Product.objects.get(pk=self.phone.pk).cost, D("700"))
        self.assertEqual(self.session.cash_in_drawer(), D("100"))
        self.assertEqual(cash_balance(), balance)
        self.assertFalse(sale.entries.open().exists())
        self.assertEqual(sale.entries.filter(status="canceled").count(), 2)
        self.assertFalse(any(entry.is_reopenable for entry in sale.entries.all()))
        with self.assertRaises(SaleError):
            cancel_sale(sale, self.manager, reason="De novo")

    def test_cancel_after_closing_uses_the_managers_drawer(self):
        sale = self.sell(payments=[PaymentInput("cash", D("60"))])
        close_session(self.session, D("160"), self.seller)
        with self.assertRaisesMessage(SaleError, "Abra o seu caixa"):
            cancel_sale(sale, self.manager, reason="Troca")
        self.assertEqual(self.stock(self.cable), 8)
        drawer = open_session(self.manager, D("100"))
        cancel_sale(sale, self.manager, reason="Troca")
        self.assertEqual(drawer.cash_in_drawer(), D("40"))
        self.session.refresh_from_db()
        self.assertEqual(self.session.difference, 0)

    def test_session_rules(self):
        with self.assertRaisesMessage(SaleError, "já tem um caixa"):
            open_session(self.seller, D("0"))
        with self.assertRaisesMessage(SaleError, "próprio caixa"):
            self.sell(seller=self.other)
        self.sell(payments=[PaymentInput("cash", D("60"))])
        move_cash(self.session, CashMovement.Kind.SUPPLY, D("40"), self.seller, reason="Troco")
        move_cash(self.session, CashMovement.Kind.WITHDRAWAL, D("150"), self.seller, reason="Cofre")
        with self.assertRaisesMessage(SaleError, "dinheiro suficiente"):
            move_cash(self.session, CashMovement.Kind.WITHDRAWAL, D("51"), self.seller, reason="x")
        closed = close_session(self.session, D("45"), self.seller)
        self.assertEqual((closed.expected_amount, closed.difference), (D("50"), D("-5")))
        with self.assertRaisesMessage(SaleError, "já foi fechado"):
            self.sell()

    def test_inactive_product_is_refused(self):
        Product.objects.filter(pk=self.cable.pk).update(is_active=False)
        with self.assertRaisesMessage(SaleError, "inativo"):
            self.sell()


class SalesPagesTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.seller)
        self.url = reverse("sales:pos_checkout")

    def payload(self, **changes):
        return {
            "request_id": uuid.uuid4().hex,
            "customer": self.customer.pk,
            "discount": "0.00",
            "total": "60.00",
            "items": [{"product": self.cable.pk, "quantity": 2}],
            "payments": [{"method": "cash", "amount": "100.00", "installments": 1}],
            **changes,
        }

    def post(self, data):
        body = data if isinstance(data, (str, bytes)) else json.dumps(data)
        return self.client.post(self.url, body, content_type="application/json")

    def test_checkout(self):
        response = self.post(self.payload())
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["change"], "40.00")
        receipt = self.client.get(response.json()["receipt"])
        self.assertContains(receipt, "R$ 60,00")
        self.assertContains(receipt, "sem valor fiscal")

    def test_malformed_payloads(self):
        cases = [
            "{",
            b"\xff\xfe",
            "[]",
            "null",
            self.payload(items="x"),
            self.payload(items=[None]),
            self.payload(items=[{"product": self.cable.pk, "quantity": -1}]),
            self.payload(discount="NaN"),
            self.payload(request_id="abc"),
            self.payload(payments=[{"method": "boleto", "amount": "60"}]),
        ]
        for data in cases:
            with self.subTest(data=data):
                self.assertEqual(self.post(data).status_code, 400)
        self.assertEqual(self.post(self.payload(items=[])).status_code, 409)
        self.assertEqual(self.post(self.payload(customer=999)).status_code, 409)
        self.assert_nothing_recorded()

    def test_product_search(self):
        url = reverse("sales:pos_products")
        data = self.client.get(url, {"q": "7891234567895"}).json()
        self.assertEqual(data["exact"], self.cable.pk)
        data = self.client.get(url, {"q": "camera"}).json()
        self.assertEqual([row["name"] for row in data["results"]], ["Câmera"])
        self.assertNotIn("cost", data["results"][0])
        data = self.client.get(url, {"ids": f"{self.cable.pk},x,"}).json()
        self.assertEqual(len(data["results"]), 1)
        data = self.client.get(reverse("sales:pos_customers"), {"q": "529.982"}).json()
        self.assertEqual(data["results"][0]["id"], self.customer.pk)

    def test_pos_requires_open_session(self):
        self.assertContains(self.client.get(reverse("sales:pos")), "Buscar produto")
        close_session(self.session, D("100"), self.seller)
        self.assertRedirects(self.client.get(reverse("sales:pos")), reverse("sales:session_open"))
        self.assertEqual(self.post(self.payload()).status_code, 409)

    def test_session_flow_in_the_browser(self):
        data = {"kind": "withdrawal", "amount": "30,50", "reason": "Cofre"}
        self.client.post(reverse("sales:session_movement"), data)
        page = self.client.get(self.session.get_absolute_url())
        self.assertContains(page, "R$ 69,50")
        self.client.post(reverse("sales:session_close"), {"counted_amount": "69,50"})
        self.session.refresh_from_db()
        self.assertEqual(self.session.difference, 0)
        self.client.post(reverse("sales:session_open"), {"opening_amount": "0"})
        self.assertEqual(CashSession.objects.filter(closed_at=None).count(), 1)

    def test_seller_sees_only_own_sales_and_sessions(self):
        mine = self.sell()
        other_session = open_session(self.other, D("0"))
        theirs = self.sell(seller=self.other, session=other_session)
        page = self.client.get(reverse("sales:sale_list"))
        self.assertContains(page, mine.number)
        self.assertNotContains(page, theirs.number)
        for url in (
            theirs.get_absolute_url(),
            reverse("sales:sale_receipt", args=[theirs.pk]),
            other_session.get_absolute_url(),
        ):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotContains(self.client.get(mine.get_absolute_url()), "Lucro")
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(theirs.get_absolute_url()), "Lucro bruto")

    def test_only_managers_cancel(self):
        sale = self.sell()
        url = reverse("sales:sale_cancel", args=[sale.pk])
        self.assertEqual(self.client.post(url, {"reason": "x"}).status_code, 403)
        self.client.force_login(self.manager)
        self.assertContains(self.client.post(url, {"reason": ""}), "obrigatório")
        self.assertRedirects(
            self.client.post(url, {"reason": "Defeito"}), sale.get_absolute_url()
        )
        self.assertContains(self.client.get(sale.get_absolute_url()), "Defeito")

    def test_customer_page_lists_purchases(self):
        sale = self.sell(customer=self.customer)
        self.assertContains(self.client.get(self.customer.get_absolute_url()), sale.number)
