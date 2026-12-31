"""Regras das contas a pagar e a receber."""

from datetime import timedelta
from decimal import ROUND_DOWN

from django.db import transaction
from django.utils import timezone

from core import audit
from core.models import AuditLog
from core.money import CENT

from .models import Entry, PaymentMethod

Kind, Status, Category = Entry.Kind, Entry.Status, Entry.Category


class FinanceError(Exception):
    """Operação financeira recusada. A mensagem pode ser mostrada ao usuário."""


def split_amount(total, parts):
    """Divide em parcelas iguais; a diferença de centavos fica na última."""
    share = (total / parts).quantize(CENT, ROUND_DOWN)
    return [share] * (parts - 1) + [total - share * (parts - 1)]


def _lock(entry):
    return Entry.objects.select_for_update().get(pk=entry.pk)


@transaction.atomic
def save_entry(entry, user):
    """Cria ou altera uma conta lançada à mão."""
    is_new = entry.pk is None
    if not is_new and not _lock(entry).is_editable:
        raise FinanceError("Só é possível alterar contas em aberto lançadas manualmente.")
    if is_new:
        entry.created_by = user
    entry.save()
    audit.record(user, AuditLog.Action.CREATE if is_new else AuditLog.Action.UPDATE, entry)
    return entry


@transaction.atomic
def settle(entry, user, *, paid_on, method, paid_amount=None):
    """Quita a conta. O valor pode diferir do original por juros ou desconto."""
    entry = _lock(entry)
    if not entry.is_open:
        raise FinanceError("Esta conta não está mais em aberto.")
    if paid_on > timezone.localdate():
        raise FinanceError("A data da quitação não pode estar no futuro.")
    entry.status = Status.PAID
    entry.paid_on = paid_on
    entry.paid_amount = entry.amount if paid_amount is None else paid_amount
    entry.method = method
    entry.save(update_fields=["status", "paid_on", "paid_amount", "method"])
    audit.record(user, AuditLog.Action.SETTLE, entry)
    return entry


@transaction.atomic
def reopen(entry, user):
    """Desfaz uma quitação registrada por engano."""
    entry = _lock(entry)
    if not entry.is_reopenable:
        raise FinanceError("Esta quitação não pode ser desfeita.")
    entry.status = Status.OPEN
    entry.paid_on = entry.paid_amount = None
    entry.method = ""
    entry.save(update_fields=["status", "paid_on", "paid_amount", "method"])
    audit.record(user, AuditLog.Action.REOPEN, entry)
    return entry


@transaction.atomic
def cancel_entry(entry, user):
    entry = _lock(entry)
    if not entry.is_editable:
        raise FinanceError("Só é possível cancelar contas em aberto lançadas manualmente.")
    entry.status = Status.CANCELED
    entry.save(update_fields=["status"])
    audit.record(user, AuditLog.Action.CANCEL, entry)
    return entry


def create_purchase_payable(receipt, amount, user):
    """Conta a pagar de uma entrega, com o prazo combinado com o fornecedor."""
    supplier = receipt.order.supplier
    issued = timezone.localdate(receipt.created_at)
    invoice = f", {receipt.invoice_number}" if receipt.invoice_number else ""
    return Entry.objects.create(
        kind=Kind.PAYABLE,
        category=Category.PURCHASE,
        description=f"Compra {receipt.order}{invoice}",
        amount=amount,
        due_date=issued + timedelta(days=supplier.payment_days),
        supplier=supplier,
        source=receipt,
        created_by=user,
        created_at=receipt.created_at,
    )


def create_commission_payable(closing, user, *, due_date, when=None):
    return Entry.objects.create(
        kind=Kind.PAYABLE,
        category=Category.COMMISSION,
        description=str(closing),
        amount=closing.total,
        due_date=due_date,
        source=closing,
        created_by=user,
        created_at=when or timezone.now(),
    )


def cancel_commission_payable(closing):
    """Cancela a conta de um fechamento desfeito. Se já foi paga, recusa."""
    entry = closing.entries.select_for_update().first()
    if entry is None:
        return
    if entry.status == Status.PAID:
        raise FinanceError("Esta comissão já foi paga. Desfaça a quitação da conta antes.")
    entry.status = Status.CANCELED
    entry.save(update_fields=["status"])


def create_sale_receivables(sale, payments, user):
    """Recebimentos da venda: crédito fica em aberto por parcela, o resto entra na hora."""
    sold_on = timezone.localdate(sale.created_at)
    common = {
        "kind": Kind.RECEIVABLE,
        "category": Category.SALE,
        "customer": sale.customer,
        "source": sale,
        "created_by": user,
        "created_at": sale.created_at,
    }
    for payment in payments:
        if payment.method != PaymentMethod.CREDIT:
            Entry.objects.create(
                description=f"{sale}, {payment.get_method_display().lower()}",
                amount=payment.amount,
                due_date=sold_on,
                status=Status.PAID,
                paid_on=sold_on,
                paid_amount=payment.amount,
                method=payment.method,
                locked=True,
                **common,
            )
            continue
        shares = split_amount(payment.amount, payment.installments)
        for number, share in enumerate(shares, start=1):
            Entry.objects.create(
                description=f"{sale}, crédito {number}/{payment.installments}",
                amount=share,
                due_date=sold_on + timedelta(days=30 * number),
                **common,
            )


def reverse_sale(sale, user, *, when=None):
    """Cancela o que a venda ainda ia receber e devolve o que já foi recebido."""
    today = timezone.localdate(when)
    for entry in list(sale.entries.select_for_update().order_by("pk")):
        if entry.is_open:
            entry.status = Status.CANCELED
            entry.save(update_fields=["status"])
        elif entry.status == Status.PAID:
            entry.locked = True
            entry.save(update_fields=["locked"])
            Entry.objects.create(
                kind=Kind.PAYABLE,
                category=Category.REFUND,
                description=f"Estorno de {entry.description}",
                amount=entry.paid_amount,
                due_date=today,
                status=Status.PAID,
                paid_on=today,
                paid_amount=entry.paid_amount,
                method=entry.method,
                locked=True,
                customer=sale.customer,
                source=sale,
                created_by=user,
                created_at=when or timezone.now(),
            )
