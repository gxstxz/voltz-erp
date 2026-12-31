from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.db.models import Q
from django.utils import timezone

from catalog.models import Product


class StockMovement(models.Model):
    """Linha do extrato de estoque. É criada só por inventory.services e nunca muda."""

    class Kind(models.TextChoices):
        INITIAL = "initial", "Saldo inicial"
        PURCHASE = "purchase", "Compra"
        SALE = "sale", "Venda"
        SALE_CANCEL = "sale_cancel", "Cancelamento de venda"
        SALE_RETURN = "sale_return", "Devolução de cliente"
        ENTRY = "entry", "Entrada manual"
        EXIT = "exit", "Saída manual"
        COUNT = "count", "Ajuste de inventário"

    created_at = models.DateTimeField("data", default=timezone.now, db_index=True)
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="movements", verbose_name="produto"
    )
    kind = models.CharField("tipo", max_length=20, choices=Kind)
    quantity = models.IntegerField("quantidade", help_text="Positiva na entrada, negativa na saída.")
    unit_cost = models.DecimalField("custo unitário", max_digits=12, decimal_places=2)
    balance_after = models.PositiveIntegerField("saldo após")
    reason = models.CharField("motivo", max_length=200, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, verbose_name="usuário"
    )

    # Documento que originou a movimentação (ex.: recebimento de compra).
    source_type = models.ForeignKey(ContentType, on_delete=models.PROTECT, null=True, blank=True)
    source_id = models.PositiveBigIntegerField(null=True, blank=True)
    source = GenericForeignKey("source_type", "source_id")

    class Meta:
        verbose_name = "movimentação de estoque"
        verbose_name_plural = "movimentações de estoque"
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["source_type", "source_id"])]
        constraints = [
            models.CheckConstraint(condition=~Q(quantity=0), name="movement_quantity_not_zero"),
            models.CheckConstraint(condition=Q(unit_cost__gte=0), name="movement_cost_not_negative"),
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.quantity:+d} {self.product}"
