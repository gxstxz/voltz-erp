"""Regras das contas a pagar e a receber."""

from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from core import audit
from core.models import AuditLog, StoreSettings
from core.money import CENT, ZERO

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
    entry.paid_amount = entry.net_amount if paid_amount is None else paid_amount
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


def create_payroll_payable(payroll, user, *, due_date, when=None):
    return Entry.objects.create(
        kind=Kind.PAYABLE,
        category=Category.PAYROLL,
        description=str(payroll),
        amount=payroll.total,
        due_date=due_date,
        source=payroll,
        created_by=user,
        created_at=when or timezone.now(),
    )


def cancel_source_payable(source):
    """Cancela a conta de uma comissão ou folha desfeita. Se já foi paga, recusa."""
    entry = source.entries.select_for_update().first()
    if entry is None:
        return
    if entry.status == Status.PAID:
        raise FinanceError(f"{source} já foi paga. Desfaça a quitação da conta antes.")
    entry.status = Status.CANCELED
    entry.save(update_fields=["status"])


def create_cash_difference(session, user, *, when=None):
    """Lança a falta (despesa) ou a sobra (receita) apurada ao fechar um caixa."""
    if not session.difference:
        return None
    today = timezone.localdate(when)
    is_shortage = session.difference < 0
    return Entry.objects.create(
        kind=Kind.PAYABLE if is_shortage else Kind.RECEIVABLE,
        category=Category.CASH_DIFFERENCE,
        description=f"{'Falta' if is_shortage else 'Sobra'} no {session}, {session.user}",
        amount=abs(session.difference),
        due_date=today,
        status=Status.PAID,
        paid_on=today,
        paid_amount=abs(session.difference),
        method=PaymentMethod.CASH,
        locked=True,
        source=session,
        created_by=user,
        created_at=when or timezone.now(),
    )


def card_fee(amount, method, installments, store):
    """Taxa da operadora sobre uma parcela, com o percentual vigente na venda."""
    if method == PaymentMethod.DEBIT:
        rate = store.debit_fee
    elif method == PaymentMethod.CREDIT:
        rate = store.credit_fee if installments == 1 else store.installment_fee
    else:
        return ZERO
    return (amount * rate / 100).quantize(CENT, ROUND_HALF_UP)


def create_sale_receivables(sale, payments, user):
    """Recebimentos da venda: crédito fica em aberto por parcela, o resto entra na hora."""
    sold_on = timezone.localdate(sale.created_at)
    store = StoreSettings.load()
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
            fee = card_fee(payment.amount, payment.method, 1, store)
            Entry.objects.create(
                description=f"{sale}, {payment.get_method_display().lower()}",
                amount=payment.amount,
                fee=fee,
                due_date=sold_on,
                status=Status.PAID,
                paid_on=sold_on,
                paid_amount=payment.amount - fee,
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
                fee=card_fee(share, payment.method, payment.installments, store),
                due_date=sold_on + timedelta(days=30 * number),
                **common,
            )


def _pay_customer(sale, user, description, amount, method, when):
    today = timezone.localdate(when)
    return Entry.objects.create(
        kind=Kind.PAYABLE,
        category=Category.REFUND,
        description=description,
        amount=amount,
        due_date=today,
        status=Status.PAID,
        paid_on=today,
        paid_amount=amount,
        method=method,
        locked=True,
        customer=sale.customer,
        source=sale,
        created_by=user,
        created_at=when or timezone.now(),
    )


def refund_items(sale, amount, method, user, *, when=None):
    """Valor devolvido ao cliente por parte dos itens. As parcelas da venda não mudam."""
    return _pay_customer(sale, user, f"Devolução de itens da {sale}", amount, method, when)


def reverse_sale(sale, user, *, when=None):
    """Cancela o que a venda ainda ia receber e devolve o que já foi recebido.

    Desconta o que já tinha sido devolvido por itens, para que a venda cancelada
    termine sempre em zero. Devolve quanto precisa sair da gaveta, em dinheiro.
    """
    entries = list(sale.entries.select_for_update().order_by("pk"))
    refunded = defaultdict(lambda: ZERO)
    received, canceled = [], []
    for entry in entries:
        if entry.kind == Kind.PAYABLE:
            refunded[entry.method] += entry.paid_amount
        elif entry.is_open:
            canceled.append(entry)
        elif entry.status == Status.PAID:
            received.append(entry)

    # O que já voltou ao cliente abate primeiro a mesma forma de pagamento.
    to_return = {}
    for entry in received:
        used = min(entry.paid_amount, refunded[entry.method])
        refunded[entry.method] -= used
        to_return[entry.pk] = entry.paid_amount - used
    on_card = min(refunded[PaymentMethod.CREDIT], sum((e.amount for e in canceled), ZERO))
    refunded[PaymentMethod.CREDIT] -= on_card
    rest = sum(refunded.values(), ZERO)
    for entry in received:
        used = min(to_return[entry.pk], rest)
        to_return[entry.pk] -= used
        rest -= used

    from_drawer = ZERO
    for entry in received:
        amount = to_return[entry.pk]
        # Só o dinheiro recebido no PDV esteve na gaveta; ele já nasce quitado e travado.
        if entry.locked and entry.method == PaymentMethod.CASH:
            from_drawer += amount
        entry.locked = True
        entry.save(update_fields=["locked"])
        if amount:
            _pay_customer(sale, user, f"Estorno de {entry.description}", amount, entry.method, when)
    for entry in canceled:
        entry.status = Status.CANCELED
        entry.save(update_fields=["status"])

    # A loja devolveu itens por conta de parcelas que não vai mais receber.
    if on_card + rest:
        Entry.objects.create(
            kind=Kind.RECEIVABLE,
            category=Category.REFUND,
            description=f"Acerto da operadora, {sale}",
            amount=on_card + rest,
            due_date=max([e.due_date for e in canceled] + [timezone.localdate(when)]),
            customer=sale.customer,
            source=sale,
            created_by=user,
            created_at=when or timezone.now(),
        )
    return from_drawer
