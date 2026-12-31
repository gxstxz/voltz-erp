from datetime import date, timedelta
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Category, Product
from finance.cashflow import cash_balance, monthly_cashflow, parse_month
from finance.models import Entry
from finance.services import (
    FinanceError,
    cancel_entry,
    reopen,
    save_entry,
    settle,
    split_amount,
)
from partners.models import Supplier
from purchasing.models import PurchaseOrder
from purchasing.services import receive_order, save_order, send_order

D = Decimal


class FinanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("financeiro", role=Role.FINANCE)
        cls.today = timezone.localdate()

    def setUp(self):
        self.client.force_login(self.user)

    def entry(self, kind="payable", amount="100", due=0, **kwargs):
        category = "rent" if kind == "payable" else "other_income"
        entry = Entry(
            kind=kind,
            category=category,
            description=kwargs.pop("description", "Aluguel"),
            amount=D(amount),
            due_date=self.today + timedelta(days=due),
            **kwargs,
        )
        return save_entry(entry, self.user)

    def test_split_amount(self):
        self.assertEqual(split_amount(D("100"), 3), [D("33.33"), D("33.33"), D("33.34")])
        for total in ("0.05", "999.99", "1234.56"):
            for parts in range(1, 13):
                self.assertEqual(sum(split_amount(D(total), parts)), D(total))

    def test_settle_reopen_and_cancel(self):
        entry = settle(
            self.entry(), self.user, paid_on=self.today, method="pix", paid_amount=D("105")
        )
        self.assertEqual(cash_balance(), D("-105"))
        for action in (cancel_entry, save_entry):
            with self.assertRaises(FinanceError):
                action(entry, self.user)
        with self.assertRaises(FinanceError):
            settle(entry, self.user, paid_on=self.today, method="pix")
        entry = reopen(entry, self.user)
        self.assertEqual((entry.status, cash_balance()), ("open", 0))
        self.assertEqual(cancel_entry(entry, self.user).status, "canceled")

    def test_future_settlement_is_refused(self):
        with self.assertRaises(FinanceError):
            settle(
                self.entry(), self.user, paid_on=self.today + timedelta(days=1), method="pix"
            )

    def test_purchase_receipt_creates_payable(self):
        supplier = Supplier.objects.create(name="Fornecedor", payment_days=21)
        product = Product.objects.create(
            name="Cabo", sku="C", category=Category.objects.create(name="X"), price=30
        )
        order = save_order(
            PurchaseOrder(supplier=supplier), [(product, 10, D("8.50"))], self.user
        )
        send_order(order, self.user)
        receipt = receive_order(order, {order.items.get().pk: 4}, self.user)
        entry = Entry.objects.get()
        self.assertEqual((entry.amount, entry.supplier), (D("34.00"), supplier))
        self.assertEqual(entry.due_date, self.today + timedelta(days=21))
        self.assertFalse(entry.is_editable)
        with self.assertRaises(FinanceError):
            cancel_entry(entry, self.user)

        # A migração deve gerar a mesma conta para recebimentos antigos.
        Entry.objects.all().delete()
        import_module("finance.migrations.0002_purchase_payables").create_payables(apps, None)
        migrated = Entry.objects.get()
        self.assertEqual(
            (migrated.amount, migrated.due_date, migrated.source),
            (entry.amount, entry.due_date, receipt),
        )

    def test_entry_form(self):
        url = reverse("finance:payable_create")
        data = {
            "description": "Conta de luz",
            "category": "utilities",
            "amount": "1.250,75",
            "due_date": self.today.isoformat(),
        }
        self.client.post(url, data)
        entry = Entry.objects.get()
        self.assertEqual((entry.kind, entry.amount), ("payable", D("1250.75")))
        self.assertContains(self.client.post(url, {**data, "category": "sale"}), "válida")
        self.assertContains(self.client.post(url, {**data, "amount": "0"}), "Confira")
        self.client.post(
            reverse("finance:entry_update", args=[entry.pk]), {**data, "amount": "900,00"}
        )
        entry.refresh_from_db()
        self.assertEqual(entry.amount, D("900"))

    def test_settle_page_and_actions(self):
        entry = self.entry(amount="1500")
        url = reverse("finance:entry_settle", args=[entry.pk])
        self.assertContains(self.client.get(url), 'value="1.500,00"')
        data = {"paid_on": self.today.isoformat(), "paid_amount": "1.500,00", "method": "transfer"}
        self.assertRedirects(self.client.post(url, data), reverse("finance:payable_list"))
        self.assertRedirects(self.client.get(url), entry.get_absolute_url())
        self.client.post(reverse("finance:entry_reopen", args=[entry.pk]))
        self.client.post(reverse("finance:entry_cancel", args=[entry.pk]))
        entry.refresh_from_db()
        self.assertEqual(entry.status, "canceled")

    def test_lists_filters_and_totals(self):
        self.entry(description="Vencida", due=-3, amount="10")
        self.entry(description="Futura", due=5, amount="20")
        self.entry(description="Receita", kind="receivable")
        url = reverse("finance:payable_list")
        page = self.client.get(url)
        self.assertContains(page, "R$ 30,00")
        self.assertNotContains(page, "Receita")
        page = self.client.get(url, {"situacao": "vencidas"})
        self.assertContains(page, "Vencida</a>")
        self.assertNotContains(page, "Futura")
        page = self.client.get(url, {"vencimento": "7"})
        self.assertNotContains(page, "Vencida</a>")

    def test_monthly_cashflow(self):
        def paid(kind, amount, day):
            settle(self.entry(kind, amount), self.user, paid_on=day, method="pix")

        paid("receivable", "500", date(2026, 1, 31))
        paid("receivable", "300", date(2026, 2, 1))
        paid("payable", "120", date(2026, 2, 1))
        paid("payable", "80", date(2026, 2, 28))
        flow = monthly_cashflow(date(2026, 2, 1))
        self.assertEqual(
            (flow["opening"], flow["income"], flow["expense"], flow["closing"]),
            (500, 300, 200, 600),
        )
        self.assertEqual([day["balance"] for day in flow["days"]], [680, 600])
        self.assertIsNone(flow["forecast"])

    def test_forecast_includes_overdue(self):
        self.entry("receivable", "1000", due=-2)
        self.entry("payable", "400")
        forecast = monthly_cashflow(self.today.replace(day=1))["forecast"]
        self.assertEqual(forecast["balance"], D("600"))

    def test_cashflow_page_tolerates_bad_month(self):
        for value in ("", "abc", "2026-13", "9999-01", "2026-02"):
            url = reverse("finance:cashflow")
            self.assertEqual(self.client.get(url, {"mes": value}).status_code, 200)
        self.assertEqual(parse_month("2026-02", self.today), date(2026, 2, 1))
