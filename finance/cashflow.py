"""Cálculos do fluxo de caixa mensal."""

import calendar
from collections import defaultdict
from datetime import date, timedelta

from django.db.models import Sum
from django.utils import timezone

from core.money import ZERO, to_cents

from .models import Entry


def parse_month(value, default):
    """Primeiro dia do mês em 'AAAA-MM', ou o mês de `default` se for inválido."""
    try:
        year, month = (int(part) for part in value.split("-"))
        if 2000 <= year <= 2100:
            return date(year, month, 1)
    except ValueError:
        pass
    return default.replace(day=1)


def cash_balance(until=None):
    """Saldo da empresa: tudo o que foi recebido menos tudo o que foi pago."""
    entries = Entry.objects.paid()
    if until is not None:
        entries = entries.filter(paid_on__lte=until)
    return entries.receivable().total("paid_amount") - entries.payable().total("paid_amount")


def monthly_cashflow(first_day):
    last_day = first_day.replace(day=calendar.monthrange(first_day.year, first_day.month)[1])
    opening = cash_balance(until=first_day - timedelta(days=1))
    paid = Entry.objects.paid().filter(paid_on__range=(first_day, last_day))

    totals = defaultdict(lambda: {Entry.Kind.RECEIVABLE: ZERO, Entry.Kind.PAYABLE: ZERO})
    for row in paid.order_by().values("paid_on", "kind").annotate(total=Sum("paid_amount")):
        totals[row["paid_on"]][row["kind"]] = to_cents(row["total"])

    days, balance = [], opening
    for day in sorted(totals):
        income, expense = totals[day][Entry.Kind.RECEIVABLE], totals[day][Entry.Kind.PAYABLE]
        balance += income - expense
        days.append({"date": day, "income": income, "expense": expense, "balance": balance})

    categories = [
        {
            "label": Entry.Category(row["category"]).label,
            "is_income": row["kind"] == Entry.Kind.RECEIVABLE,
            "total": to_cents(row["total"]),
        }
        for row in paid.order_by()
        .values("category", "kind")
        .annotate(total=Sum("paid_amount"))
        .order_by("-total")
    ]

    result = {
        "first_day": first_day,
        "opening": opening,
        "income": sum((d["income"] for d in days), ZERO),
        "expense": sum((d["expense"] for d in days), ZERO),
        "closing": balance,
        "days": days,
        "categories": categories,
        "forecast": None,
    }
    # A previsão inclui as contas vencidas, que ainda precisam ser resolvidas.
    if last_day >= timezone.localdate():
        pending = Entry.objects.open().filter(due_date__lte=last_day)
        to_receive, to_pay = pending.receivable().total(), pending.payable().total()
        result["forecast"] = {
            "to_receive": to_receive,
            "to_pay": to_pay,
            "balance": cash_balance() + to_receive - to_pay,
        }
    return result
