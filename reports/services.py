"""Cálculos dos indicadores e relatórios. Só leitura: nada aqui altera dados.

Vendas canceladas e itens devolvidos ficam de fora de tudo, desde o dia da venda. Custo e preço são os gravados na venda,
então mudar o cadastro de um produto não altera o resultado de meses passados.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone
from django.utils.formats import date_format

from accounts.models import User
from catalog.models import Category, Product
from core.money import ZERO, to_cents
from finance.models import Entry, PaymentMethod
from inventory.models import StockMovement
from sales.models import Payment, Sale, SaleItem

_MONEY = DecimalField(max_digits=20, decimal_places=2)
_TOTALS = {
    "revenue": Sum(F("total") - F("returned_total")),
    "cost": Sum(
        ExpressionWrapper(
            (F("quantity") - F("returned_quantity")) * F("unit_cost"), output_field=_MONEY
        )
    ),
    "discount": Sum(F("discount") - F("returned_discount")),
    "quantity": Sum(F("quantity") - F("returned_quantity")),
    "sales": Count("sale", distinct=True),
}


def ratio(part, whole):
    """Percentual de `part` sobre `whole`, ou None quando não há base."""
    return part / whole * 100 if whole else None


@dataclass
class Result:
    """Resultado de um conjunto de vendas."""

    label: str = "Total"
    key: object = None
    revenue: Decimal = ZERO
    cost: Decimal = ZERO
    discount: Decimal = ZERO
    quantity: int = 0
    sales: int = 0

    @property
    def profit(self):
        return self.revenue - self.cost

    @property
    def margin(self):
        """Lucro bruto sobre o que foi vendido, em %."""
        return ratio(self.profit, self.revenue)

    @property
    def roi(self):
        """Lucro bruto sobre o custo do que foi vendido, em %."""
        return ratio(self.profit, self.cost)

    @property
    def average_ticket(self):
        return to_cents(self.revenue / self.sales) if self.sales else None

    @property
    def gross(self):
        return self.revenue + self.discount

    @property
    def discount_rate(self):
        return ratio(self.discount, self.gross)

    @classmethod
    def from_row(cls, row, label="Total", key=None):
        return cls(
            label=label,
            key=key,
            revenue=to_cents(row["revenue"]),
            cost=to_cents(row["cost"]),
            discount=to_cents(row["discount"]),
            quantity=row["quantity"] or 0,
            sales=row["sales"],
        )


def _items(period):
    return SaleItem.objects.filter(
        returned_quantity__lt=F("quantity"),
        sale__status=Sale.Status.COMPLETED,
        sale__created_at__gte=period.starts_at,
        sale__created_at__lt=period.ends_at,
    ).order_by()


def _sales(period):
    return Sale.objects.completed().filter(
        created_at__gte=period.starts_at, created_at__lt=period.ends_at
    )


def totals(period):
    return Result.from_row(_items(period).aggregate(**_TOTALS))


def _grouped(period, field_name, labels):
    rows = _items(period).values(key=F(field_name)).annotate(**_TOTALS)
    results = [Result.from_row(row, labels[row["key"]], row["key"]) for row in rows]
    return sorted(results, key=lambda r: (-r.revenue, r.label))


def by_product(period):
    return _grouped(period, "product", dict(Product.objects.values_list("pk", "name")))


def by_category(period):
    return _grouped(period, "product__category", dict(Category.objects.values_list("pk", "name")))


def by_seller(period):
    return _grouped(period, "sale__seller", {user.pk: str(user) for user in User.objects.all()})


def by_payment_method(period):
    sales = _sales(period)
    rows = (
        Payment.objects.filter(sale__in=sales)
        .order_by()
        .values("method")
        .annotate(total=Sum("amount"))
    )
    methods = [(PaymentMethod(row["method"]).label, to_cents(row["total"])) for row in rows]
    methods.sort(key=lambda pair: -pair[1])
    returned = to_cents(sales.aggregate(total=Sum("returned"))["total"])
    return methods + [("Devolvido aos clientes", -returned)] if returned else methods


def card_fees(period):
    """Taxas de cartão das vendas do período, inclusive das parcelas a receber."""
    return to_cents(_sales(period).aggregate(total=Sum("entries__fee"))["total"])


# --- Evolução no tempo ---------------------------------------------------


def _bucket(day, period):
    """Intervalo a que o dia pertence: dia, semana ou mês, conforme a duração."""
    if period.days <= 45:
        return day, f"{day:%d/%m}"
    if period.days <= 182:
        monday = day - timedelta(days=day.weekday())
        first, last = max(monday, period.start), min(monday + timedelta(days=6), period.end)
        return monday, f"{first:%d/%m} a {last:%d/%m}"
    first = day.replace(day=1)
    return first, date_format(first, "M/Y").lower()


def bucket_name(period):
    if period.days <= 45:
        return "dia"
    return "semana" if period.days <= 182 else "mês"


def timeline(period):
    """Um Result por dia, semana ou mês, incluindo os intervalos sem vendas."""
    rows = (
        _items(period)
        .annotate(day=TruncDate("sale__created_at"))
        .values("day")
        .annotate(**_TOTALS)
    )
    daily = {row["day"]: Result.from_row(row) for row in rows}
    buckets = {}
    day = period.start
    while day <= period.end:
        key, label = _bucket(day, period)
        bucket = buckets.setdefault(key, Result(label=label, key=key))
        if day in daily:
            for name in _TOTALS:
                setattr(bucket, name, getattr(bucket, name) + getattr(daily[day], name))
        day += timedelta(days=1)
    return list(buckets.values())


# --- Estoque -------------------------------------------------------------


@dataclass
class StockRow:
    product: Product
    sold: int = 0
    cost_sold: Decimal = ZERO
    profit: Decimal = ZERO
    average_units: Decimal = ZERO
    days: Decimal = ZERO  # dias com histórico dentro do período

    @property
    def average_value(self):
        """Valor médio parado em estoque no período, pelo custo atual."""
        return to_cents(self.average_units * self.product.cost)

    @property
    def turnover(self):
        """Quantas vezes o estoque médio foi vendido no período."""
        return self.sold / self.average_units if self.average_units else None

    @property
    def stock_return(self):
        """Lucro bruto do período sobre o valor médio parado em estoque, em %."""
        return ratio(self.profit, self.average_value)

    @property
    def days_left(self):
        """Por quantos dias o saldo atual dura no ritmo do período."""
        return int(self.product.stock * self.days / self.sold) if self.sold else None

    @property
    def is_stale(self):
        return self.product.stock > 0 and self.sold == 0


@dataclass
class StockReport:
    rows: list = field(default_factory=list)

    def _sum(self, name):
        return sum((getattr(row, name) for row in self.rows), ZERO)

    @property
    def stock_value(self):
        return sum((row.product.stock_value for row in self.rows), ZERO)

    @property
    def average_value(self):
        return self._sum("average_value")

    @property
    def profit(self):
        return self._sum("profit")

    @property
    def turnover(self):
        average = self.average_value
        return self._sum("cost_sold") / average if average else None

    @property
    def stock_return(self):
        return ratio(self.profit, self.average_value)

    @property
    def stale_value(self):
        return sum((row.product.stock_value for row in self.rows if row.is_stale), ZERO)


def _average_units(period, products):
    """Saldo médio de cada produto, ponderado pelo tempo, e os dias considerados.

    Parte do saldo atual e desfaz as movimentações até o início do período. Dias
    anteriores à primeira movimentação da loja não contam.
    """
    first = StockMovement.objects.order_by("created_at").values_list("created_at", flat=True).first()
    end = min(period.ends_at, timezone.now())
    start = max(period.starts_at, first) if first else end
    if start >= end:
        return {}, ZERO
    span = Decimal((end - start).total_seconds())
    balance = {product.pk: Decimal(product.stock) for product in products}
    moves = StockMovement.objects.filter(created_at__gte=start).order_by()
    for product, quantity, at in moves.values_list("product", "quantity", "created_at"):
        # Fração do período em que a movimentação ainda não tinha acontecido.
        missing = min(Decimal((at - start).total_seconds()) / span, Decimal(1))
        balance[product] -= quantity * missing
    return balance, span / 86400


def stock_report(period):
    sold = {result.key: result for result in by_product(period)}
    products = list(Product.objects.select_related("category"))
    average, days = _average_units(period, products)
    rows = []
    for product in products:
        result = sold.get(product.pk, Result())
        # Saldos abaixo de um milésimo são resíduo de arredondamento.
        units = max(average.get(product.pk, ZERO), ZERO).quantize(Decimal("0.001"))
        if product.stock or result.quantity or units:
            rows.append(
                StockRow(product, result.quantity, result.cost, result.profit, units, days)
            )
    return StockReport(rows)


# --- Resultado do período ------------------------------------------------


@dataclass
class IncomeStatement:
    sales: Result
    losses: Decimal
    card_fees: Decimal
    other_income: Decimal
    expenses: list  # [(categoria, valor)]

    @property
    def total_expenses(self):
        return self.card_fees + sum((amount for _, amount in self.expenses), ZERO)

    @property
    def net(self):
        return self.sales.profit - self.losses + self.other_income - self.total_expenses

    @property
    def net_margin(self):
        return ratio(self.net, self.sales.revenue)


# Compra vira custo só quando o produto é vendido; aporte não é receita; e o
# estorno de venda já está refletido na exclusão das vendas canceladas.
NOT_IN_RESULT = [
    Entry.Category.SALE,
    Entry.Category.PURCHASE,
    Entry.Category.CAPITAL,
    Entry.Category.REFUND,
]


def income_statement(period):
    """Resultado por competência: a despesa entra pelo vencimento, paga ou não."""
    entries = (
        Entry.objects.filter(due_date__range=(period.start, period.end))
        .exclude(status=Entry.Status.CANCELED)
        .exclude(category__in=NOT_IN_RESULT)
        .order_by()
        .values("kind", "category")
        .annotate(total=Sum(Coalesce("paid_amount", "amount")))
    )
    amounts = defaultdict(list)
    for row in entries:
        label = Entry.Category(row["category"]).label
        amounts[row["kind"]].append((label, to_cents(row["total"])))

    adjusted = StockMovement.objects.filter(
        kind__in=[StockMovement.Kind.EXIT, StockMovement.Kind.COUNT],
        created_at__gte=period.starts_at,
        created_at__lt=period.ends_at,
    ).aggregate(
        total=Sum(ExpressionWrapper(F("quantity") * F("unit_cost"), output_field=_MONEY))
    )
    return IncomeStatement(
        sales=totals(period),
        losses=ZERO - to_cents(adjusted["total"]),
        card_fees=card_fees(period),
        other_income=sum((total for _, total in amounts[Entry.Kind.RECEIVABLE]), ZERO),
        expenses=sorted(amounts[Entry.Kind.PAYABLE], key=lambda pair: -pair[1]),
    )
