"""Devolução parcial, taxas de cartão e diferença de caixa."""

from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from catalog.models import Product
from core.models import StoreSettings
from finance.cashflow import cash_balance
from finance.models import Entry
from finance.services import settle
from reports import services as reports
from reports.periods import read_period
from sales.models import SaleReturn
from sales.services import (
    PaymentInput,
    SaleError,
    cancel_sale,
    close_session,
    open_session,
    return_items,
)

from .test_sales import SalesTestCase

D = Decimal


class ReturnTests(SalesTestCase):
    def give_back(self, sale, quantity=1, product=None, method="pix", **kwargs):
        item = sale.items.get(product=product or self.cable)
        kwargs.setdefault("reason", "Defeito")
        return return_items(sale, {item.pk: quantity}, self.manager, method=method, **kwargs)

    def today(self):
        return read_period({"periodo": "hoje"})

    def test_return_updates_stock_money_and_reports(self):
        sale = self.sell({self.cable.pk: 3}, [PaymentInput("cash", D("90"))])
        self.give_back(sale, method="cash")
        sale.refresh_from_db()
        self.assertEqual(self.stock(self.cable), 8)
        self.assertEqual((sale.total, sale.returned, sale.net_total), (D("90"), D("30"), D("60")))
        self.assertEqual(sale.profit, D("40"))
        self.assertEqual(self.session.cash_in_drawer(), D("160"))
        self.assertEqual(cash_balance(), D("60"))
        result = reports.totals(self.today())
        self.assertEqual((result.revenue, result.cost, result.quantity), (D("60"), D("20"), 2))
        self.assertEqual(
            reports.by_payment_method(self.today()),
            [("Dinheiro", D("90")), ("Devolvido aos clientes", D("-30"))],
        )

    def test_discount_and_several_returns_never_lose_cents(self):
        sale = self.sell(
            {self.cable.pk: 7}, [PaymentInput("pix", D("199.99"))], discount=D("10.01"),
            seller=self.manager, session=open_session(self.manager, D("0")),
        )  # fmt: skip
        values = [self.give_back(sale).total for _ in range(6)]
        self.assertEqual(sum(values), (D("199.99") * 6 / 7).quantize(D("0.01")))
        item = sale.items.get()
        self.assertEqual(item.returned_discount + item.returned_total, D("180"))
        result = reports.totals(self.today())
        self.assertEqual(result.revenue, D("199.99") - sum(values))
        self.assertEqual(result.gross, D("30"))

    def test_invalid_returns_record_nothing(self):
        sale = self.sell()
        item = sale.items.get()
        cases = [
            ({item.pk: 3}, "pix", "até 2"),
            ({item.pk: -1}, "pix", "até 2"),
            ({item.pk: 0}, "pix", "pelo menos um"),
            ({item.pk: 2}, "pix", "cancele a venda"),
            ({item.pk + 99: 1}, "pix", "não pertence"),
            ({item.pk: 1}, "credit", "inválida"),
        ]
        for quantities, method, message in cases:
            with self.subTest(message=message), self.assertRaisesMessage(SaleError, message):
                return_items(sale, quantities, self.manager, method=method, reason="x")
        with self.assertRaisesMessage(SaleError, "acabou de ser registrada"):
            self.give_back(sale, expected_returned=D("30"))
        self.assertFalse(SaleReturn.objects.exists())
        self.assertEqual(self.stock(self.cable), 8)

    def test_card_refund_is_limited_to_what_the_card_paid(self):
        sale = self.sell(
            {self.phone.pk: 1, self.cable.pk: 1},
            [PaymentInput("debit", D("20")), PaymentInput("pix", D("1010"))],
        )
        with self.assertRaisesMessage(SaleError, "maior que o pago neste cartão"):
            self.give_back(sale, method="debit")
        self.give_back(sale, method="pix")

    def test_canceling_after_a_return_always_ends_in_zero(self):
        """Em qualquer combinação, a venda cancelada não deixa dinheiro sobrando nem faltando."""
        StoreSettings.objects.update_or_create(
            pk=1, defaults={"debit_fee": D("2"), "installment_fee": D("5")}
        )
        payments = {
            "pix": [PaymentInput("pix", D("1090"))],
            "cash": [PaymentInput("cash", D("1090"))],
            "debit": [PaymentInput("debit", D("1090"))],
            "credit": [PaymentInput("credit", D("1090"), 3)],
            "mixed": [PaymentInput("cash", D("90")), PaymentInput("credit", D("1000"), 3)],
        }
        for name, paid in payments.items():
            for method in ("cash", "pix", "credit", "debit"):
                if method in ("credit", "debit") and method not in {p.method for p in paid}:
                    continue
                with self.subTest(payment=name, refund=method):
                    drawer, balance = self.session.cash_in_drawer(), cash_balance()
                    sale = self.sell({self.phone.pk: 1, self.cable.pk: 3}, paid)
                    self.give_back(sale, method=method)
                    if name == "credit":
                        first = sale.entries.open().first()
                        settle(first, self.manager, paid_on=timezone.localdate(), method="credit")
                    cancel_sale(sale, self.manager, reason="Desistência")
                    self.assertEqual((self.stock(self.cable), self.stock(self.phone)), (10, 3))
                    pending = sale.entries.open().total()
                    self.assertEqual(cash_balance() + pending, balance)
                    # Devolver por outra forma troca de lugar o dinheiro, mas não a soma.
                    in_cash = name in ("cash", "mixed")
                    shift = {(True, "pix"): D("30"), (False, "cash"): D("-30")}.get((in_cash, method), 0)
                    self.assertEqual(self.session.cash_in_drawer(), drawer + shift)

    def test_page(self):
        sale = self.sell({self.cable.pk: 3}, [PaymentInput("pix", D("90"))])
        item = sale.items.get()
        url = reverse("sales:sale_return", args=[sale.pk])
        data = {"seen": "0", "method": "pix", "reason": "Defeito", f"item_{item.pk}": "1"}
        self.client.force_login(self.seller)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(url), '<option value="pix" selected>')
        self.assertContains(self.client.post(url, {**data, f"item_{item.pk}": "4"}), "Confira")
        self.assertRedirects(self.client.post(url, data), sale.get_absolute_url())
        # O mesmo formulário enviado de novo é recusado.
        self.assertContains(self.client.post(url, data), "acabou de ser registrada")
        self.assertContains(self.client.get(sale.get_absolute_url()), "Total após devoluções")
        receipt = self.client.get(reverse("sales:sale_receipt", args=[sale.pk]))
        self.assertContains(receipt, "Devolvido: 1 × Cabo")
        self.assertContains(self.client.get(reverse("sales:sale_list")), "devolvido R$ 30,00")


class CardFeeTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        StoreSettings.objects.update_or_create(
            pk=1,
            defaults={"debit_fee": D("2"), "credit_fee": D("3"), "installment_fee": D("5")},
        )

    def fees(self, payment):
        sale = self.sell({self.phone.pk: 1}, [payment])
        return sale, list(sale.entries.order_by("pk").values_list("fee", flat=True))

    def test_fee_depends_on_the_method(self):
        self.assertEqual(self.fees(PaymentInput("debit", D("1000")))[1], [D("20")])
        self.assertEqual(self.fees(PaymentInput("credit", D("1000"), 1))[1], [D("30")])
        self.assertEqual(self.fees(PaymentInput("pix", D("1000")))[1], [D("0")])

    def test_installments_receive_the_net_value(self):
        sale, fees = self.fees(PaymentInput("credit", D("1000"), 3))
        self.assertEqual(fees, [D("16.67")] * 3)
        self.assertEqual(sum(entry.amount for entry in sale.entries.all()), D("1000"))
        self.assertEqual(sale.entries.open().total(), D("949.99"))
        first = sale.entries.first()
        settle(first, self.manager, paid_on=timezone.localdate(), method="credit")
        self.assertEqual(cash_balance(), D("316.66"))
        # Mudar a taxa não altera o que já foi vendido.
        StoreSettings.objects.update(installment_fee=D("9"))
        self.assertEqual(sale.entries.open().first().fee, D("16.67"))

    def test_result_shows_fees_and_ignores_canceled_sales(self):
        sale, _ = self.fees(PaymentInput("debit", D("1000")))
        period = read_period({"periodo": "hoje"})
        statement = reports.income_statement(period)
        self.assertEqual((statement.card_fees, statement.net), (D("20"), D("280")))
        self.client.force_login(self.manager)
        page = self.client.get(reverse("reports:income"), {"periodo": "hoje"})
        self.assertContains(page, "Taxas de cartão")
        cancel_sale(sale, self.manager, reason="x")
        self.assertEqual(reports.income_statement(period).net, 0)
        self.assertEqual(cash_balance(), 0)


class CashDifferenceTests(SalesTestCase):
    def test_shortage_and_surplus_reach_the_finance_module(self):
        cases = [("95", "payable", D("-5")), ("107", "receivable", D("7")), ("100", None, D("0"))]
        period = read_period({"periodo": "hoje"})
        for counted, kind, effect in cases:
            with self.subTest(counted=counted):
                Entry.objects.all().delete()
                close_session(self.session, D(counted), self.seller)
                entry = self.session.entries.first()
                self.assertEqual(entry.kind if entry else None, kind)
                self.assertEqual(cash_balance(), effect)
                self.assertEqual(reports.income_statement(period).net, effect)
                if entry:
                    self.assertFalse(entry.is_reopenable or entry.is_editable)
                    self.client.force_login(self.manager)
                    page = self.client.get(entry.get_absolute_url())
                    self.assertContains(page, self.session.get_absolute_url())
                self.session = open_session(self.seller, D("100"))

    def test_stock_cost_is_untouched_by_a_return(self):
        sale = self.sell()
        Product.objects.filter(pk=self.cable.pk).update(cost=D("10"))
        return_items(sale, {sale.items.get().pk: 1}, self.manager, method="pix", reason="x")
        self.assertEqual(Product.objects.get(pk=self.cable.pk).cost, D("10"))
