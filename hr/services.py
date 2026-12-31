"""Regras de metas e comissões.

Mês aberto: a comissão é calculada na hora, com os percentuais atuais.
Mês fechado: os valores ficam gravados e viram uma conta a pagar.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core import audit
from core.models import AuditLog
from core.money import CENT, ZERO
from finance import services as finance
from finance.services import FinanceError
from sales.models import Sale

from .models import CommissionClosing, CommissionItem, Employee, Goal

DAYS_TO_PAY = 5


class CommissionError(Exception):
    """Operação de comissão recusada. A mensagem pode ser mostrada ao usuário."""


def month_after(month):
    return (month + timedelta(days=32)).replace(day=1)


@dataclass
class Statement:
    """Extrato de comissão de um funcionário em um mês, aberto ou fechado."""

    employee: Employee
    month: object
    today: object
    closing: CommissionClosing | None = None
    goal: Decimal | None = None
    items: list = field(default_factory=list)
    reversals: list = field(default_factory=list)
    previous_balance: Decimal = ZERO

    @property
    def sold(self):
        return sum((item.base for item in self.items), ZERO)

    @property
    def commission(self):
        return sum((item.amount for item in self.items), ZERO)

    @property
    def reversed(self):
        return sum((item.amount for item in self.reversals), ZERO)

    @property
    def total(self):
        return self.commission + self.reversed + self.previous_balance

    @property
    def goal_percent(self):
        return self.sold / self.goal * 100 if self.goal else None

    @property
    def is_empty(self):
        return not (self.items or self.reversals or self.previous_balance)

    @property
    def is_ended(self):
        return month_after(self.month) <= self.today

    @property
    def can_close(self):
        return self.closing is None and self.is_ended and not self.is_empty

    @property
    def entry(self):
        return self.closing.entries.first() if self.closing else None


def _active_closings(employee):
    return CommissionClosing.objects.filter(employee=employee, canceled_at=None)


def _open_sales(employee):
    """Vendas válidas do funcionário que ainda não entraram em um fechamento."""
    if employee.user_id is None:
        return Sale.objects.none()
    paid = CommissionItem.objects.filter(closing__canceled_at=None, is_reversal=False)
    return (
        Sale.objects.completed()
        .filter(seller=employee.user_id, created_at__date__gte=employee.hired_on)
        .exclude(pk__in=paid.values("sale"))
    )


def _commission(sale, rate_of):
    """Comissão sobre o que restou da venda. `rate_of` dá o percentual de cada item."""
    shares = (item.net_total * rate_of(item) / 100 for item in sale.items.all())
    return sum(shares, ZERO).quantize(CENT, ROUND_HALF_UP)


def _pending_reversals(employee):
    """Descontos por cancelamento ou devolução feitos depois de a comissão ser fechada.

    Compara o que já foi pago por venda com o que seria devido hoje, então várias
    devoluções da mesma venda são descontadas uma única vez cada.
    """
    lines = CommissionItem.objects.filter(closing__employee=employee, closing__canceled_at=None)
    discounted = defaultdict(lambda: [ZERO, ZERO])
    for sale, base, amount in lines.filter(is_reversal=True).values_list("sale", "base", "amount"):
        discounted[sale][0] += base
        discounted[sale][1] += amount

    changed = Q(sale__status=Sale.Status.CANCELED) | Q(sale__returned__gt=0)
    result = []
    for line in (
        lines.filter(changed, is_reversal=False, amount__gt=0)
        .select_related("sale")
        .prefetch_related("sale__items")
    ):
        sale = line.sale
        if sale.is_canceled:
            base, due = ZERO, ZERO
        elif line.rates:
            base = sale.net_total
            due = _commission(sale, lambda item, rates=line.rates: Decimal(rates[str(item.pk)]))
        else:
            # Fechamento antigo, sem os percentuais guardados: desconta em proporção.
            base = sale.net_total
            due = (line.amount * base / line.base).quantize(CENT, ROUND_HALF_UP)
        before = discounted[sale.pk]
        base, amount = base - line.base - before[0], due - line.amount - before[1]
        if base or amount:
            result.append(CommissionItem(sale=sale, is_reversal=True, base=base, amount=amount))
    return result


def _first_open_month(employee):
    """Mês mais antigo com vendas ainda não fechadas."""
    first = _open_sales(employee).order_by("created_at").first()
    return timezone.localdate(first.created_at).replace(day=1) if first else None


def statement(employee, month, *, today=None):
    result = Statement(employee, month, today or timezone.localdate())
    result.goal = (
        Goal.objects.filter(employee=employee, month=month).values_list("amount", flat=True).first()
    )
    result.closing = _active_closings(employee).filter(month=month).first()
    if result.closing:
        for item in result.closing.items.select_related("sale"):
            (result.reversals if item.is_reversal else result.items).append(item)
        result.previous_balance = result.closing.previous_balance
        return result

    rates = {rate.category_id: rate.rate for rate in employee.category_rates.all()}
    sales = _open_sales(employee).filter(
        created_at__date__gte=month, created_at__date__lt=month_after(month)
    )
    for sale in sales.order_by("created_at", "pk").prefetch_related("items__product"):
        used = {
            item.pk: rates.get(item.product.category_id, employee.commission_rate)
            for item in sale.items.all()
        }
        result.items.append(
            CommissionItem(
                sale=sale,
                base=sale.net_total,
                amount=_commission(sale, lambda item, used=used: used[item.pk]),
                rates={str(pk): str(rate) for pk, rate in used.items()},
            )
        )

    # Estornos e saldo negativo entram uma vez só: no próximo mês a ser fechado.
    last = _active_closings(employee).first()
    first_open = _first_open_month(employee)
    if last and month > last.month and (first_open is None or month <= first_open):
        result.reversals = _pending_reversals(employee)
        result.previous_balance = min(last.total, ZERO)
    return result


def monthly_statements(month):
    """Extratos de quem vende hoje e de quem teve comissão no mês."""
    employees = (
        Employee.objects.exclude(user=None)
        .select_related("user")
        .prefetch_related("category_rates")
    )
    rows = [statement(employee, month) for employee in employees]
    return [
        row
        for row in rows
        if row.closing
        or not row.is_empty
        or (row.employee.is_active and row.employee.user.can("sales.sell"))
    ]


def current_commission(user):
    """Extrato do mês atual do próprio usuário, ou None se ele não for funcionário."""
    employee = Employee.objects.filter(user=user, is_active=True).first()
    if employee is None or not user.can("sales.sell"):
        return None
    return statement(employee, timezone.localdate().replace(day=1))


@transaction.atomic
def close_month(employee, month, user, *, when=None):
    """Congela a comissão do mês e gera a conta a pagar."""
    employee = Employee.objects.select_for_update().get(pk=employee.pk)
    today = timezone.localdate(when)
    current = statement(employee, month, today=today)
    if current.closing:
        raise CommissionError("A comissão deste mês já foi fechada.")
    if not current.is_ended:
        raise CommissionError("O mês ainda não terminou.")
    last = _active_closings(employee).first()
    if last and last.month > month:
        raise CommissionError("Já existe um fechamento de um mês mais recente.")
    first_open = _first_open_month(employee)
    if first_open and first_open < month:
        raise CommissionError(f"Feche antes o mês {first_open:%m/%Y}.")
    if current.is_empty:
        raise CommissionError("Não há comissão para fechar neste mês.")

    closing = CommissionClosing.objects.create(
        employee=employee,
        month=month,
        previous_balance=current.previous_balance,
        total=current.total,
        created_by=user,
        created_at=when or timezone.now(),
    )
    for item in current.items + current.reversals:
        item.closing = closing
    CommissionItem.objects.bulk_create(current.items + current.reversals)
    if closing.total > 0:
        due_date = today + timedelta(days=DAYS_TO_PAY)
        finance.create_commission_payable(closing, user, due_date=due_date, when=when)
    audit.record(user, AuditLog.Action.CLOSE, closing, when=when)
    return closing


@transaction.atomic
def cancel_closing(closing, user):
    """Desfaz o último fechamento, para corrigir um percentual, por exemplo."""
    Employee.objects.select_for_update().get(pk=closing.employee_id)
    closing = CommissionClosing.objects.select_for_update().get(pk=closing.pk)
    if closing.canceled_at:
        raise CommissionError("Este fechamento já foi desfeito.")
    if _active_closings(closing.employee).first() != closing:
        raise CommissionError("Só é possível desfazer o fechamento mais recente.")
    try:
        finance.cancel_source_payable(closing)
    except FinanceError as error:
        raise CommissionError(str(error)) from error
    closing.canceled_at = timezone.now()
    closing.save(update_fields=["canceled_at"])
    audit.record(user, AuditLog.Action.REOPEN, closing)
    return closing


@transaction.atomic
def save_goals(month, amounts, user):
    """Define as metas do mês, {funcionário: valor}. Valor vazio remove a meta."""
    for employee, amount in amounts.items():
        goal = Goal.objects.filter(employee=employee, month=month).first()
        previous = goal.amount if goal else None
        if previous == amount:
            continue
        if _active_closings(employee).filter(month=month).exists():
            raise CommissionError(f"O mês de {employee} já foi fechado: a meta não pode mudar.")
        if amount is None:
            audit.record(user, AuditLog.Action.UPDATE, goal, {"Meta": [str(previous), ""]})
            goal.delete()
            continue
        goal = goal or Goal(employee=employee, month=month)
        goal.amount = amount
        goal.save()
        changes = {"Meta": ["" if previous is None else str(previous), str(amount)]}
        audit.record(user, AuditLog.Action.UPDATE, goal, changes)
