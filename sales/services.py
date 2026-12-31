"""Regras de caixa e venda. A venda baixa o estoque e gera o financeiro juntos, ou nada."""

import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from catalog.models import Product
from core import audit
from core.models import AuditLog, StoreSettings
from core.money import CENT, ZERO
from finance import services as finance
from finance.models import PaymentMethod
from finance.services import split_amount
from inventory.models import StockMovement
from inventory.services import StockError, register_movement

from .models import CashMovement, CashSession, Payment, Sale, SaleItem

MAX_INSTALLMENTS = 12
POS_METHODS = [
    PaymentMethod.CASH,
    PaymentMethod.PIX,
    PaymentMethod.DEBIT,
    PaymentMethod.CREDIT,
]


class SaleError(Exception):
    """Operação de venda ou caixa recusada. A mensagem pode ser mostrada ao usuário."""


@dataclass(frozen=True)
class PaymentInput:
    method: str
    amount: Decimal
    installments: int = 1


# --- Caixa ---------------------------------------------------------------


def get_open_session(user):
    return CashSession.objects.filter(user=user, closed_at=None).first()


def _lock_open_session(session):
    session = CashSession.objects.select_for_update().get(pk=session.pk)
    if not session.is_open:
        raise SaleError("Este caixa já foi fechado.")
    return session


def open_session(user, opening_amount, *, when=None):
    try:
        with transaction.atomic():
            return CashSession.objects.create(
                user=user, opening_amount=opening_amount, opened_at=when or timezone.now()
            )
    except IntegrityError as error:
        raise SaleError("Você já tem um caixa aberto.") from error


@transaction.atomic
def move_cash(session, kind, amount, user, *, reason, when=None):
    """Registra sangria, suprimento ou devolução em um caixa aberto."""
    session = _lock_open_session(session)
    if kind != CashMovement.Kind.SUPPLY and amount > session.cash_in_drawer():
        raise SaleError("Não há dinheiro suficiente neste caixa.")
    return CashMovement.objects.create(
        session=session,
        kind=kind,
        amount=amount,
        reason=reason,
        user=user,
        created_at=when or timezone.now(),
    )


@transaction.atomic
def close_session(session, counted_amount, user, *, notes="", when=None):
    session = _lock_open_session(session)
    session.expected_amount = session.cash_in_drawer()
    session.counted_amount = counted_amount
    session.notes = notes
    session.closed_at = when or timezone.now()
    session.save()
    audit.record(user, AuditLog.Action.CLOSE, session, when=when)
    return session


# --- Venda ---------------------------------------------------------------


def discount_limit(user, subtotal):
    """Maior desconto, em reais, que o usuário pode dar sobre este subtotal."""
    if user.can("sales.discount"):
        return subtotal - CENT
    percent = StoreSettings.load().max_seller_discount
    return (subtotal * percent / 100).quantize(CENT, ROUND_HALF_UP)


def allocate_discount(discount, amounts):
    """Rateia o desconto entre os itens, em proporção ao valor e sem perder centavos."""
    total = sum(amounts, ZERO)
    shares, running, given = [], ZERO, ZERO
    for amount in amounts:
        running += amount
        target = (discount * running / total).quantize(CENT, ROUND_HALF_UP)
        shares.append(target - given)
        given = target
    return shares


def _apply_payments(payments, total):
    """Confere os pagamentos e devolve (pagamentos sem o troco, troco)."""
    if not payments:
        raise SaleError("Informe a forma de pagamento.")
    amounts, installments = {}, 1
    for payment in payments:
        if payment.method not in POS_METHODS:
            raise SaleError("Forma de pagamento inválida.")
        if payment.amount <= 0:
            raise SaleError("O valor de cada pagamento deve ser maior que zero.")
        if payment.method in amounts:
            raise SaleError("Use cada forma de pagamento uma única vez.")
        if payment.method == PaymentMethod.CREDIT:
            if not 1 <= payment.installments <= MAX_INSTALLMENTS:
                raise SaleError(f"O crédito aceita de 1 a {MAX_INSTALLMENTS} parcelas.")
            if min(split_amount(payment.amount, payment.installments)) <= 0:
                raise SaleError("O valor é baixo demais para tantas parcelas.")
            installments = payment.installments
        amounts[payment.method] = payment.amount

    change = sum(amounts.values(), ZERO) - total
    if change < 0:
        raise SaleError("O valor pago é menor que o total da venda.")
    # Só existe troco para dinheiro, e a nota entregue não pode ser dispensável.
    if change > 0 and change >= amounts.get(PaymentMethod.CASH, ZERO):
        raise SaleError("O valor pago é maior que o total da venda.")
    if change:
        amounts[PaymentMethod.CASH] -= change
    return [
        Payment(
            method=method,
            amount=amount,
            installments=installments if method == PaymentMethod.CREDIT else 1,
        )
        for method, amount in amounts.items()
    ], change


@transaction.atomic
def create_sale(
    session,
    items,
    payments,
    seller,
    *,
    customer=None,
    discount=ZERO,
    expected_total=None,
    request_id=None,
    when=None,
):
    """Conclui uma venda.

    `items` é {id do produto: quantidade}. Os preços vêm sempre do cadastro;
    `expected_total` é o total que o operador viu, para acusar mudança de preço.
    """
    session = _lock_open_session(session)
    if request_id is not None:
        existing = Sale.objects.filter(request_id=request_id).first()
        if existing is not None:
            if existing.seller_id != seller.pk:
                raise SaleError("Esta venda já foi registrada por outro usuário.")
            sold = dict(existing.items.values_list("product_id", "quantity"))
            if sold != items or existing.discount != discount:
                raise SaleError(
                    f"O carrinho anterior já foi registrado como {existing}. "
                    "Confira em Vendas antes de repetir."
                )
            return existing
    if session.user_id != seller.pk:
        raise SaleError("Use o seu próprio caixa para vender.")
    if not items or any(quantity <= 0 for quantity in items.values()):
        raise SaleError("Inclua pelo menos um produto, com quantidade maior que zero.")

    # A ordem por pk evita bloqueio cruzado entre vendas simultâneas.
    products = list(Product.objects.select_for_update().filter(pk__in=items).order_by("pk"))
    if len(products) != len(items):
        raise SaleError("Um dos produtos não existe mais.")
    for product in products:
        if not product.is_active:
            raise SaleError(f"{product} está inativo e não pode ser vendido.")

    gross = [product.price * items[product.pk] for product in products]
    subtotal = sum(gross, ZERO)
    if discount < 0 or discount >= subtotal:
        raise SaleError("O desconto deve ser menor que o valor da venda.")
    if discount > discount_limit(seller, subtotal):
        raise SaleError("Desconto acima do seu limite. Peça a um gerente para fazer a venda.")
    total = subtotal - discount
    if expected_total is not None and expected_total != total:
        raise SaleError("O preço de um produto mudou. Confira o carrinho antes de continuar.")
    applied, change = _apply_payments(payments, total)

    sale = Sale.objects.create(
        request_id=request_id or uuid.uuid4(),
        session=session,
        seller=seller,
        customer=customer,
        created_at=when or timezone.now(),
        subtotal=subtotal,
        discount=discount,
        total=total,
        change=change,
    )
    for product, amount, share in zip(
        products, gross, allocate_discount(discount, gross), strict=True
    ):
        quantity = items[product.pk]
        try:
            movement = register_movement(
                product,
                StockMovement.Kind.SALE,
                -quantity,
                seller,
                source=sale,
                when=sale.created_at,
            )
        except StockError as error:
            raise SaleError(str(error)) from error
        SaleItem.objects.create(
            sale=sale,
            product=product,
            quantity=quantity,
            unit_price=product.price,
            unit_cost=movement.unit_cost,
            discount=share,
            total=amount - share,
        )
    for payment in applied:
        payment.sale = sale
        payment.save()
    finance.create_sale_receivables(sale, applied, seller)
    return sale


@transaction.atomic
def cancel_sale(sale, user, *, reason, when=None):
    """Desfaz a venda: devolve estoque, financeiro e o dinheiro do caixa."""
    sale = Sale.objects.select_for_update().get(pk=sale.pk)
    if sale.is_canceled:
        raise SaleError("Esta venda já foi cancelada.")

    cash = sale.payments.filter(method=PaymentMethod.CASH).first()
    if cash is not None:
        session = sale.session if sale.session.is_open else get_open_session(user)
        if session is None:
            raise SaleError("Abra o seu caixa para devolver o dinheiro desta venda.")
        move_cash(
            session,
            CashMovement.Kind.REFUND,
            cash.amount,
            user,
            reason=f"Cancelamento da {sale}",
            when=when,
        )

    for item in sale.items.select_related("product").order_by("product_id"):
        register_movement(
            item.product,
            StockMovement.Kind.SALE_CANCEL,
            item.quantity,
            user,
            unit_cost=item.unit_cost,
            source=sale,
            when=when,
        )
    finance.reverse_sale(sale, user, when=when)

    sale.status = Sale.Status.CANCELED
    sale.canceled_at = when or timezone.now()
    sale.canceled_by = user
    sale.cancel_reason = reason
    sale.save(update_fields=["status", "canceled_at", "canceled_by", "cancel_reason"])
    audit.record(user, AuditLog.Action.CANCEL, sale, when=when)
    return sale
