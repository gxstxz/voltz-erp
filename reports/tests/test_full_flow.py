from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Category, Product
from finance.cashflow import cash_balance
from finance.models import Entry
from hr.models import Employee
from hr.services import current_commission
from partners.models import Supplier
from purchasing.models import PurchaseOrder
from purchasing.services import receive_order, save_order, send_order
from reports import services as reports
from reports.periods import Period
from sales.services import (
    PaymentInput,
    cancel_sale,
    close_session,
    create_sale,
    open_session,
)

D = Decimal


class FullFlowTests(TestCase):
    """Comprar, receber, abrir caixa, vender, fechar caixa e conferir todas as áreas."""

    def test_purchase_to_dashboard(self):
        stock = User.objects.create_user("estoque", role=Role.STOCK)
        manager = User.objects.create_user("gerente", role=Role.MANAGER)
        seller = User.objects.create_user("vendedor", role=Role.SELLER)
        Employee.objects.create(
            name="Bia", position="Vendedora", hired_on=date(2020, 1, 1),
            salary=D("2000"), user=seller, commission_rate=D("2"),
        )  # fmt: skip
        product = Product.objects.create(
            name="Fone", sku="FONE", category=Category.objects.create(name="Áudio"), price=D("100")
        )

        # Compra: entra no estoque e vira conta a pagar.
        supplier = Supplier.objects.create(name="Fornecedor")
        order = save_order(PurchaseOrder(supplier=supplier), [(product, 10, D("60"))], stock)
        order = send_order(order, stock)
        receive_order(order, {order.items.get().pk: 10}, stock)
        product.refresh_from_db()
        self.assertEqual((product.stock, product.cost), (10, D("60")))
        self.assertEqual(Entry.objects.payable().open().total(), D("600"))

        # Venda: uma em dinheiro e uma no Pix, que depois é cancelada.
        session = open_session(seller, D("50"))
        create_sale(session, {product.pk: 3}, [PaymentInput("cash", D("300"))], seller)
        canceled = create_sale(session, {product.pk: 2}, [PaymentInput("pix", D("200"))], seller)
        cancel_sale(canceled, manager, reason="Desistência")
        session = close_session(session, D("350"), seller)
        self.assertEqual(session.difference, 0)

        product.refresh_from_db()
        self.assertEqual(product.stock, 7)
        self.assertEqual(cash_balance(), D("300"))
        self.assertEqual(current_commission(seller).total, D("6"))

        today = timezone.localdate()
        result = reports.income_statement(Period(today, today))
        self.assertEqual((result.sales.revenue, result.sales.profit), (D("300"), D("120")))
        self.assertEqual(result.net, D("120"))
        self.client.force_login(manager)
        values = [item["value"] for item in self.client.get("/").context["indicators"]]
        self.assertEqual(values, ["R$ 300,00", "R$ 120,00", "R$ 300,00", "66,7%"])
