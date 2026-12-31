"""Regras do pedido de compra: rascunho → enviado → recebido, ou cancelado."""

from django.db import transaction
from django.utils import timezone

from core import audit
from core.models import AuditLog
from finance.services import create_purchase_payable
from inventory.models import StockMovement
from inventory.services import register_movement

from .models import PurchaseOrder, PurchaseOrderItem, Receipt

Status = PurchaseOrder.Status


class PurchaseError(Exception):
    """Operação de compra recusada. A mensagem pode ser mostrada ao usuário."""


def _lock(order):
    return PurchaseOrder.objects.select_for_update().get(pk=order.pk)


@transaction.atomic
def save_order(order, items, user):
    """Cria ou altera um rascunho. `items` é uma lista de (produto, quantidade, custo)."""
    if not items:
        raise PurchaseError("Inclua pelo menos um produto no pedido.")
    is_new = order.pk is None
    if not is_new and not _lock(order).is_editable:
        raise PurchaseError("Só é possível alterar pedidos em rascunho.")
    if is_new:
        order.created_by = user
    order.save()
    # Recriar os itens permite trocar produtos entre linhas sem ferir a unicidade.
    order.items.all().delete()
    PurchaseOrderItem.objects.bulk_create(
        PurchaseOrderItem(order=order, product=product, quantity=quantity, unit_cost=cost)
        for product, quantity, cost in items
    )
    action = AuditLog.Action.CREATE if is_new else AuditLog.Action.UPDATE
    audit.record(user, action, order, when=order.created_at if is_new else None)
    return order


@transaction.atomic
def send_order(order, user, *, when=None):
    order = _lock(order)
    if order.status != Status.DRAFT:
        raise PurchaseError("Este pedido já foi enviado ou cancelado.")
    if not order.items.exists():
        raise PurchaseError("Inclua pelo menos um produto antes de enviar.")
    order.status = Status.SENT
    order.sent_at = when or timezone.now()
    order.save(update_fields=["status", "sent_at"])
    audit.record(user, AuditLog.Action.SEND, order, when=when)
    return order


@transaction.atomic
def cancel_order(order, user, *, when=None):
    """Cancela o pedido. Se algo já foi recebido, encerra e mantém essas entradas."""
    order = _lock(order)
    if not order.is_cancelable:
        raise PurchaseError("Este pedido já foi concluído e não pode ser cancelado.")
    was_partial = order.status == Status.PARTIAL
    order.status = Status.CLOSED if was_partial else Status.CANCELED
    order.save(update_fields=["status"])
    action = AuditLog.Action.CLOSE if was_partial else AuditLog.Action.CANCEL
    audit.record(user, action, order, when=when)
    return order


@transaction.atomic
def receive_order(order, quantities, user, *, invoice_number="", when=None):
    """Dá entrada no que chegou, {id do item: quantidade}, e gera a conta a pagar."""
    order = _lock(order)
    if not order.is_receivable:
        raise PurchaseError("Só é possível receber pedidos enviados.")
    quantities = {item_id: quantity for item_id, quantity in quantities.items() if quantity}
    if not quantities:
        raise PurchaseError("Informe a quantidade recebida de pelo menos um produto.")

    # Ordem fixa por produto evita bloqueio cruzado entre recebimentos simultâneos.
    items = list(
        order.items.filter(pk__in=quantities).select_related("product").order_by("product_id")
    )
    if len(items) != len(quantities):
        raise PurchaseError("Há um produto que não pertence a este pedido.")

    receipt = Receipt.objects.create(
        order=order, user=user, invoice_number=invoice_number, created_at=when or timezone.now()
    )
    for item in items:
        quantity = quantities[item.pk]
        if quantity < 0 or quantity > item.pending:
            raise PurchaseError(f"{item.product}: faltam receber só {item.pending}.")
        item.received += quantity
        item.save(update_fields=["received"])
        register_movement(
            item.product,
            StockMovement.Kind.PURCHASE,
            quantity,
            user,
            unit_cost=item.unit_cost,
            source=receipt,
            when=receipt.created_at,
        )

    amount = sum(quantities[item.pk] * item.unit_cost for item in items)
    create_purchase_payable(receipt, amount, user)

    is_complete = all(item.pending == 0 for item in order.items.all())
    order.status = Status.RECEIVED if is_complete else Status.PARTIAL
    order.save(update_fields=["status"])
    audit.record(user, AuditLog.Action.RECEIVE, order, when=when)
    return receipt
