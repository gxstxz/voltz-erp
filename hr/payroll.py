"""Folha de pagamento: salários brutos do mês, em uma única conta a pagar.

Não calcula INSS, FGTS, horas extras nem rescisão: isso é trabalho do contador.
"""

from collections import namedtuple
from datetime import timedelta
from decimal import ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.utils import timezone

from core import audit
from core.models import AuditLog
from core.money import CENT, ZERO
from finance import services as finance
from finance.models import Entry
from finance.services import FinanceError

from .models import Employee, Payroll, PayrollItem
from .services import month_after

MONTH_DAYS = 30

Sheet = namedtuple("Sheet", "month payroll items total entry")


class PayrollError(Exception):
    """Operação da folha recusada. A mensagem pode ser mostrada ao usuário."""


def fifth_business_day(month):
    """Prazo legal do salário. O sábado conta; feriados não são considerados."""
    day, counted = month, 0
    while True:
        counted += day.weekday() != 6
        if counted == 5:
            return day
        day += timedelta(days=1)


def worked_days(employee, month):
    """Mês comercial de 30 dias; no mês da admissão, conta a partir dela."""
    if employee.hired_on >= month_after(month):
        return 0
    if employee.hired_on <= month:
        return MONTH_DAYS
    return MONTH_DAYS + 1 - min(employee.hired_on.day, MONTH_DAYS)


def _calculate(month):
    items = []
    for employee in Employee.objects.filter(is_active=True, salary__gt=0):
        days = worked_days(employee, month)
        if days:
            amount = (employee.salary * days / MONTH_DAYS).quantize(CENT, ROUND_HALF_UP)
            items.append(
                PayrollItem(employee=employee, salary=employee.salary, days=days, amount=amount)
            )
    return items


def sheet(month):
    """Folha gerada ou, se ainda não houver, uma prévia com os salários atuais."""
    payroll = Payroll.objects.filter(month=month, canceled_at=None).first()
    items = list(payroll.items.select_related("employee")) if payroll else _calculate(month)
    total = sum((item.amount for item in items), ZERO)
    return Sheet(month, payroll, items, total, payroll.entries.first() if payroll else None)


def manual_entries(month):
    """Salários lançados à mão para o mesmo pagamento, que ficariam em dobro."""
    due = month_after(month)
    return Entry.objects.filter(
        category=Entry.Category.PAYROLL,
        source_id=None,
        due_date__gte=due,
        due_date__lt=month_after(due),
    ).exclude(status=Entry.Status.CANCELED)


@transaction.atomic
def generate(month, user, *, when=None):
    if month > timezone.localdate(when):
        raise PayrollError("Este mês ainda não começou.")
    items = _calculate(month)
    if not items:
        raise PayrollError("Nenhum funcionário ativo com salário neste mês.")
    try:
        with transaction.atomic():
            payroll = Payroll.objects.create(
                month=month,
                total=sum((item.amount for item in items), ZERO),
                created_by=user,
                created_at=when or timezone.now(),
            )
    except IntegrityError as error:
        raise PayrollError("A folha deste mês já foi gerada.") from error
    for item in items:
        item.payroll = payroll
    PayrollItem.objects.bulk_create(items)
    due_date = fifth_business_day(month_after(month))
    finance.create_payroll_payable(payroll, user, due_date=due_date, when=when)
    audit.record(user, AuditLog.Action.CREATE, payroll, when=when)
    return payroll


@transaction.atomic
def cancel(payroll, user):
    """Desfaz a folha, para corrigir um salário, por exemplo."""
    payroll = Payroll.objects.select_for_update().get(pk=payroll.pk)
    if payroll.canceled_at:
        raise PayrollError("Esta folha já foi desfeita.")
    try:
        finance.cancel_source_payable(payroll)
    except FinanceError as error:
        raise PayrollError(str(error)) from error
    payroll.canceled_at = timezone.now()
    payroll.save(update_fields=["canceled_at"])
    audit.record(user, AuditLog.Action.CANCEL, payroll)
    return payroll
