"""Simula meses de operação da loja, dia a dia, pelos mesmos serviços usados nas telas."""

import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from accounts.models import User
from catalog.models import Product
from core.money import CENT, ZERO
from finance.models import Entry, PaymentMethod
from finance.services import save_entry, settle
from hr.models import Goal
from hr.payroll import generate as generate_payroll
from hr.services import close_month, month_after, statement
from inventory.models import StockMovement
from inventory.services import register_movement
from partners.models import Customer, Supplier
from purchasing.models import PurchaseOrder
from purchasing.services import cancel_order, receive_order, save_order, send_order
from sales.models import CashMovement, Sale
from sales.services import (
    PaymentInput,
    cancel_sale,
    close_session,
    create_sale,
    discount_limit,
    move_cash,
    open_session,
    return_items,
)

# Quanto cada categoria (prefixo do SKU) vende em relação às outras.
POPULARITY = {
    "CEL": 7, "INF": 2, "AUD": 9, "WEA": 5, "PER": 9, "CAB": 20, "CAP": 18, "CAS": 7, "ARM": 7,
}  # fmt: skip

MONTHLY_EXPENSES = [
    (5, "Aluguel da loja", Entry.Category.RENT, Decimal("4500.00")),
    (10, "Energia, água e internet", Entry.Category.UTILITIES, Decimal("1180.00")),
    (15, "Anúncios em redes sociais", Entry.Category.MARKETING, Decimal("900.00")),
    (20, "Impostos do mês", Entry.Category.TAX, Decimal("3200.00")),
]


def simulate_commissions(goals, accountant):
    """Define metas, fecha a comissão dos meses encerrados e paga as que já venceram.

    `goals` é {funcionário: meta mensal, ou None}.
    """
    first_sale = Sale.objects.order_by("created_at").first()
    today = timezone.localdate()
    month = timezone.localdate(first_sale.created_at if first_sale else None).replace(day=1)
    while month <= today:
        for employee, goal in goals.items():
            if goal:
                # Novembro e dezembro têm mais movimento.
                amount = goal * Decimal("1.4") if month.month > 10 else goal
                Goal.objects.get_or_create(employee=employee, month=month, defaults={"amount": amount})
            if not statement(employee, month).can_close:
                continue
            closed_at = datetime.combine(
                month_after(month), time(9), tzinfo=timezone.get_current_timezone()
            )
            closing = close_month(employee, month, accountant, when=closed_at)
            entry = closing.entries.first()
            if entry and entry.due_date <= today:
                method = PaymentMethod.TRANSFER
                settle(entry, accountant, paid_on=entry.due_date, method=method)
        month = month_after(month)


class StoreSimulation:
    def __init__(self, days, skus):
        self.rng = random.Random(2026)
        self.last_day = timezone.localdate() - timedelta(days=1)
        self.first_day = self.last_day - timedelta(days=days - 1)
        self.skus = skus
        users = {user.username: user for user in User.objects.all()}
        self.manager = users["gerente"]
        self.stockist = users["estoque"]
        self.accountant = users["financeiro"]
        self.sellers = [users["vendedor"], users["vendedor2"], self.manager]
        self.customers = list(Customer.objects.filter(is_active=True))
        # O nome fantasia de cada fornecedor começa pela marca que ele vende.
        self.suppliers = {s.trade_name.split()[0]: s for s in Supplier.objects.all()}
        self.deliveries = {}  # marca: (dia da entrega, pedido)

    def at(self, day, hour, minute=0):
        return datetime.combine(day, time(hour, minute), tzinfo=timezone.get_current_timezone())

    def run(self):
        self.stock_shelves()
        day = self.first_day
        while day <= self.last_day:
            self.receive_deliveries(day)
            if day.weekday() != 6:
                self.sell(day)
            self.pay_bills(day)
            self.restock(day)
            day += timedelta(days=1)
        self.leave_orders_in_progress()

    def stock_shelves(self):
        opening = self.at(self.first_day, 7)
        save_entry(
            Entry(
                kind=Entry.Kind.RECEIVABLE,
                category=Entry.Category.CAPITAL,
                description="Capital inicial dos sócios",
                amount=Decimal("60000.00"),
                due_date=self.first_day,
                created_at=opening,
            ),
            self.accountant,
        )
        for product in Product.objects.filter(sku__in=self.skus).order_by("pk"):
            register_movement(
                product,
                StockMovement.Kind.INITIAL,
                product.min_stock + self.rng.randint(1, product.min_stock * 2),
                self.stockist,
                reason="Implantação do sistema",
                when=opening,
            )

    # --- Vendas ---------------------------------------------------------------

    def return_something(self, day):
        """De vez em quando, um cliente devolve uma unidade comprada há poucos dias."""
        if self.rng.random() > 0.06:
            return
        recent = Sale.objects.completed().filter(
            returned=0, created_at__gte=self.at(day - timedelta(days=10), 0)
        )
        items = [sale.items.first() for sale in recent.order_by("pk") if sale.items.count() > 1]
        if items:
            item = self.rng.choice(items)
            reason = self.rng.choice(("Cliente se arrependeu", "Não serviu no aparelho"))
            when = self.at(day, 9, 5)
            return_items(
                item.sale, {item.pk: 1}, self.manager, method="pix", reason=reason, when=when
            )

    def sell(self, day):
        self.return_something(day)
        products = {p.pk: p for p in Product.objects.filter(sku__in=self.skus, is_active=True)}
        weights = {pk: POPULARITY[p.sku[:3]] for pk, p in products.items()}
        stock = {pk: product.stock for pk, product in products.items()}

        busy = 1.5 if day.weekday() == 5 else 1
        busy *= {11: 1.3, 12: 1.6}.get(day.month, 1)
        turns = []
        for seller, share in zip(self.sellers, (2.4, 2.0, 0.6), strict=True):
            turns += [seller] * int(share * busy * self.rng.uniform(0.4, 1.6) + 0.5)
        self.rng.shuffle(turns)
        sessions = {
            seller: open_session(seller, Decimal("200.00"), when=self.at(day, 9))
            for seller in self.sellers
            if seller in turns
        }
        # Um minuto diferente para cada venda, em ordem, como no extrato real.
        minutes = sorted(self.rng.sample(range(10, 540), len(turns)))
        for minute, seller in zip(minutes, turns, strict=True):
            when = self.at(day, 9) + timedelta(minutes=minute)
            self.sell_one(sessions[seller], seller, products, weights, stock, when)
        for seller, session in sessions.items():
            self.close(session, seller, day)

    def sell_one(self, session, seller, products, weights, stock, when):
        available = [pk for pk, quantity in stock.items() if quantity > 0]
        if not available:
            return
        cart = {}
        for _ in range(self.rng.choices((1, 2, 3), (60, 30, 10))[0]):
            pk = self.rng.choices(available, [weights[pk] for pk in available])[0]
            wanted = self.rng.choice((1, 1, 1, 2)) if products[pk].price < 100 else 1
            cart[pk] = min(wanted, stock[pk])
        subtotal = sum(products[pk].price * quantity for pk, quantity in cart.items())

        discount = ZERO
        if self.rng.random() < 0.15:
            percent = self.rng.choice((3, 5, 10) if seller == self.manager else (2, 3, 5))
            discount = (subtotal * percent / 100).quantize(CENT)
            discount = min(discount, discount_limit(seller, subtotal))
        total = subtotal - discount
        sale = create_sale(
            session,
            cart,
            self.choose_payments(total),
            seller,
            customer=self.rng.choice(self.customers) if self.rng.random() < 0.55 else None,
            discount=discount,
            when=when,
        )
        if self.rng.random() < 0.015:
            reason = self.rng.choice(("Cliente desistiu da compra", "Produto errado no carrinho"))
            cancel_sale(sale, self.manager, reason=reason, when=when + timedelta(seconds=40))
            return
        for pk, quantity in cart.items():
            stock[pk] -= quantity

    def choose_payments(self, total):
        if total < 150:
            method = self.rng.choices(
                (PaymentMethod.CASH, PaymentMethod.PIX, PaymentMethod.DEBIT), (30, 45, 25)
            )[0]
            if method == PaymentMethod.CASH:
                tendered = (total / 10).to_integral_value(rounding="ROUND_CEILING") * 10
                return [PaymentInput(method, tendered)]
            return [PaymentInput(method, total)]
        if self.rng.random() < 0.08:
            pix = (total / 3).quantize(CENT)
            return [
                PaymentInput(PaymentMethod.PIX, pix),
                PaymentInput(PaymentMethod.CREDIT, total - pix, self.rng.randint(1, 6)),
            ]
        method = self.rng.choices(
            (PaymentMethod.PIX, PaymentMethod.DEBIT, PaymentMethod.CREDIT), (40, 15, 45)
        )[0]
        installments = 1
        if method == PaymentMethod.CREDIT:
            installments = self.rng.randint(2, 10) if total > 600 else self.rng.randint(1, 3)
        return [PaymentInput(method, total, installments)]

    def close(self, session, seller, day):
        drawer = session.cash_in_drawer()
        if drawer > 500:
            move_cash(
                session,
                CashMovement.Kind.WITHDRAWAL,
                drawer - 200,
                seller,
                reason="Recolhimento para o cofre",
                when=self.at(day, 18, 30),
            )
            drawer = Decimal("200.00")
        counted, notes = drawer, ""
        if self.rng.random() < 0.04:
            counted, notes = drawer - self.rng.choice((2, 5, 10)), "Possível erro no troco"
        close_session(session, counted, seller, notes=notes, when=self.at(day, 19))

    # --- Compras --------------------------------------------------------------

    def order(self, supplier, products, created, *, send=True):
        items = [
            (
                product,
                product.min_stock * (2 if product.cost > 300 else 3),
                (product.cost * self.rng.randint(97, 104) / 100).quantize(CENT),
            )
            for product in products
        ]
        order = PurchaseOrder(
            supplier=supplier,
            created_at=created,
            expected_date=timezone.localdate(created) + timedelta(days=7),
        )
        order = save_order(order, items, self.stockist)
        return send_order(order, self.stockist, when=created) if send else order

    def restock(self, day):
        low = {}
        for product in Product.objects.filter(sku__in=self.skus).low_stock().select_related("brand"):
            low.setdefault(product.brand.name, []).append(product)
        for brand, products in low.items():
            if brand not in self.deliveries and brand in self.suppliers:
                order = self.order(self.suppliers[brand], products, self.at(day, 20))
                arrival = day + timedelta(days=self.rng.randint(3, 8))
                self.deliveries[brand] = (arrival, order)

    def receive_deliveries(self, day):
        for brand, (arrival, order) in list(self.deliveries.items()):
            if arrival <= day:
                self.receive(order, self.at(day, 8))
                del self.deliveries[brand]

    def receive(self, order, when, *, part=1):
        receive_order(
            order,
            {item.pk: max(1, item.quantity // part) for item in order.items.all()},
            self.stockist,
            invoice_number=f"NF {self.rng.randint(1000, 9999)}",
            when=when,
        )

    def leave_orders_in_progress(self):
        """Deixa um pedido em cada situação, para as telas terem o que mostrar."""
        brands = iter(self.suppliers.items())
        for outcome in ("canceled", "draft", "partial"):
            brand, supplier = next(brands)
            products = list(Product.objects.filter(brand__name=brand, sku__in=self.skus)[:3])
            created = self.at(self.last_day, 20, 30)
            order = self.order(supplier, products, created, send=outcome != "draft")
            if outcome == "canceled":
                cancel_order(order, self.stockist, when=created)
            elif outcome == "partial":
                self.receive(order, self.at(self.last_day, 21), part=2)

    # --- Financeiro -----------------------------------------------------------

    def pay_bills(self, day):
        if day.day == 1:
            last_month = (day - timedelta(days=1)).replace(day=1)
            generate_payroll(last_month, self.accountant, when=self.at(day, 9))
        for due_day, description, category, amount in MONTHLY_EXPENSES:
            if day.day == due_day:
                variation = self.rng.randint(92, 110) if amount < 4000 else 100
                save_entry(
                    Entry(
                        kind=Entry.Kind.PAYABLE,
                        category=category,
                        description=f"{description}, {day:%m/%Y}",
                        amount=(amount * variation / 100).quantize(CENT),
                        due_date=day,
                        created_at=self.at(day, 9),
                    ),
                    self.accountant,
                )
        for entry in Entry.objects.open().filter(due_date__lte=day):
            # A operadora do cartão paga em dia; a loja às vezes atrasa uns dias.
            is_late = entry.kind == Entry.Kind.PAYABLE and entry.due_date > day - timedelta(days=4)
            if is_late and self.rng.random() < 0.4:
                continue
            is_card = entry.category == Entry.Category.SALE
            method = PaymentMethod.CREDIT if is_card else PaymentMethod.TRANSFER
            settle(entry, self.accountant, paid_on=day, method=method)
