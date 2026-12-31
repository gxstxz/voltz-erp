"""Único caminho para alterar o saldo e o custo médio de um produto."""

from decimal import ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from catalog.models import Product
from core.money import CENT

from .models import StockMovement


class StockError(Exception):
    """Operação de estoque recusada. A mensagem pode ser mostrada ao usuário."""


def average_cost(balance, cost, quantity, unit_cost):
    """Custo médio ponderado depois de receber `quantity` unidades."""
    total = balance * cost + quantity * unit_cost
    return (total / (balance + quantity)).quantize(CENT, ROUND_HALF_UP)


@transaction.atomic
def register_movement(
    product, kind, quantity, user, *, unit_cost=None, reason="", source=None, when=None
):
    """Registra uma movimentação e atualiza o saldo do produto.

    `quantity` é positiva na entrada e negativa na saída. Entradas com
    `unit_cost` recalculam o custo médio; sem ele, usam o custo atual.
    """
    if quantity == 0:
        raise StockError("Informe uma quantidade diferente de zero.")

    locked = Product.objects.select_for_update().get(pk=product.pk)
    balance = locked.stock + quantity
    if balance < 0:
        raise StockError(f"Saldo insuficiente de {locked}: há {locked.stock} em estoque.")

    if quantity > 0 and unit_cost is not None:
        locked.cost = average_cost(locked.stock, locked.cost, quantity, unit_cost)
    movement_cost = locked.cost if unit_cost is None else unit_cost
    locked.stock = balance
    locked.save(update_fields=["stock", "cost"])

    # Mantém coerente a instância que o chamador já tinha em mãos.
    product.stock, product.cost = locked.stock, locked.cost
    return StockMovement.objects.create(
        product=locked,
        kind=kind,
        quantity=quantity,
        unit_cost=movement_cost,
        balance_after=balance,
        reason=reason,
        user=user,
        source=source,
        created_at=when or timezone.now(),
    )


@transaction.atomic
def adjust_to_count(product, counted, user, *, reason):
    """Iguala o saldo à quantidade contada. Devolve None se já estiver correto."""
    locked = Product.objects.select_for_update().get(pk=product.pk)
    difference = counted - locked.stock
    if difference == 0:
        return None
    return register_movement(
        product, StockMovement.Kind.COUNT, difference, user, reason=reason
    )
